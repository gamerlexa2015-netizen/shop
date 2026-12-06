"""
Бот-магазин: открывает мини-приложение, принимает заказы, ведёт историю и статусы.

Установка:   pip install aiogram
Переменные:  BOT_TOKEN   - токен от @BotFather
             WEBAPP_URL  - https-ссылка на index.html (GitHub Pages и т. п.)
             ADMIN_ID    - твой числовой Telegram ID (узнать можно у @userinfobot)
Запуск:      python bot.py     (заказы хранятся рядом, в orders.json)

Как работает история: после каждого заказа и смены статуса бот присылает покупателю
сообщение с новыми кнопками. В адрес мини-приложения зашиты его последние заказы,
поэтому кнопка «Мои заказы» открывает актуальную историю.
"""
import asyncio
import base64
import html
import json
import os
import time

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo)

BOT_TOKEN = os.environ["BOT_TOKEN"]
WEBAPP_URL = os.environ["WEBAPP_URL"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
DB = "orders.json"
STATUS = ["⏳ В обработке", "✅ Подтверждён", "🚚 Доставлен", "❌ Отменён"]  # порядок как в index.html

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


def load() -> list:
    try:
        with open(DB, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def save(orders: list) -> None:
    with open(DB, "w", encoding="utf-8") as f:
        json.dump(orders, f, ensure_ascii=False)


def app_url(user_id: int, view: str = "") -> str:
    """Адрес мини-приложения с последними заказами покупателя (новые первыми)."""
    mine = [o for o in load() if o["user_id"] == user_id][-5:][::-1]
    rows = [[o["id"], o["ts"], o["status"], o["total"], o["short"]] for o in mine]
    while True:
        h = base64.urlsafe_b64encode(
            json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).decode().rstrip("=")
        if len(h) < 1500 or not rows:
            break
        rows.pop()  # адрес не должен быть длиннее ~2000 символов
    return f"{WEBAPP_URL}?h={h}" + (f"&v={view}" if view else "")


def keyboard(user_id: int) -> ReplyKeyboardMarkup:
    # Важно: sendData() работает только если приложение открыто кнопкой клавиатуры, не inline-кнопкой
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[[
        KeyboardButton(text="🛍 Магазин", web_app=WebAppInfo(url=app_url(user_id))),
        KeyboardButton(text="📦 Мои заказы", web_app=WebAppInfo(url=app_url(user_id, "orders"))),
    ]])


def status_buttons(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=s, callback_data=f"st:{order_id}:{i}") for i, s in enumerate(STATUS) if i
    ]])


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer("Привет! Кнопки внизу открывают каталог и историю заказов.",
                         reply_markup=keyboard(message.from_user.id))


@dp.message(F.web_app_data)
async def on_order(message: Message):
    try:
        o = json.loads(message.web_app_data.data)
        items = [(str(i["name"]), int(i["qty"]), int(i["price"])) for i in o["items"]]
        if not items or any(q < 1 for _, q, _ in items):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        await message.answer("Не удалось прочитать заказ, попробуйте ещё раз.")
        return

    total = sum(q * p for _, q, p in items)  # сумму считаем заново, а не берём из приложения
    orders = load()
    order = {
        "id": max((x["id"] for x in orders), default=0) + 1,
        "user_id": message.from_user.id, "ts": int(time.time()), "status": 0, "total": total,
        "short": ", ".join(f"{n} ×{q}" for n, q, _ in items)[:80],
    }
    orders.append(order)
    save(orders)

    lines = "\n".join(f"• {html.escape(n)} × {q} = {q * p} ₽" for n, q, p in items)
    e = lambda k: html.escape(str(o.get(k, "")))
    u = message.from_user
    who = f'<a href="tg://user?id={u.id}">{html.escape(u.full_name)}</a>'
    await bot.send_message(
        ADMIN_ID,
        f"🆕 <b>Заказ №{order['id']}</b> от {who}\n\n{lines}\n\n<b>Итого: {total} ₽</b>\n"
        f"Имя: {e('name')}\nТелефон: {e('phone')}\nАдрес: {e('address')}\n"
        f"Комментарий: {e('comment') or '—'}\nОплата: переводом при встрече\n\n"
        f"Статус: {STATUS[0]}",
        reply_markup=status_buttons(order["id"]),
    )
    await message.answer(
        f"Заказ №{order['id']} на {total} ₽ принят.\nСтатус: {STATUS[0]}\n"
        f"История заказов: кнопка «📦 Мои заказы».",
        reply_markup=keyboard(u.id),
    )


@dp.callback_query(F.data.startswith("st:"))
async def on_status(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        await call.answer("Нет доступа", show_alert=True)
        return
    _, oid, st = call.data.split(":")
    orders = load()
    order = next((x for x in orders if x["id"] == int(oid)), None)
    if not order:
        await call.answer("Заказ не найден", show_alert=True)
        return
    order["status"] = int(st)
    save(orders)
    base = call.message.html_text.rsplit("Статус:", 1)[0]
    try:
        await call.message.edit_text(f"{base}Статус: {STATUS[order['status']]}", reply_markup=status_buttons(order["id"]))
    except TelegramBadRequest:  # тот же статус нажали повторно
        await call.answer()
        return
    await call.answer("Статус обновлён")
    await bot.send_message(order["user_id"], f"Заказ №{order['id']}: {STATUS[order['status']]}",
                           reply_markup=keyboard(order["user_id"]))


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
