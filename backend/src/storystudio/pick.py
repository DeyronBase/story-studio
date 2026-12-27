"""Подбор историй под длительность ролика: одна длинная история или сборник из 2–3 историй одного направления.
Историю не растягиваем — ролик собирается из реального материала. Использованные истории не берутся повторно."""

from __future__ import annotations

import sqlite3
from typing import Any

from .prompts import MINUTES
from .stories import channel_wpm, story_view

MAX_STORIES = {"12": 2, "20": 3, "40": 4, "60": 5}


def free_stories(con: sqlite3.Connection, direction_id: str | None = None) -> list[dict[str, Any]]:
    """Истории, которые ещё не были ни в одном проекте и не отклонены, — лучшие по оценке сначала.
    Минуты — по темпу диктора на языке канала."""
    rows = con.execute(
        "SELECT s.id FROM stories s WHERE s.status IN ('new','shortlist') "
        "AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.story_id=s.id OR p.settings_json LIKE '%\"' || s.id || '\"%')"
        + (" AND s.direction_id=?" if direction_id else ""), (direction_id,) if direction_id else ()).fetchall()
    wpm = channel_wpm(con)
    out = [v for v in (story_view(con, r[0], wpm=wpm) for r in rows) if v]
    return sorted(out, key=lambda v: (v["score"] is None, -(v["score"] or 0), -v["words"]))


def pick(con: sqlite3.Connection, length: str, direction_id: str | None = None) -> dict[str, Any]:
    lo, hi = MINUTES.get(length, MINUTES["20"])
    pool = free_stories(con, direction_id)
    # одна история, если её хватает (не меньше 80% нижней границы и не больше верхней с запасом)
    for v in pool:
        if lo * 0.8 <= v["minutes"] <= hi * 1.15:
            return {"stories": [v], "minutes": v["minutes"], "enough": True}
    # сборник: лучшие истории, пока не наберём длительность
    chosen: list[dict[str, Any]] = []
    total = 0.0
    for v in pool:
        if len(chosen) >= MAX_STORIES.get(length, 3) or total >= lo:
            break
        if v["minutes"] < 3 or total + v["minutes"] > hi * 1.25:  # лучше чуть длиннее, чем растягивать
            continue
        chosen.append(v)
        total += v["minutes"]
    return {"stories": chosen, "minutes": round(total, 1), "enough": total >= lo * 0.8}
