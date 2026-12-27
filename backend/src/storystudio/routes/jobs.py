"""Очередь заданий: список, повтор, пауза, отмена."""

from __future__ import annotations

import time

import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from .. import db, worker
from ..api import DB, Auth

router = APIRouter(prefix="/api/jobs", dependencies=[Auth])


@router.get("")
def list_jobs(con: sqlite3.Connection = DB) -> list[dict[str, Any]]:
    ids = [r[0] for r in con.execute("SELECT id FROM jobs ORDER BY CASE WHEN status IN ('done','cancelled') THEN 1 ELSE 0 END, queue_pos DESC LIMIT 100")]
    return [worker.job_view(con, i) for i in ids]


@router.post("/clear")
def clear(con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Убрать из «Очереди» завершённые, упавшие и остановленные задания (работающие и ждущие остаются)."""
    with db.tx(con):
        ids = [r[0] for r in con.execute("SELECT id FROM jobs WHERE status IN ('done','failed','cancelled')")]
        for j in ids:
            con.execute("DELETE FROM steps WHERE job_id=?", (j,))
            pre = f"scan_funnel:{j}:"  # воронка поиска (scan_job) — только для этого задания
            con.execute("DELETE FROM settings WHERE substr(key, 1, ?)=?", (len(pre), pre))
        con.execute("DELETE FROM jobs WHERE status IN ('done','failed','cancelled')")
    return {"removed": len(ids)}


@router.post("/{jid}/{action}")
def act(jid: int, action: str, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    if not con.execute("SELECT 1 FROM jobs WHERE id=?", (jid,)).fetchone():
        raise HTTPException(404, "задание не найдено")
    if action == "retry":
        worker.retry(con, jid)
    elif action in ("pause", "resume", "cancel"):
        worker.set_status(con, jid, {"pause": "paused", "resume": "queued", "cancel": "cancelled"}[action])
        if action == "cancel":  # проект не должен «висеть» с надписью отменённого шага
            row = con.execute("SELECT project_id, title FROM jobs WHERE id=?", (jid,)).fetchone()
            if row and row[0]:
                con.execute("UPDATE projects SET status='review', current_stage=?, updated_at=? WHERE id=? AND status IN ('running','waiting')",
                            (f"Остановлено: {row[1]}", int(time.time()), row[0]))
    else:
        raise HTTPException(400, "неизвестное действие")
    request.app.state.worker.wake()
    return worker.job_view(con, jid)
