"""Очередь заданий с восстановлением после сбоя.

Задание (job) делится на шаги (steps). Шаг считается выполненным, только если status=done
И его выходной файл (если есть) существует с тем же SHA-256 (проверяется после перезапуска — только у незаконченных
заданий). После перезапуска «зависшие» шаги возвращаются в pending, готовые пропускаются — работа продолжается
с места остановки.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from . import db

log = logging.getLogger("storystudio.worker")


class Transient(Exception):
    """Временная ошибка (сеть, перегрузка сервиса) — шаг повторится позже. delay — своя пауза перед повтором, с."""

    def __init__(self, msg: str = "", delay: float | None = None) -> None:
        super().__init__(msg)
        self.delay = delay


class Permanent(Exception):
    """Ошибка, которую повтор не исправит — задание ждёт пользователя."""


class Paused(Exception):
    """Задание поставлено на паузу посреди шага: шаг вернётся в очередь, попытка не считается."""


@dataclass
class StepCtx:
    con: sqlite3.Connection
    job_id: int
    project_id: str | None
    step_key: str
    params: dict[str, Any]

    def _status(self) -> str | None:
        r = self.con.execute("SELECT status FROM jobs WHERE id=?", (self.job_id,)).fetchone()
        return r[0] if r else None

    def cancelled(self) -> bool:
        """Пора остановиться: задание отменено или поставлено на паузу."""
        return self._status() in (None, "cancelled", "paused")

    def paused(self) -> bool:
        return self._status() == "paused"

    def aborted(self) -> bool:
        """Задание отменено (не пауза): его итог не должен запускать цепочку и менять состояние проекта."""
        return self._status() in (None, "cancelled")


class Handler(Protocol):
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]: ...  # [(step_key, tier)]
    def run(self, ctx: StepCtx) -> str | None: ...  # путь к выходному файлу или None


HANDLERS: dict[str, Handler] = {}


def register(kind: str, handler: Handler) -> None:
    HANDLERS[kind] = handler


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now() -> int:
    return int(time.time())


def enqueue(con: sqlite3.Connection, kind: str, params: dict[str, Any] | None = None, project_id: str | None = None, title: str | None = None) -> int:
    if kind not in HANDLERS:
        raise KeyError(kind)
    params = params or {}
    plan = HANDLERS[kind].plan(params)
    with db.tx(con):
        pos = con.execute("SELECT COALESCE(MAX(queue_pos),0)+1 FROM jobs").fetchone()[0]
        cur = con.execute(
            "INSERT INTO jobs (project_id, kind, status, queue_pos, created_at, params_json, title) VALUES (?,?,?,?,?,?,?)",
            (project_id, kind, "queued", pos, now(), params_json(params), title),
        )
        jid = cur.lastrowid
        for i, (key, tier) in enumerate(plan):
            con.execute("INSERT INTO steps (job_id, ord, step_key, tier) VALUES (?,?,?,?)", (jid, i, key, tier))
    return jid


UNFINISHED = ("queued", "running", "paused", "failed")


def recover(con: sqlite3.Connection) -> int:
    """После перезапуска: running → pending; done без файла или с другим хешем → pending.
    Только у незаконченных заданий: у готовых выходные файлы (plan.json, pack.json, ролик) общие и законно меняются
    дальше — их не проверяем и не хешируем."""
    fixed = 0
    q = ",".join("?" * len(UNFINISHED))
    with db.tx(con):
        # починка: у готового задания все шаги готовы (раньше проверка хешей сбрасывала их в pending — «0 из 1»)
        con.execute("UPDATE steps SET status='done' WHERE status!='done' AND job_id IN (SELECT id FROM jobs WHERE status='done')")
        fixed += con.execute(f"UPDATE steps SET status='pending', started_at=NULL WHERE status='running' "
                             f"AND job_id IN (SELECT id FROM jobs WHERE status IN ({q}))", UNFINISHED).rowcount
        for r in con.execute(f"SELECT id, output_ref, output_sha256 FROM steps WHERE status='done' AND output_ref IS NOT NULL "
                             f"AND job_id IN (SELECT id FROM jobs WHERE status IN ({q}))", UNFINISHED).fetchall():
            p = Path(r["output_ref"])
            if not p.exists() or (r["output_sha256"] and sha256(p) != r["output_sha256"]):
                con.execute("UPDATE steps SET status='pending', output_ref=NULL, output_sha256=NULL WHERE id=?", (r["id"],))
                fixed += 1
        con.execute("UPDATE jobs SET status='queued', worker_pid=NULL WHERE status='running'")
    if fixed:
        log.info("восстановление: %s шагов вернулись в очередь", fixed)
    return fixed


def job_view(con: sqlite3.Connection, jid: int) -> dict[str, Any]:
    j = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    steps = [dict(r) for r in con.execute(
        "SELECT step_key, status, attempts, error_msg, started_at, finished_at FROM steps WHERE job_id=? ORDER BY ord", (jid,))]
    done = sum(s["status"] == "done" for s in steps)
    d = dict(j)
    d["params"] = json.loads(d.pop("params_json") or "{}")
    p = con.execute("SELECT title, current_stage FROM projects WHERE id=?", (d["project_id"],)).fetchone() if d.get("project_id") else None
    started = min((x["started_at"] for x in steps if x["started_at"]), default=None)
    finished = max((x["finished_at"] for x in steps if x["finished_at"]), default=None)
    return {**d, "steps": steps, "done": done, "total": len(steps), "project_title": p[0] if p else None,
            "note": p[1] if p and d["status"] == "running" else None, "started_at": started, "finished_at": finished}


def retry(con: sqlite3.Connection, jid: int) -> None:
    """Повторить упавшее задание: шаги с ошибкой снова в очередь, готовые не трогаем."""
    with db.tx(con):
        con.execute("UPDATE steps SET status='pending', attempts=0, next_retry_at=NULL, error_code=NULL, error_msg=NULL WHERE job_id=? AND status IN ('error','failed')", (jid,))
        con.execute("UPDATE jobs SET status='queued', error=NULL WHERE id=?", (jid,))


def set_status(con: sqlite3.Connection, jid: int, status: str) -> None:
    assert status in ("queued", "paused", "cancelled")
    con.execute("UPDATE jobs SET status=? WHERE id=? AND status NOT IN ('done')", (status, jid))


# Полосы очереди: каждый сервис — своя полоса, полосы работают одновременно (озвучка Lumean идёт, пока Flow рисует,
# а Claude пишет). Внутри полосы — строго по одному: Flow не получает два заказа разом, Lumean — две озвучки.
LANES: dict[str, set[str]] = {
    "voice": {"voice"},
    "flow": {"draw", "pack", "bgloops", "host", "styles", "flowfix"},
    "render": {"render"},
}


def lane_of(kind: str) -> str:
    return next((name for name, kinds in LANES.items() if kind in kinds), "claude")  # остальное — Claude, поиск, разметка


def _next_job(con: sqlite3.Connection, lane: str | None = None) -> sqlite3.Row | None:
    rows = con.execute("SELECT * FROM jobs WHERE status IN ('queued','running') ORDER BY queue_pos, id").fetchall()
    return next((r for r in rows if lane is None or lane_of(r["kind"]) == lane), None)


def run_once(con: sqlite3.Connection, sleep: Callable[[float], None] = time.sleep, lane: str | None = None) -> bool:
    """Выполнить один шаг первого задания в очереди (своей полосы). Возвращает False, если делать нечего."""
    job = _next_job(con, lane)
    if not job:
        return False
    jid = job["id"]
    con.execute("UPDATE jobs SET status='running', heartbeat_at=?, worker_pid=? WHERE id=? AND status IN ('queued','running')",
                (now(), os.getpid(), jid))
    # шаги идут строго по порядку: берём первый незавершённый, даже если он ждёт повтора
    step = con.execute("SELECT * FROM steps WHERE job_id=? AND status!='done' ORDER BY ord LIMIT 1", (jid,)).fetchone()
    if step is None:
        con.execute("UPDATE jobs SET status='done', error=NULL WHERE id=?", (jid,))
        return True
    if step["status"] == "error":
        con.execute("UPDATE jobs SET status='failed', error=COALESCE(error, ?) WHERE id=?", (step["error_msg"], jid))
        return True
    if step["status"] == "failed" and step["next_retry_at"] and step["next_retry_at"] > now():
        sleep(min(5.0, max(0.1, step["next_retry_at"] - time.time())))
        return True

    con.execute("UPDATE steps SET status='running', started_at=?, attempts=attempts+1 WHERE id=?", (now(), step["id"]))
    try:
        handler = HANDLERS.get(job["kind"])
        if handler is None:
            raise Permanent(f"неизвестный вид задания: {job['kind']}")
        ctx = StepCtx(con, jid, job["project_id"], step["step_key"], json.loads(job["params_json"] or "{}"))
        out = handler.run(ctx)
        con.execute(
            "UPDATE steps SET status='done', finished_at=?, output_ref=?, output_sha256=?, error_code=NULL, error_msg=NULL, next_retry_at=NULL WHERE id=?",
            (now(), out, sha256(out) if out else None, step["id"]),
        )
    except Paused:  # пауза — не ошибка: шаг ждёт продолжения, попытка не тратится
        con.execute("UPDATE steps SET status='pending', started_at=NULL, attempts=MAX(0, attempts-1) WHERE id=?", (step["id"],))
    except Transient as e:
        attempts = step["attempts"] + 1
        if attempts >= step["max_attempts"]:
            con.execute("UPDATE steps SET status='error', error_code='transient', error_msg=? WHERE id=?", (str(e)[:500], step["id"]))
        else:
            delay = e.delay if e.delay is not None else min(300, 2 ** attempts * 5) * (0.8 + random.random() * 0.4)
            con.execute("UPDATE steps SET status='failed', error_code='transient', error_msg=?, next_retry_at=? WHERE id=?",
                        (str(e)[:500], int(time.time() + delay), step["id"]))
    except Exception as e:  # Permanent и всё неожиданное
        log.exception("шаг %s упал", step["step_key"])
        con.execute("UPDATE steps SET status='error', error_code=?, error_msg=? WHERE id=?",
                    ("permanent" if isinstance(e, Permanent) else "crash", str(e)[:500], step["id"]))
        # отменённое задание остаётся отменённым
        con.execute("UPDATE jobs SET status='failed', error=? WHERE id=? AND status!='cancelled'", (str(e)[:500], jid))
    return True


class Worker:
    """Фоновые потоки внутри сервера — по одному на полосу очереди (Claude, озвучка, Flow, монтаж)."""

    def __init__(self, db_file: Path | None = None):
        self.db_file = db_file
        self._stop = threading.Event()
        self._wakes = {lane: threading.Event() for lane in ["claude", *LANES]}
        self.threads: list[threading.Thread] = []

    def start(self) -> None:
        con = db.connect(self.db_file)
        recover(con)
        con.close()
        for lane in self._wakes:
            t = threading.Thread(target=self._loop, args=(lane,), name=f"worker-{lane}", daemon=True)
            t.start()
            self.threads.append(t)

    def wake(self) -> None:
        for e in self._wakes.values():
            e.set()

    def stop(self) -> None:
        self._stop.set()
        self.wake()

    def _loop(self, lane: str) -> None:
        con = db.connect(self.db_file)
        wake = self._wakes[lane]
        awake = False
        while not self._stop.is_set():
            try:
                busy = run_once(con, sleep=lambda s: wake.wait(s), lane=lane)
            except Exception:
                log.exception("ошибка очереди (%s)", lane)
                busy = False
            # «Не давать компьютеру засыпать», пока полоса работает. В Windows запрет действует на поток, который его
            # поставил, — поэтому каждая полоса ставит и снимает свой; компьютер не спит, пока работает хоть одна.
            want = busy and bool(db.get_setting(con, "keep_awake", True))
            if want != awake:
                keep_awake(want)
                awake = want
            if not busy:
                wake.wait(2.0)
                wake.clear()
        keep_awake(False)
        con.close()


def keep_awake(on: bool) -> None:
    """Windows: не уходить в сон, пока идёт работа (SetThreadExecutionState). Экран может гаснуть."""
    if os.name != "nt":
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def params_json(p: dict[str, Any]) -> str:
    return json.dumps(p, ensure_ascii=False)
