"""Чистка текста, который пишет ИИ, — без ИИ, по таблицам символов.

1. Невидимые символы, которыми могут метить текст ИИ (по образцу guillaumemeyer/watermarks-remover, MIT, слой A):
   нулевые пробелы и соединители, управление направлением письма, «теги», селекторы вариантов, мягкий перенос,
   любые другие форматирующие символы Unicode (категория Cf) — убираются.
2. Экзотические пробелы (неразрывный, узкий, тонкий, «em space»…) — обычный пробел.
3. Длинные тире (— ―) и «--» — короткое «-» (решение пользователя 2026-12-12; длинное тире — известный признак ИИ-текста).

Знак ударения (U+0301, «за́мок») — НЕ форматирующий, он остаётся: вычитка под голос ставит его нарочно.
"""
from __future__ import annotations

import re
import unicodedata

STRIP = {0x00AD, 0x034F, 0x061C, 0x115F, 0x1160, 0x17B4, 0x17B5, *range(0x180B, 0x1810), *range(0x200B, 0x2010),
         *range(0x202A, 0x202F), *range(0x2060, 0x2070), *range(0xFE00, 0xFE10), 0xFEFF, 0x3164, 0xFFA0, *range(0xFFF9, 0xFFFC)}
SPACES = {0x00A0, 0x1680, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000}
DASHES = re.compile(r"[ \t]*(?:—|―|--)[ \t]*")


def _drop(cp: int) -> bool:
    if cp in STRIP or 0xE0000 <= cp <= 0xE0FFF or 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000:
        return True
    return unicodedata.category(chr(cp)) == "Cf"


def clean(text: str) -> str:
    """Убрать невидимое, выровнять пробелы, длинные тире — в короткие. Переносы строк и абзацы сохраняются."""
    if not text:
        return text
    out = []
    for ch in text:
        cp = ord(ch)
        if cp in SPACES:
            out.append(" ")
        elif not _drop(cp):
            out.append(ch)
    s = "".join(out)

    def dash(m: re.Match) -> str:  # «Вера — врач» → «Вера - врач»; реплика «— Привет» в начале строки → «- Привет»
        at_line_start = m.start() == 0 or s[m.start() - 1] == "\n"
        at_line_end = m.end() == len(s) or s[m.end()] == "\n"
        return "- " if at_line_start else " -" if at_line_end else " - "
    s = DASHES.sub(dash, s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    return s.strip(" \t") if "\n" not in s else s


def strip_stress(text: str) -> str:
    """Знаки ударения — только для голоса; в субтитрах и описании их быть не должно."""
    return text.replace("\u0301", "")
