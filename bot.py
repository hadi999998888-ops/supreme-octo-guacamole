import asyncio
import logging
import os
import uuid
import fcntl
from pathlib import Path

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / "Token.env")

TOKEN = os.getenv("BOT_TOKEN", "").strip()
def parse_admin_ids(value: str):
    result = set()
    for part in value.split(","):
        part = part.strip()
        if part:
            try:
                result.add(int(part))
            except ValueError:
                raise RuntimeError(f"Некорректный ID администратора: {part}")
    return result


ADMIN_IDS = parse_admin_ids(os.getenv("ADMIN_IDS", os.getenv("OWNER_ID", "")))
API_URL = os.getenv("API_URL", os.getenv("SITE_URL", "")).rstrip("/")
ADMIN_SECRET = os.getenv("ADMIN_SECRET", "")
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "HazardSell").lstrip("@")
CHANNEL_USERNAME = os.getenv("CHANNEL_USERNAME", "RamazanHazard").lstrip("@")

if not TOKEN:
    raise RuntimeError("Укажите BOT_TOKEN в Token.env")
if not ADMIN_IDS:
    raise RuntimeError("Укажите хотя бы один ID в ADMIN_IDS в Token.env")


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


async def notify_admins(text: str, reply_markup=None, parse_mode: str = "HTML"):
    results = await asyncio.gather(
        *(
            bot.send_message(admin_id, text, reply_markup=reply_markup, parse_mode=parse_mode)
            for admin_id in ADMIN_IDS
        ),
        return_exceptions=True
    )
    failed = [str(x) for x in results if isinstance(x, Exception)]
    if len(failed) == len(ADMIN_IDS):
        raise RuntimeError("Не удалось доставить уведомление ни одному администратору")
if not API_URL.startswith("http"):
    raise RuntimeError("Укажите настоящий API_URL или SITE_URL в Token.env")
if not ADMIN_SECRET or ADMIN_SECRET == "CHANGE_ME":
    raise RuntimeError("Задайте ADMIN_SECRET в Token.env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
bot = Bot(TOKEN)
dp = Dispatcher()


async def api_create_key(days: int, key_type: str, uses: int, request_id: str, note: str = ""):
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"X-Admin-Token": ADMIN_SECRET}
    body = {
        "days": days,
        "key_type": key_type,
        "uses": uses,
        "request_id": request_id,
        "note": note
    }
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(f"{API_URL}/api/admin/keys", json=body, headers=headers) as response:
            data = await response.json(content_type=None)
            if response.status >= 400:
                raise RuntimeError(data.get("detail", "Сервер не смог создать ключ"))
            return data["key"]


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔑 Купить ключ", callback_data="keys")],
        [InlineKeyboardButton(text="🎁 Розыгрышные ключи", callback_data="giveaway_info")],
        [InlineKeyboardButton(text="🗂 Каталог панелей", callback_data="catalog")],
        [InlineKeyboardButton(text="💬 Поддержка", url=f"https://t.me/{SUPPORT_USERNAME}")],
        [InlineKeyboardButton(text="🌐 Открыть сайт", url=API_URL)]
    ])


def plans_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="5 дней — 20 ₽", callback_data="buy:5:20")],
        [InlineKeyboardButton(text="10 дней — 50 ₽", callback_data="buy:10:50")],
        [InlineKeyboardButton(text="1 месяц — 69 ₽", callback_data="buy:30:69")],
        [InlineKeyboardButton(text="Навсегда — 100 ₽", callback_data="buy:0:100")],
        [InlineKeyboardButton(text="↩️ Назад", callback_data="back")]
    ])


@dp.message(CommandStart())
async def start(message: Message):
    text = (
        "🚨 <b>HAZARD STUDIO</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Добро пожаловать в сервис панелей и цифровых материалов.\n\n"
        "🔑 Приобретите персональный ключ доступа.\n"
        "🗂 После активации откроется каталог.\n"
        "🛡 Покупной ключ привязывается к одному устройству.\n\n"
        f"👤 Владелец: @{SUPPORT_USERNAME}\n"
        f"📢 Канал: @{CHANNEL_USERNAME}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Выберите нужный раздел:"
    )
    await message.answer(text, reply_markup=main_menu(), parse_mode="HTML")
    if not is_admin(message.from_user.id):
        await notify_admins(f"👤 Новый пользователь: <code>{message.from_user.id}</code>")


@dp.callback_query(F.data == "keys")
async def show_keys(call: CallbackQuery):
    await call.message.answer(
        "🔑 <b>Персональный доступ</b>\n\n"
        "Выберите срок действия. После выдачи ключ можно активировать только на одном устройстве. "
        "Повторный вход с того же устройства разрешён.",
        reply_markup=plans_menu(),
        parse_mode="HTML"
    )
    await call.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery):
    _, days, price = call.data.split(":")
    label = "Навсегда" if days == "0" else f"{days} дней"
    await call.message.answer(
        f"🧾 <b>Заказ: {label}</b>\n"
        f"💳 Стоимость: <b>{price} ₽</b>\n\n"
        f"Для оплаты напишите владельцу @{SUPPORT_USERNAME}. После оплаты нажмите «Я оплатил».",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💬 Перейти к оплате", url=f"https://t.me/{SUPPORT_USERNAME}")],
            [InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"paid:{days}:{price}")],
            [InlineKeyboardButton(text="↩️ К тарифам", callback_data="keys")]
        ]),
        parse_mode="HTML"
    )
    await call.answer()


@dp.callback_query(F.data.startswith("paid:"))
async def paid(call: CallbackQuery):
    _, days, price = call.data.split(":")
    user = call.from_user
    label = "Навсегда" if days == "0" else f"{days} дней"
    request_id = f"telegram-{user.id}-{days}-{uuid.uuid4().hex[:12]}"
    username = f"@{user.username}" if user.username else "не указан"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔐 Подтвердить и выдать ключ", callback_data=f"issue:{user.id}:{days}:{request_id}")],
        [InlineKeyboardButton(text="❌ Отклонить", callback_data=f"deny:{user.id}")]
    ])
    await notify_admins(
        "💳 <b>Новая заявка на оплату</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 Пользователь: {username}\n"
        f"🆔 ID: <code>{user.id}</code>\n"
        f"📦 Тариф: {label}\n"
        f"💰 Сумма: <b>{price} ₽</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Проверьте поступление оплаты перед выдачей ключа.",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await call.message.answer("✅ Заявка отправлена владельцу. Ключ будет выдан после проверки оплаты.")
    await call.answer("Заявка отправлена")


@dp.callback_query(F.data.startswith("issue:"))
async def issue(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Недостаточно прав", show_alert=True)
        return
    parts = call.data.split(":", 3)
    if len(parts) != 4:
        await call.answer("Некорректная заявка", show_alert=True)
        return
    _, user_id, days, request_id = parts
    try:
        # Critical: create the key through the website API. The database commit
        # happens before the key is delivered to the buyer.
        key = await api_create_key(
            days=int(days),
            key_type="paid",
            uses=1,
            request_id=request_id,
            note=f"Telegram buyer {user_id}"
        )
        await bot.send_message(
            int(user_id),
            "🎉 <b>Оплата подтверждена!</b>\n\n"
            "Ваш персональный ключ:\n"
            f"<code>{key}</code>\n\n"
            "🔒 Ключ рассчитан на одно устройство. После первой активации он будет закреплён за ним. "
            "На этом же устройстве доступ можно использовать повторно.\n\n"
            f"🌐 Сайт: {API_URL}",
            parse_mode="HTML"
        )
        await call.message.edit_text(call.message.text + f"\n\n✅ Ключ сохранён в базе сайта и выдан:\n<code>{key}</code>", parse_mode="HTML")
        await call.answer("Ключ сохранён и выдан")
    except Exception as exc:
        logging.exception("Key issue failed")
        await call.answer("Не удалось выдать ключ. Проверьте сервер и Token.env.", show_alert=True)
        try:
            await notify_admins(f"⚠️ Ошибка выдачи ключа: {str(exc)[:700]}")
        except Exception:
            pass


@dp.callback_query(F.data.startswith("deny:"))
async def deny(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Недостаточно прав", show_alert=True)
        return
    user_id = int(call.data.split(":")[1])
    try:
        await bot.send_message(user_id, f"❌ Оплата пока не подтверждена. Если произошла ошибка, напишите @{SUPPORT_USERNAME}.")
    except Exception:
        pass
    await call.message.edit_text(call.message.text + "\n\n❌ Заявка отклонена.")
    await call.answer("Заявка отклонена")


@dp.callback_query(F.data == "giveaway_info")
async def giveaway_info(call: CallbackQuery):
    await call.message.answer(
        "🎁 <b>Розыгрышные ключи</b>\n\n"
        "Такие ключи создаёт владелец через раздел «Управление» на сайте. "
        "Владелец задаёт срок и количество активаций. Один и тот же розыгрышный ключ "
        "могут активировать разные устройства — пока не закончится установленный лимит.",
        parse_mode="HTML"
    )
    await call.answer()


@dp.callback_query(F.data == "catalog")
async def catalog(call: CallbackQuery):
    await call.message.answer(f"🗂 Каталог доступен после активации ключа:\n{API_URL}")
    await call.answer()


@dp.callback_query(F.data == "back")
async def back(call: CallbackQuery):
    await call.message.answer("Главное меню:", reply_markup=main_menu())
    await call.answer()


@dp.message()
async def support(message: Message):
    if message.from_user and is_admin(message.from_user.id):
        return
    try:
        await asyncio.gather(
            *(
                bot.forward_message(admin_id, message.chat.id, message.message_id)
                for admin_id in ADMIN_IDS
            ),
            return_exceptions=True
        )
        await message.answer("💬 Сообщение передано администраторам. Ожидайте ответа.")
    except Exception:
        logging.exception("Support forwarding failed")
        await message.answer("Не удалось отправить сообщение. Попробуйте позже.")


async def main():
    # Prevent two copies inside the same container from polling with one token.
    lock_file = open("/tmp/hazardstudio_bot_polling.lock", "w")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logging.warning("Another bot polling process is already running in this container; skipping.")
        return

    # Remove a previously configured webhook before using getUpdates polling.
    await bot.delete_webhook(drop_pending_updates=False)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
