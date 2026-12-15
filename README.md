# Бот проверки состава продуктов на аллергены

## Установка (Windows, PowerShell)
1. Python 3.10+, в папке проекта: `py -m venv venv` и `venv\Scripts\activate`.
2. Tesseract OCR: установщик UB Mannheim (github.com/UB-Mannheim/tesseract/wiki),
   при установке в «Additional language data» отметить **Russian**.
   Путь по умолчанию `C:\Program Files\Tesseract-OCR` бот находит сам.
   Если Tesseract не установлен, бот работает через EasyOCR (`pip install easyocr`).
3. `pip install -r requirements.txt`

## Запуск
```
$env:BOT_TOKEN="токен_от_BotFather"
py bot.py
```
Токен больше не хранится в коде.

## Файлы
- `bot.py` - Telegram-часть (aiogram 3): команды, кнопки с галочками, SQLite.
- `vision.py` - предобработка фото (OpenCV) и распознавание (Tesseract / EasyOCR).
- `checker.py` - словарь аллергенов, база знаний со скрытыми аллергенами, поиск в блоке «Состав».
- `test_checker.py` - тесты логики поиска: `py test_checker.py`.

## Команды бота
/start, /allergens - выбрать аллергены; /help - справка и советы по съёмке.
