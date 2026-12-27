"""Направления поиска: набор сообществ + ключевые слова + фильтры."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import db
from ..api import DB, Auth

router = APIRouter(prefix="/api/directions", dependencies=[Auth])

SUB_RE = re.compile(r"^[A-Za-z0-9_]{2,21}$")


def row_to_dir(r: sqlite3.Row, found: int = 0) -> dict[str, Any]:
    return {
        "id": r["id"], "name": r["name"], "color": r["color"], "enabled": bool(r["enabled"]),
        "subreddits": json.loads(r["subreddits_json"]), "keywords": json.loads(r["keywords_json"]),
        "exclude": json.loads(r["exclude_json"]), "minWords": r["min_words"], "minUpvotes": r["min_upvotes"],
        "requireUpdates": bool(r["require_updates"]), "found": found,
    }


def list_directions(con: sqlite3.Connection) -> list[dict[str, Any]]:
    counts = dict(con.execute("SELECT direction_id, COUNT(*) FROM stories GROUP BY direction_id").fetchall())
    return [row_to_dir(r, counts.get(r["id"], 0)) for r in con.execute("SELECT * FROM directions ORDER BY sort, id")]


class DirIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    enabled: bool | None = None
    subreddits: list[str] | None = None
    keywords: list[str] | None = None
    exclude: list[str] | None = None
    minWords: int | None = Field(default=None, ge=0, le=50000)
    minUpvotes: int | None = Field(default=None, ge=0, le=1_000_000)
    requireUpdates: bool | None = None


def _clean_subs(subs: list[str]) -> list[str]:
    out = []
    for s in subs:
        s = s.strip().removeprefix("r/").removeprefix("/r/")
        if not SUB_RE.match(s):
            raise HTTPException(400, f"неверное название сообщества: {s or '(пусто)'}")
        if s.lower() not in [x.lower() for x in out]:
            out.append(s)
    return out


def _clean_words(words: list[str]) -> list[str]:
    out = []
    for w in words:
        w = " ".join(w.split())
        if w and w.lower() not in [x.lower() for x in out]:
            out.append(w[:60])
    return out


@router.get("")
def get_all(con: sqlite3.Connection = DB) -> list[dict[str, Any]]:
    return list_directions(con)


@router.patch("/{did}")
def patch(did: str, body: DirIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    if not con.execute("SELECT 1 FROM directions WHERE id=?", (did,)).fetchone():
        raise HTTPException(404, "направление не найдено")
    cols: dict[str, Any] = {}
    if body.name is not None: cols["name"] = body.name.strip()
    if body.color is not None: cols["color"] = body.color
    if body.enabled is not None: cols["enabled"] = int(body.enabled)
    if body.subreddits is not None: cols["subreddits_json"] = json.dumps(_clean_subs(body.subreddits))
    if body.keywords is not None: cols["keywords_json"] = json.dumps(_clean_words(body.keywords), ensure_ascii=False)
    if body.exclude is not None: cols["exclude_json"] = json.dumps(_clean_words(body.exclude), ensure_ascii=False)
    if body.minWords is not None: cols["min_words"] = body.minWords
    if body.minUpvotes is not None: cols["min_upvotes"] = body.minUpvotes
    if body.requireUpdates is not None: cols["require_updates"] = int(body.requireUpdates)
    if cols:
        with db.tx(con):
            con.execute(f"UPDATE directions SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), did))
    return next(d for d in list_directions(con) if d["id"] == did)


@router.post("")
def create(body: DirIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    if not body.name:
        raise HTTPException(400, "нужно название")
    n = con.execute("SELECT COUNT(*) FROM directions").fetchone()[0]
    did = "d" + str(1 + max([int(r[0][1:]) for r in con.execute("SELECT id FROM directions WHERE id GLOB 'd[0-9]*'")] or [0]))
    palette = ["#f472b6", "#a78bfa", "#f87171", "#60a5fa", "#34d399", "#fbbf24", "#22d3ee", "#fb923c"]
    with db.tx(con):
        con.execute(
            "INSERT INTO directions (id,name,color,enabled,subreddits_json,keywords_json,exclude_json,min_words,min_upvotes,require_updates,sort) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (did, body.name.strip(), body.color or palette[n % len(palette)], 1, json.dumps(_clean_subs(body.subreddits or [])),
             json.dumps(_clean_words(body.keywords or []), ensure_ascii=False), json.dumps(_clean_words(body.exclude or []), ensure_ascii=False),
             1200 if body.minWords is None else body.minWords, 1000 if body.minUpvotes is None else body.minUpvotes,
             int(bool(body.requireUpdates)), n),
        )
    return next(d for d in list_directions(con) if d["id"] == did)


@router.delete("/{did}")
def delete(did: str, con: sqlite3.Connection = DB) -> dict[str, bool]:
    with db.tx(con):
        con.execute("UPDATE stories SET direction_id=NULL WHERE direction_id=?", (did,))
        con.execute("DELETE FROM directions WHERE id=?", (did,))
    return {"ok": True}


class SuggestIn(BaseModel):
    topic: str = Field(min_length=3, max_length=300)


SUGGEST_SYSTEM = """You help a Russian YouTube story channel find real stories on Reddit.
Given a topic described in Russian, propose a search direction: 3-6 REAL, active subreddits where people post long
first-person stories on this topic (with updates if possible), and 4-8 English keywords that appear in such posts.
Only subreddits you are confident exist. Answer with JSON only:
{"name": "короткое название по-русски", "subreddits": ["..."], "keywords": ["..."], "minWords": 800, "minUpvotes": 300,
 "why": "одно предложение по-русски: что там за истории"}"""


@router.post("/suggest")
def suggest(body: SuggestIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Claude подбирает сообщества Reddit и слова по теме, описанной словами; сообщества проверяются по архиву."""
    from .. import archive, llm
    from .system import get_settings
    try:
        ans = llm.ask("suggest_direction", SUGGEST_SYSTEM,
                      f"Topic (Russian): {body.topic}\n\nAnswer with ONE JSON object only, no table, no text around it:\n"
                      '{"name": "...", "subreddits": ["..."], "keywords": ["..."], "minWords": 800, "minUpvotes": 300, "why": "..."}',
                      get_settings(con))
        m = re.search(r"\{.*\}", ans.text, re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except ValueError:
            d = {}
        if not d.get("subreddits"):  # модель ответила текстом — берём упомянутые r/сообщества
            d["subreddits"] = list(dict.fromkeys(re.findall(r"\br/([A-Za-z0-9_]{3,21})", ans.text)))
    except llm.LLMError as e:
        raise HTTPException(400, f"Claude не подобрал: {e}")
    subs = [re.sub(r"^r/", "", str(x)).strip() for x in d.get("subreddits", []) if str(x).strip()][:8]
    ok: list[str] = []
    a = archive.Archive()
    try:
        for sub in subs:  # оставляем только сообщества, у которых в архиве есть посты
            try:
                if a._get("/posts/search", {"subreddit": sub, "limit": 1, "fields": "id"}):
                    ok.append(sub)
            except Exception:
                ok.append(sub)  # архив не ответил — не выбрасываем
    finally:
        a.close()
    return {"name": str(d.get("name", ""))[:60], "subreddits": ok, "keywords": [str(x) for x in d.get("keywords", [])][:10],
            "minWords": int(d.get("minWords") or 800), "minUpvotes": int(d.get("minUpvotes") or 300), "why": str(d.get("why", ""))[:300]}
