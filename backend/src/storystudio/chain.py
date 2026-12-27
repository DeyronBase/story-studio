"""Цепочка проекта — что запускать дальше, когда этап готов. Этапы, которые не зависят друг от друга, идут параллельно
(каждый сервис — своя полоса очереди, worker.LANES):

    сценарий ─┬─ озвучка (Lumean) ──────────────────────────────────────────────────────────┐
              └─ персонажи и сцены (Claude) → Flow: портреты → обложки → сцены [→ петли фона] ─┴→ тайм-коды → проверка / монтаж

План сцен строится по тексту сценария, не по звуку, поэтому ему не нужно ждать озвучку. Обложкам нужны портреты героев,
поэтому упаковка идёт сразу после портретов. Последний закончивший этап (maybe_finish) дописывает тайм-коды по озвучке
и ставит проект на проверку перед монтажом (или сразу в монтаж).
"""
from __future__ import annotations

import json
import sqlite3
import threading

from . import script, worker

ACTIVE = ("queued", "running", "paused")
_lock = threading.Lock()  # две полосы закончили одновременно — проект заканчивается один раз


def active(con: sqlite3.Connection, pid: str, kinds: tuple[str, ...], exclude: int | None = None) -> bool:
    """Идёт ли по проекту задание этих видов. Задание, у которого все шаги уже готовы (последний шаг закончен, а статус
    ещё «running»), не считается: иначе две полосы, закончившие одновременно, ждали бы друг друга."""
    q = (f"SELECT 1 FROM jobs WHERE project_id=? AND id!=? AND status IN ({','.join('?' * len(ACTIVE))}) "
         f"AND kind IN ({','.join('?' * len(kinds))}) "
         "AND EXISTS (SELECT 1 FROM steps WHERE steps.job_id=jobs.id AND steps.status!='done') LIMIT 1")
    return con.execute(q, (pid, exclude or -1, *ACTIVE, *kinds)).fetchone() is not None


def start_after_script(con: sqlite3.Connection, pid: str) -> None:
    """Сценарий утверждён: озвучка и план сцен — одновременно."""
    if not active(con, pid, ("voice",)):
        worker.enqueue(con, "voice", {"chain": True}, project_id=pid, title="Озвучка")
    if not (script.project_dir(con, pid) / "plan.json").exists() and not active(con, pid, ("plan", "draw")):
        worker.enqueue(con, "plan", {}, project_id=pid, title="Персонажи и сцены")


def voice_done(con: sqlite3.Connection, pid: str) -> bool:
    from .voice_job import voice_ready
    return voice_ready(con, pid)


def images_done(con: sqlite3.Connection, pid: str) -> bool:
    from .script_job import project_settings
    p = script.project_dir(con, pid) / "plan.json"
    if not p.exists():
        return False
    if project_settings(con, pid).get("background") == "video":  # фон — свой видеофайл: картинки сцен не рисуются
        return True
    try:
        plan = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    base = p.parent
    return all(sc.get("image") and (base / sc["image"]).exists() for sc in plan.get("scenes", []))


def after_plan(con: sqlite3.Connection, pid: str) -> None:
    """Персонажи и сцены продуманы. В полосе Flow по порядку: портреты героев → обложки (им нужны портреты) → сцены.
    Обложки и описание готовы рано — параллельно с озвучкой, а не в самом конце.
    Повторный вызов (задание плана перезапущено после сбоя) ничего не ставит второй раз."""
    if active(con, pid, ("draw", "pack", "bgloops")) or (images_done(con, pid) and packed(con, pid)):
        return
    worker.enqueue(con, "draw", {"chain": True, "only": "cast"}, project_id=pid, title="Портреты героев")
    worker.enqueue(con, "pack", {"chain": True}, project_id=pid, title="Обложки, названия, описание")
    worker.enqueue(con, "draw", {"chain": True, "only": "scenes"}, project_id=pid, title="Картинки сцен")


def packed(con: sqlite3.Connection, pid: str) -> bool:
    pj = script.project_dir(con, pid) / "pack" / "pack.json"
    if not pj.exists():
        return False
    try:
        d = json.loads(pj.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(d.get("covers_files")) and all((pj.parent.parent / c).exists() for c in d["covers_files"])


def maybe_finish(con: sqlite3.Connection, pid: str, exclude: int | None = None) -> bool:
    """Последний закончивший этап (озвучка, сцены, обложки) проверяет, всё ли готово: дописывает тайм-коды по озвучке
    и ставит проект на проверку перед монтажом (или сразу в монтаж, если проверка выключена).
    Старые проекты без упаковки — ставит упаковку."""
    from .pack_job import fill_timecodes
    from .routes.system import get_settings
    from .script_job import project_settings, set_project
    with _lock:
        if active(con, pid, ("voice", "plan", "draw", "bgloops", "pack"), exclude):
            return False
        if not (voice_done(con, pid) and images_done(con, pid)):
            return False
        if not packed(con, pid):
            worker.enqueue(con, "pack", {"chain": True}, project_id=pid, title="Обложки, названия, описание")
            set_project(con, pid, "running", "Озвучка и картинки готовы — Claude и Flow делают упаковку", step=4)
            return True
    fill_timecodes(con, pid)
    if not project_settings(con, pid).get("reviewExport", get_settings(con).get("review_export", False)):
        worker.enqueue(con, "render", {}, project_id=pid, title="Монтаж")
        set_project(con, pid, "running", "Всё готово — монтаж", step=4)
    else:
        set_project(con, pid, "review", "Всё готово — проверьте и соберите ролик", step=4)
    return True

