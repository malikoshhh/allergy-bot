"""Telegram-бот для проверки состава продукта на аллергены.

Запуск:
    pip install -r requirements.txt
    $env:BOT_TOKEN="..."      (Windows PowerShell)
    py bot.py
"""
import asyncio
import logging
import os
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           Message)

import checker
import vision

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN")
DB_PATH = "users.db"
ALLERGEN_NAMES = list(checker.ALLERGENS.keys())
MIN_TEXT_LEN = 20     # если распознано меньше символов - фото не читается

dp = Dispatcher()
last_text = {}        # user_id -> последний распознанный текст (для кнопки «Показать текст»)


# ---------- база данных: аллергены сохраняются между перезапусками ----------

def db_init():
    with sqlite3.connect(DB_PATH) as con:
        con.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, allergens TEXT)")


def db_get(user_id):
    with sqlite3.connect(DB_PATH) as con:
        row = con.execute("SELECT allergens FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if row is None or not row[0]:
        return []
    return row[0].split(",")


def db_set(user_id, items):
    with sqlite3.connect(DB_PATH) as con:
        con.execute("INSERT OR REPLACE INTO users (user_id, allergens) VALUES (?, ?)",
                    (user_id, ",".join(items)))


# ---------- клавиатура выбора аллергенов ----------

def allergen_keyboard(selected):
    rows = []
    for name in ALLERGEN_NAMES:
        mark = "✅ " if name in selected else "▫️ "
        rows.append([InlineKeyboardButton(text=mark + name, callback_data="tog:" + name)])
    rows.append([InlineKeyboardButton(text="Готово ➡️", callback_data="done")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(CommandStart())
@dp.message(Command("allergens"))
async def cmd_start(message: Message):
    selected = db_get(message.from_user.id)
    await message.answer(
        "Привет! Я проверяю состав продуктов на аллергены.\n"
        "Отметьте свои аллергены (нажмите ещё раз, чтобы снять отметку):",
        reply_markup=allergen_keyboard(selected))


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "Как пользоваться:\n"
        "1. /allergens - выбрать или изменить аллергены.\n"
        "2. Пришлите фото этикетки с составом (или текст состава сообщением).\n\n"
        "Советы для точного распознавания:\n"
        "• снимайте при хорошем свете, без бликов;\n"
        "• держите камеру ровно, состав должен занимать весь кадр;\n"
        "• лучше отправить фото как файл - без сжатия Telegram.\n\n"
        "⚠️ Бот - помощник, а не гарантия. При сильной аллергии всегда "
        "перечитывайте этикетку сами.")


@dp.callback_query(F.data.startswith("tog:"))
async def toggle_allergen(call: CallbackQuery):
    name = call.data[4:]
    selected = db_get(call.from_user.id)
    if name in selected:
        selected.remove(name)
    else:
        selected.append(name)
    db_set(call.from_user.id, selected)
    await call.message.edit_reply_markup(reply_markup=allergen_keyboard(selected))
    await call.answer()


@dp.callback_query(F.data == "done")
async def done(call: CallbackQuery):
    selected = db_get(call.from_user.id)
    if not selected:
        await call.answer("Выберите хотя бы один аллерген", show_alert=True)
        return
    await call.message.edit_text(
        "Сохранено. Ваши аллергены: " + ", ".join(selected) + ".\n"
        "Теперь пришлите фотографию состава продукта 📷")
    await call.answer()


# ---------- проверка состава ----------

def format_result(result):
    lines = []
    if not result["composition_found"]:
        lines.append("ℹ️ Не нашёл слово «Состав», поэтому проверил весь текст.\n")

    if result["found"]:
        lines.append("⚠️ ВНИМАНИЕ! В составе найдены ваши аллергены:")
        for name, words in result["found"].items():
            lines.append(f"• {name}: {', '.join(words)}")
            for w in words:                       # пояснения из базы знаний
                hint = checker.explain(w)
                if hint:
                    lines.append(f"   ↳ {w} - {hint}")
    if result["traces"]:
        lines.append("\n⚠️ Может содержать следы:")
        for name, words in result["traces"].items():
            lines.append(f"• {name}: {', '.join(words)}")

    if result["found"]:
        lines.append("\n🚫 Вам не рекомендуется употреблять этот продукт.")
    elif result["traces"]:
        lines.append("\n🟡 Аллергенов в составе нет, но возможны следы - решайте осторожно.")
    else:
        lines.append("✅ Ваших аллергенов в составе не найдено.\n"
                     "Но распознавание не идеально - сверьтесь с этикеткой.")
    return "\n".join(lines)


async def process_text(message: Message, raw_text):
    selected = db_get(message.from_user.id)
    if not selected:
        await message.answer("Сначала выберите аллергены: /allergens")
        return
    if len(raw_text.strip()) < MIN_TEXT_LEN:
        await message.answer("😕 Не удалось прочитать текст. Сфотографируйте состав ближе, "
                             "при хорошем освещении, или пришлите его текстом. Подробнее: /help")
        return

    result = checker.check(raw_text, selected)
    last_text[message.from_user.id] = raw_text
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="📝 Показать распознанный текст", callback_data="show_text")]])
    await message.answer(format_result(result), reply_markup=kb)


async def run_ocr(message: Message, file_id):
    wait = await message.answer("🔍 Распознаю текст, подождите...")
    file = await message.bot.get_file(file_id)
    data = await message.bot.download_file(file.file_path)
    try:
        # OCR долгий - выполняем в отдельном потоке, чтобы бот не «зависал» для других
        text = await asyncio.to_thread(vision.extract_text_from_image, data.read())
    except Exception:
        logging.exception("OCR error")
        await wait.edit_text("Ошибка при распознавании. Попробуйте другое фото.")
        return
    await wait.delete()
    await process_text(message, text)


@dp.message(F.photo)
async def on_photo(message: Message):
    await run_ocr(message, message.photo[-1].file_id)   # [-1] - самое большое разрешение


@dp.message(F.document)
async def on_document(message: Message):
    if message.document.mime_type and message.document.mime_type.startswith("image/"):
        await run_ocr(message, message.document.file_id)
    else:
        await message.answer("Пришлите изображение (jpg или png).")


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message):
    # можно прислать состав текстом, если фото не распознаётся
    await process_text(message, message.text)


@dp.callback_query(F.data == "show_text")
async def show_text(call: CallbackQuery):
    text = last_text.get(call.from_user.id, "Текст не найден, пришлите фото ещё раз.")
    await call.message.answer("📝 Распознанный текст:\n\n" + text[:4000])
    await call.answer()


async def main():
    if not BOT_TOKEN:
        raise SystemExit("Задайте переменную окружения BOT_TOKEN")
    db_init()
    bot = Bot(BOT_TOKEN)
    # меню команд: кнопка «Меню» слева от поля ввода в Telegram
    await bot.set_my_commands([
        BotCommand(command="start", description="Начать работу"),
        BotCommand(command="allergens", description="Выбрать или изменить аллергены"),
        BotCommand(command="help", description="Справка и советы по съёмке"),
    ])
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
