"""Папка готового результата проекта (решение пользователя 2026-12-11).

Для каждого проекта — своя папка «Видео/Story Studio/<название проекта>» с тем, что нужно для загрузки на YouTube:
  видео.mp4, обложка 1–3.jpg, описание.txt (варианты названия, описание, тайм-коды, теги), субтитры.srt.
Обновляется сама после монтажа и после упаковки; можно открыть из программы.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from . import script


def root(settings: dict[str, Any]) -> Path:
    custom = str(settings.get("export_dir") or "").strip()
    return Path(custom) if custom else Path.home() / "Videos" / "Story Studio"


RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .")[:90].strip(" .")
    if name.split(".")[0].strip().upper() in RESERVED:  # «CON», «nul.txt» — Windows не даст создать такую папку
        name = f"_{name}"
    return name or "Проект"


def folder(con: sqlite3.Connection, pid: str) -> Path:
    from .routes.system import get_settings
    row = con.execute("SELECT title FROM projects WHERE id=?", (pid,)).fetchone()
    return root(get_settings(con)) / safe(row[0] if row else pid)


def text(pack: dict[str, Any]) -> str:
    parts = []
    titles = pack.get("titles") or []
    if titles:
        parts.append("НАЗВАНИЕ — варианты\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1)))
    if pack.get("description"):
        parts.append("ОПИСАНИЕ\n" + str(pack["description"]).strip())
    tc = pack.get("timecodes") or []
    if tc:
        parts.append("ТАЙМ-КОДЫ\n" + "\n".join(f"{t} {name}" for t, name in tc))
    tags = pack.get("tags") or []
    if tags:
        parts.append("ТЕГИ\n" + ", ".join(tags))
    return "\n\n".join(parts) + "\n"


def export(con: sqlite3.Connection, pid: str) -> Path:
    """Собрать (обновить) папку готового результата."""
    base = script.project_dir(con, pid)
    out = folder(con, pid)
    out.mkdir(parents=True, exist_ok=True)
    video = base / "video" / "final.mp4"
    if video.exists() and (not (out / "видео.mp4").exists() or (out / "видео.mp4").stat().st_mtime < video.stat().st_mtime):
        shutil.copyfile(video, out / "видео.mp4")
    from .script_job import project_settings
    srt = base / "video" / "subtitles.srt"
    want_srt = (project_settings(con, pid).get("video") or {}).get("srt", True)
    if srt.exists() and want_srt:
        shutil.copyfile(srt, out / "субтитры.srt")
    elif not want_srt:
        (out / "субтитры.srt").unlink(missing_ok=True)
    pj = base / "pack" / "pack.json"
    if pj.exists():
        pack = json.loads(pj.read_text(encoding="utf-8"))
        for i, c in enumerate(pack.get("covers_files") or [], 1):
            if (base / c).exists():
                shutil.copyfile(base / c, out / f"обложка {i}.jpg")
        (out / "описание.txt").write_text(text(pack), encoding="utf-8")
    return out


def contents(con: sqlite3.Connection, pid: str) -> dict[str, Any]:
    out = folder(con, pid)
    files = sorted(p.name for p in out.iterdir()) if out.exists() else []
    return {"path": str(out), "files": files}


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606 — своя папка результата, открыть в Проводнике
