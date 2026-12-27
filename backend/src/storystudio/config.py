"""Пути и параметры запуска. Данные пользователя живут отдельно от программы."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Story Studio"
VERSION = "0.1.0"
SUBDIRS = ("database", "projects", "library", "logs", "imports")


POINTER = Path.home() / ".storystudio-home"  # куда пользователь перенёс папку данных (Настройки → Данные)


_cache: dict[str, Path] = {}  # по значению STORYSTUDIO_HOME: файл-указатель и папки не перечитываются на каждый вызов


def data_dir() -> Path:
    """Папка данных: STORYSTUDIO_HOME, иначе выбранная в настройках, иначе %USERPROFILE%/StoryStudio."""
    env = os.environ.get("STORYSTUDIO_HOME") or ""
    root = _cache.get(env)
    if root is None:
        chosen = POINTER.read_text(encoding="utf-8").strip() if POINTER.is_file() else ""
        root = Path(env or chosen or (Path.home() / "StoryStudio"))
        for sub in SUBDIRS:
            (root / sub).mkdir(parents=True, exist_ok=True)
        _cache[env] = root
    return root


def forget_data_dir() -> None:
    """Папку данных сменили — следующий data_dir() прочитает указатель заново."""
    _cache.clear()


def db_path() -> Path:
    return data_dir() / "database" / "storystudio.db"
