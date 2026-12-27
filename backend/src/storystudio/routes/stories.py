"""Истории: список, карточка, статусы, импорт, запуск поиска."""

from __future__ import annotations

import sqlite3
import time
import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db, reddit, scan_job, stories, worker
from ..api import DB, Auth
from ..usage import projects_using
from .directions import list_directions

router = APIRouter(prefix="/api", dependencies=[Auth])


@router.get("/stories")
def get_stories(con: sqlite3.Connection = DB) -> list[dict[str, Any]]:
    return stories.list_stories(con)


@router.get("/stories/{sid}")
def get_story(sid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    v = stories.story_view(con, sid, full=True)
    if not v:
        raise HTTPException(404, "история не найдена")
    return v


class StoryPatch(BaseModel):
    status: Literal["new", "shortlist", "rejected"] | None = None
    favorite: bool | None = None
    rejectReason: str | None = Field(default=None, max_length=200)


@router.patch("/stories/{sid}")
def patch_story(sid: str, body: StoryPatch, con: sqlite3.Connection = DB) -> dict[str, Any]:
    if not con.execute("SELECT 1 FROM stories WHERE id=?", (sid,)).fetchone():
        raise HTTPException(404, "история не найдена")
    with db.tx(con):
        if body.status is not None:
            con.execute("UPDATE stories SET status=?, reject_reason=?, updated_at=? WHERE id=? AND status NOT IN ('in_production','produced')",
                        (body.status, body.rejectReason if body.status == "rejected" else None, int(time.time()), sid))
        if body.favorite is not None:
            con.execute("UPDATE stories SET favorite=? WHERE id=?", (int(body.favorite), sid))
    return stories.story_view(con, sid)  # type: ignore[return-value]


class ImportIn(BaseModel):
    url: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, max_length=300)
    text: str | None = Field(default=None, max_length=200_000)
    directionId: str | None = None
    kind: Literal["story", "script"] = "story"  # своя история (Claude пишет по ней сценарий) или готовый сценарий (слово в слово)


@router.post("/stories/import")
def import_story(body: ImportIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    if body.url:
        pid = reddit.post_id_from_url(body.url)
        if not pid:
            raise HTTPException(400, "не похоже на ссылку на пост Reddit")
        r = scan_job.make_client()  # без ключей Reddit — архив Arctic Shift
        try:
            post = r.post(pid)
            if post["deleted"]:
                raise HTTPException(400, "пост удалён автором")
            history = list(r.user_posts(post["author"])) if post.get("author") else []
        except reddit.RedditError as e:
            raise HTTPException(502, str(e))
        finally:
            r.close()
        original = post
        if stories.is_update(post["title"]):
            original = stories.find_original(post, history) or post
        sid = stories.save_story(con, original, stories.link_updates(original, history), body.directionId)
    elif body.text and body.text.strip():
        text = body.text.strip()
        title = (body.title or text.splitlines()[0])[:200].strip()
        post = {"id": "m_" + uuid.uuid4().hex[:10], "source": "script" if body.kind == "script" else "manual", "subreddit": None, "author": None, "title": title,
                "body": text, "url": None, "created_utc": int(time.time()), "score": 0, "num_comments": 0,
                "deleted": False, "words": reddit.words(text)}
        sid = stories.save_story(con, post, [], body.directionId)
        con.execute("UPDATE stories SET title_ru=? WHERE id=?", (title, sid))  # своё название — уже на нужном языке
    else:
        raise HTTPException(400, "нужна ссылка или текст")
    return stories.story_view(con, sid)  # type: ignore[return-value]


class ScanIn(BaseModel):
    directions: list[str] | None = None
    period: Literal["week", "month", "year", "all"] = "month"
    min_words: int | None = Field(default=None, ge=0, le=50000)
    min_upvotes: int | None = Field(default=None, ge=0, le=1_000_000)
    limit: int | None = Field(default=None, ge=1, le=500)
    english: bool = True
    no_nsfw: bool = True
    require_updates: bool = False
    require_resolution: bool = False
    no_minors: bool = False
    cast: Literal["any", "few", "many"] = "any"
    keywords: list[str] | None = Field(default=None, max_length=30)


@router.post("/scan")
def start_scan(body: ScanIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    running = con.execute("SELECT id FROM jobs WHERE kind='scan' AND status IN ('queued','running')").fetchone()
    if running:
        return worker.job_view(con, running[0])
    dirs = [d["id"] for d in list_directions(con) if d["enabled"] and (body.directions is None or d["id"] in body.directions)]
    if not dirs:
        raise HTTPException(400, "нет включённых направлений")
    params = {k: v for k, v in body.model_dump().items() if v is not None}
    params["directions"] = dirs
    jid = worker.enqueue(con, "scan", params, title="Поиск историй")
    request.app.state.worker.wake()
    return worker.job_view(con, jid)


@router.get("/scan/{jid}")
def scan_status(jid: int, con: sqlite3.Connection = DB) -> dict[str, Any]:
    if not con.execute("SELECT 1 FROM jobs WHERE id=? AND kind='scan'", (jid,)).fetchone():
        raise HTTPException(404, "поиск не найден")
    return {**worker.job_view(con, jid), "funnel": scan_job.funnel(con, jid)}


@router.delete("/stories/{sid}")
def delete_story(sid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Удалить историю вместе с её постами и оценкой. Если по ней есть проект — сначала удалите проект."""
    if not con.execute("SELECT 1 FROM stories WHERE id=?", (sid,)).fetchone():
        raise HTTPException(404, "история не найдена")
    if projects_using(con, sid):  # в том числе сборник, где история не первая
        raise HTTPException(409, "по этой истории есть проект — сначала удалите проект")
    with db.tx(con):
        posts = [r[0] for r in con.execute("SELECT post_id FROM story_parts WHERE story_id=?", (sid,))]
        # запомнить: при следующем поиске эта история не вернётся
        db.set_setting(con, "removed_posts", list(dict.fromkeys([*(db.get_setting(con, "removed_posts", []) or []), *posts]))[-5000:])
        con.execute("DELETE FROM story_parts WHERE story_id=?", (sid,))
        con.execute("DELETE FROM story_scores WHERE story_id=?", (sid,))
        con.execute("DELETE FROM stories WHERE id=?", (sid,))
        for pid in posts:  # пост, не входящий в другие истории, — тоже
            if not con.execute("SELECT 1 FROM story_parts WHERE post_id=?", (pid,)).fetchone():
                con.execute("DELETE FROM raw_posts WHERE id=?", (pid,))
    return {"ok": True}
