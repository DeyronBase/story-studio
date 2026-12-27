"""Задание «перепроверка»: не удалили ли авторы свои посты (официальный /api/info, по 100 за запрос)."""

from __future__ import annotations

import time
from typing import Any

from . import db, reddit, scan_job, worker


class Recheck:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("info", "native")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        con = ctx.con
        ids = [r[0] for r in con.execute("SELECT id FROM raw_posts WHERE source='reddit' AND deleted=0")]
        if not ids:
            return None
        r = scan_job.make_client()
        if getattr(r, "kind", "") == "archive":  # архив не знает об удалении после сбора — честно не проверяем
            r.close()
            raise worker.Permanent("перепроверка удалённых постов работает только с ключами Reddit")
        try:
            got = {p["id"]: p for p in r.info(ids)}
        except reddit.RedditAuthError as e:
            raise worker.Permanent(str(e))
        except reddit.RedditError as e:
            raise worker.Transient(str(e))
        finally:
            r.close()
        now = int(time.time())
        with db.tx(con):
            for i in ids:
                p = got.get(i)
                gone = p is None or p["deleted"]
                con.execute("UPDATE raw_posts SET last_verified_at=?, deleted=MAX(deleted, ?), score=COALESCE(?, score) WHERE id=?",
                            (now, int(gone), p["score"] if p else None, i))
        return None


worker.register("recheck", Recheck())
