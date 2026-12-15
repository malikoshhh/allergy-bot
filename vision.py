"""Распознавание текста с фото этикетки.

Основной движок - Tesseract с предобработкой изображения (OpenCV).
Если Tesseract не установлен, используется EasyOCR (как в первой версии бота).
"""
import os
import re
import shutil

import cv2
import numpy as np

import pytesseract

# Windows: если tesseract не найден автоматически, укажите путь вручную
WIN_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
if shutil.which("tesseract") is None and os.path.exists(WIN_PATH):
    pytesseract.pytesseract.tesseract_cmd = WIN_PATH

try:
    pytesseract.get_tesseract_version()
    ENGINE = "tesseract"
except Exception:
    ENGINE = "easyocr"
    import easyocr
    reader = easyocr.Reader(["ru", "en"], gpu=False)

TESS_CONFIG = "--oem 1 --psm 6"   # нейросетевой движок LSTM, текст одним блоком


def prepare_variants(image_bytes):
    """Готовит несколько вариантов картинки: на тёмном и светлом фоне
    распознавание ведёт себя по-разному, поэтому пробуем все и берём лучший."""
    img = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # мелкий шрифт состава читается плохо - увеличиваем до ~2000 px по ширине
    scale = 2000 / gray.shape[1]
    if scale > 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    gray = cv2.fastNlMeansDenoising(gray, h=10)                         # убираем шум
    contrast = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)  # контраст

    _, otsu = cv2.threshold(contrast, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    adaptive = cv2.adaptiveThreshold(contrast, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                     cv2.THRESH_BINARY, 31, 10)
    variants = [contrast, otsu, adaptive]
    if np.mean(otsu) < 127:          # светлый текст на тёмном фоне (как на шоколадке)
        variants.append(cv2.bitwise_not(otsu))
    return variants


def text_score(text):
    """Качество распознавания: сколько получилось нормальных русских слов."""
    return len(re.findall(r"[А-Яа-яЁё]{3,}", text))


def extract_text_from_image(image_bytes):
    """Принимает байты изображения, возвращает лучший распознанный текст."""
    if ENGINE == "easyocr":
        variant = prepare_variants(image_bytes)[0]
        return " ".join(reader.readtext(variant, detail=0, paragraph=False))

    best_text, best_score = "", -1
    for variant in prepare_variants(image_bytes):
        text = pytesseract.image_to_string(variant, lang="rus+eng", config=TESS_CONFIG)
        if text_score(text) > best_score:
            best_text, best_score = text, text_score(text)
    return best_text
