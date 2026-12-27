"""Логи с маскировкой секретов: ключи, токены и пароли не попадают в файл ни при каких условиях."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from .config import data_dir

_known: set[str] = set()  # значения секретов, прочитанные в этом процессе

_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]+")
_PATTERNS = [
    re.compile(r"(?i)(authorization|bearer|token|secret|password|api[_-]?key|client[_-]?secret)(\"?\s*[:=]\s*\"?)([^\s\"',;&]+)"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
]


def remember_secret(value: str | None) -> None:
    """Запомнить значение секрета, чтобы вычищать его из любых сообщений."""
    if value and len(value) >= 4:
        _known.add(value)


def mask(text: str) -> str:
    for v in sorted(_known, key=len, reverse=True):
        text = text.replace(v, "•••")
    text = _BEARER.sub(lambda m: f"{m.group(1)} •••", text)
    text = _PATTERNS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}•••", text)
    text = _PATTERNS[1].sub("sk-•••", text)
    return text


class MaskingFormatter(logging.Formatter):
    """Маскирует готовую строку целиком: сообщение, трассировку ошибки (exc_info) и стек."""

    def format(self, record: logging.LogRecord) -> str:
        return mask(super().format(record))


def setup(level: int = logging.INFO) -> logging.Logger:
    log = logging.getLogger("storystudio")
    if log.handlers:
        return log
    log.setLevel(level)
    fmt = MaskingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = RotatingFileHandler(data_dir() / "logs" / "backend.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    sh = logging.StreamHandler()
    for h in (fh, sh):
        h.setFormatter(fmt)
        log.addHandler(h)
    return log
