"""Этапы проекта для шагов вверху экрана проекта: Сценарий → Озвучка → Персонажи → Сцены → Видео.

Состояние каждого этапа считается по фактам — файлам проекта и заданиям очереди, а не по одному числу «шаг»:
этапы идут параллельно (озвучка вместе с персонажами и картинками), и видно каждый.
  state: done — готово, run — идёт, queue — в очереди, error — ошибка, todo — ещё не начат
  text:  короткая подпись под названием («12 из 43», «Пишется», «Ролик готов»)
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import script

# картинки — разные задания: портреты героев (draw:cast), картинки сцен (draw:scenes), всё сразу (draw:all — вручную)
KINDS = {"script": ("script", "script_edit"), "voice": ("voice",), "cast": ("plan", "draw:cast"),
         "scenes": ("draw:scenes", "draw:all"), "video": ("bgloops", "pack", "render")}


def _key(r: sqlite3.Row) -> str:
    if r["kind"] != "draw":
        return r["kind"]
    try:
        only = json.loads(r["params_json"] or "{}").get("only") or "all"
    except ValueError:
        only = "all"
    return f"draw:{only if only in ('cast', 'scenes') else 'all'}"


def _jobs(con: sqlite3.Connection, pid: str) -> dict[str, sqlite3.Row]:
    """Последнее незавершённое (или упавшее) задание каждого вида по проекту."""
    out: dict[str, sqlite3.Row] = {}
    for r in con.execute("SELECT * FROM jobs WHERE project_id=? AND status IN ('queued','running','paused','failed') ORDER BY id", (pid,)):
        out[_key(r)] = r
    return out


def _state(jobs: dict[str, sqlite3.Row], kinds: tuple[str, ...]) -> str | None:
    rs = [jobs[k] for k in kinds if k in jobs]
    if any(r["status"] == "failed" for r in rs):
        return "error"
    if any(r["status"] == "running" for r in rs):
        return "run"
    if rs:
        return "queue"
    return None


def stages(con: sqlite3.Connection, pid: str, note: str = "") -> list[dict[str, Any]]:
    base = script.project_dir(con, pid)
    jobs = _jobs(con, pid)
    out: list[dict[str, Any]] = []

    # сценарий
    v = script.latest(con, pid)
    st = _state(jobs, KINDS["script"])
    out.append({"id": "script", "state": st or ("done" if v else "todo"),
                "text": "Пишется" if st == "run" else f"{v['words']:,} слов".replace(",", " ") if v else "Ждёт"})

    # озвучка: сколько частей озвучено
    got = script.load(con, pid)
    secs = got[1] if got else []
    from .voice_job import manifest, todo
    try:
        m = manifest(con, pid)["sections"]
    except Exception:  # noqa: BLE001
        m = {}
    try:  # озвучена = есть звук по нынешнему тексту и голосу проекта — так же считает цепочка (voice_job.voice_ready)
        need = {s["id"] for s in todo(con, pid)[1]}
        voiced = [s for s in secs if s["id"] not in need]
    except Exception:  # noqa: BLE001 — голос не выбран и т. п.: считаем по файлам
        voiced = [s for s in secs if (m.get(s["id"]) or {}).get("file") and (base / "voice" / m[s["id"]]["file"]).exists()]
    st = _state(jobs, KINDS["voice"])
    secs_total = sum(float((m.get(s["id"]) or {}).get("seconds") or 0) for s in voiced)
    done = bool(secs) and len(voiced) == len(secs)
    out.append({"id": "voice", "state": st if st and not (done and st == "queue") else ("done" if done else "todo"),
                "text": (f"{int(secs_total // 60)}:{int(secs_total % 60):02d}" if done and st != "run"
                         else f"{len(voiced)} из {len(secs)} частей" if secs and (st or voiced) else "После сценария")})

    # персонажи и сцены — из плана
    plan: dict[str, Any] = {}
    pp = base / "plan.json"
    if pp.exists():
        try:
            plan = json.loads(pp.read_text(encoding="utf-8"))
        except ValueError:
            plan = {}
    chars = plan.get("characters", [])
    with_portrait = [c for c in chars if c.get("portrait") and (base / c["portrait"]).exists()]
    scenes = plan.get("scenes", [])
    with_image = [s for s in scenes if s.get("image") and (base / s["image"]).exists()]
    draw = _state(jobs, KINDS["scenes"])
    plan_st = _state(jobs, ("plan",))
    cast_done = bool(plan) and len(with_portrait) == len(chars)
    all_draw = _state(jobs, ("draw:all",))  # «всё сразу» рисует и портреты
    cast_st = plan_st or _state(jobs, ("draw:cast",)) or (all_draw if all_draw and not cast_done else None)
    out.append({"id": "cast", "state": cast_st or ("done" if cast_done else "todo"),
                "text": ("Claude продумывает" if plan_st == "run" else f"{len(with_portrait)} из {len(chars)} портретов"
                         if plan and not cast_done else f"{len(chars)} героев" if plan else "После сценария")})
    scenes_done = bool(scenes) and len(with_image) == len(scenes)
    sc_st = draw if draw and (cast_done or draw == "error") else ("queue" if draw else None)
    out.append({"id": "scenes", "state": sc_st or ("done" if scenes_done else "todo"),
                "text": (f"{len(with_image)} из {len(scenes)} картинок" if scenes and not scenes_done
                         else f"{len(scenes)} картинок" if scenes else "После персонажей")})

    # видео: фон, упаковка, монтаж. Упаковка в цепочке идёт сразу после портретов — к этапу «Видео» она относится,
    # только когда картинки сцен готовы (иначе «Видео» горело бы «идёт», пока рисуются сцены)
    final = (base / "video" / "render.json").exists() and (base / "video" / "final.mp4").exists()
    packed = (base / "pack" / "pack.json").exists()
    vkinds = KINDS["video"] if scenes_done else tuple(k for k in KINDS["video"] if k != "pack")
    vs = _state(jobs, vkinds)
    running = next((k for k in ("render", "pack", "bgloops") if k in vkinds and k in jobs and jobs[k]["status"] == "running"), None)
    text = ({"render": "Монтаж", "pack": "Упаковка", "bgloops": "Видео-петли фона"}[running] if running
            else "Ролик готов" if final else "Можно собирать" if packed else "После картинок и озвучки")
    if running == "render" and note.startswith("Монтаж"):
        text = note.replace("Монтаж: ", "")
    out.append({"id": "video", "state": vs or ("done" if final else "todo"), "text": text})
    return out
