"""Истории: сырые посты → фильтры → склейка оригинала с обновлениями → карточка истории."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from typing import Any

from . import db

UPDATE_RE = re.compile(r"\b(updates?|upd|part\s*\d+|final)\b", re.I)
STOP = {
    "the", "a", "an", "and", "or", "my", "me", "i", "to", "of", "for", "in", "on", "at", "is", "was", "with", "her", "his",
    "she", "he", "they", "it", "that", "this", "after", "about", "aita", "wibta", "aitah", "update", "updates", "final",
    "part", "tifu", "am", "be", "so", "now", "again", "re", "upd", "who", "what", "because", "him", "them", "their",
}


def is_update(title: str) -> bool:
    return bool(UPDATE_RE.search(title or ""))


def tokens(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", (title or "").lower()) if w not in STOP and len(w) > 2 and not w.isdigit()}


def similarity(a: str, b: str) -> float:
    x, y = tokens(a), tokens(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def links_to(body: str, post_id: str) -> bool:
    return bool(re.search(rf"/comments/{re.escape(post_id)}\b", body or "", re.I))


def mostly_english(text: str) -> bool:
    letters = [c for c in text[:3000] if c.isalpha()]
    return not letters or sum(c.isascii() for c in letters) / len(letters) > 0.9


def passes(p: dict[str, Any], d: dict[str, Any], opts: dict[str, Any] | None = None) -> str | None:
    """Почему пост не подходит направлению (None — подходит). opts — фильтры из окна поиска."""
    o = opts or {}
    if p.get("deleted"):
        return "удалён"
    if not p.get("is_self", True) or not p.get("body"):
        return "не текст"
    if p["words"] < o.get("min_words", d["minWords"]):
        return "мало слов"
    if p["score"] < o.get("min_upvotes", d["minUpvotes"]):
        return "мало голосов"
    if o.get("no_nsfw", True) and p.get("over_18"):
        return "NSFW"
    if o.get("english", True) and not mostly_english(p["title"] + " " + p["body"]):
        return "не английский"
    text = (p["title"] + " " + p["body"]).lower()
    if any(x.lower() in text for x in d.get("exclude", [])):
        return "исключено"
    return None


# ---- бесплатная предварительная оценка (без ИИ)

COMPILED_SUBS = {"bestofredditorupdates"}  # там пост уже собран вместе с обновлениями автора
INLINE_UPDATE_RE = re.compile(r"(?im)^\W{0,6}(final update|update|upd|edit)\b")
GENRE_WORDS = (
    "cheat", "affair", "betray", "divorce", "mother-in-law", "mil ", "in-laws", "revenge", "karma", "inherit", "will ",
    "secret", "pregnan", "paternity", "dna", "lied", "lying", "stole", "wedding", "estranged", "custody", "fiance", "fiancé",
    "humiliat", "kicked out", "disown", "golden child", "favorit", "the woods", "forest", "cabin", "stranger", "followed",
    "mistress", "other woman", "rich", "poor", "snob", "looked down", "adopted", "half-sister", "half-brother", "nursing home",
    "abusive", "regret",
)


def has_inline_updates(p: dict[str, Any]) -> bool:
    return (p.get("subreddit") or "").lower() in COMPILED_SUBS or bool(INLINE_UPDATE_RE.search(p.get("body") or ""))


def pre_rank(text: str, words: int, upvotes: int, comments: int, updates: bool) -> int:
    """0–100 по простым признакам: рейтинг, обсуждение, длина, обновления, темы жанра. Только для порядка, ИИ не вызывает."""
    import math
    t = text.lower()
    up = min(40.0, 10 * math.log10(max(upvotes, 0) + 1))  # 10 000 голосов → 40
    com = min(10.0, 2.5 * math.log10(max(comments, 0) + 1))
    if 1500 <= words <= 4500:
        ln = 20.0
    elif words < 1500:
        ln = 20.0 * max(words - 300, 0) / 1200
    else:
        ln = max(5.0, 20.0 - (words - 4500) / 300)
    genre = min(20.0, 5.0 * sum(1 for w in GENRE_WORDS if w in t))
    return round(up + com + ln + (10.0 if updates else 0.0) + genre)


def link_updates(original: dict[str, Any], author_posts: list[dict[str, Any]]) -> list[tuple[dict[str, Any], float, str]]:
    """Обновления того же автора после оригинала: ссылка на оригинал или похожий заголовок со словом update."""
    out = []
    for p in author_posts:
        if p["id"] == original["id"] or p["created_utc"] <= original["created_utc"] or p.get("deleted"):
            continue
        if links_to(p["body"], original["id"]):
            out.append((p, 0.95, "ссылается на оригинал"))
            continue
        if is_update(p["title"]):
            s = similarity(p["title"], original["title"])
            if s >= 0.25:
                out.append((p, round(0.5 + s / 2, 2), f"похожий заголовок ({s:.0%})"))
    return sorted(out, key=lambda t: t[0]["created_utc"])


def find_original(update: dict[str, Any], author_posts: list[dict[str, Any]]) -> dict[str, Any] | None:
    best, best_s = None, 0.0
    for p in author_posts:
        if p["id"] == update["id"] or p["created_utc"] >= update["created_utc"] or p.get("deleted"):
            continue
        if links_to(update["body"], p["id"]):
            return p
        s = similarity(p["title"], update["title"])
        if not is_update(p["title"]) and s > best_s:
            best, best_s = p, s
    return best if best_s >= 0.25 else None


# ---- запись в базу

def upsert_post(con: sqlite3.Connection, p: dict[str, Any]) -> None:
    con.execute(
        """INSERT INTO raw_posts (id,source,subreddit,author,title,body,url,created_utc,score,num_comments,fetched_at,last_verified_at,deleted,words)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET score=excluded.score, num_comments=excluded.num_comments, last_verified_at=excluded.last_verified_at,
             deleted=MAX(raw_posts.deleted, excluded.deleted),
             body=CASE WHEN excluded.deleted=1 THEN raw_posts.body ELSE excluded.body END,
             words=CASE WHEN excluded.deleted=1 THEN raw_posts.words ELSE excluded.words END""",
        (p["id"], p.get("source", "reddit"), p.get("subreddit"), p.get("author"), p["title"], p.get("body", ""), p.get("url"),
         p.get("created_utc"), p.get("score", 0), p.get("num_comments", 0), int(time.time()), int(time.time()),
         int(bool(p.get("deleted"))), p.get("words", 0)),
    )


def save_story(con: sqlite3.Connection, original: dict[str, Any], updates: list[tuple[dict[str, Any], float, str]],
               direction_id: str | None) -> str:
    sid = "r_" + original["id"] if original.get("source", "reddit") == "reddit" else original["id"]
    now = int(time.time())
    with db.tx(con):
        upsert_post(con, original)
        for u, _, _ in updates:
            upsert_post(con, u)
        total = original["words"] + sum(u["words"] for u, _, _ in updates)
        con.execute(
            """INSERT INTO stories (id,title,direction_id,status,words_total,updates_count,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET words_total=excluded.words_total, updates_count=excluded.updates_count,
                 updated_at=excluded.updated_at, direction_id=COALESCE(stories.direction_id, excluded.direction_id)""",
            (sid, original["title"], direction_id, "new", total, len(updates), now, now),
        )
        con.execute("INSERT OR IGNORE INTO story_parts (story_id,post_id,kind,ord,link_confidence,link_reason) VALUES (?,?,?,?,?,?)",
                    (sid, original["id"], "original", 0, 1.0, None))
        for i, (u, conf, why) in enumerate(updates, 1):
            con.execute(
                "INSERT INTO story_parts (story_id,post_id,kind,ord,link_confidence,link_reason) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(story_id,post_id) DO UPDATE SET ord=excluded.ord",
                (sid, u["id"], "update", i, conf, why))
    return sid


def known_part_ids(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT post_id FROM story_parts WHERE kind != 'original'")}


# ---- чтение

def _date(ts: int | None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts)) if ts else ""


# Сколько минут ролика даёт история без растягивания: пересказ ≈ 0,9 слова на слово оригинала, диктор ≈ 130 слов/мин
RETELL = 0.9


def est_minutes(words: int, wpm: int = 130) -> float:
    return round((words or 0) * RETELL / wpm, 1)


def channel_wpm(con: sqlite3.Connection) -> int:
    """Темп диктора на языке канала (Настройки → язык канала): у английского и испанского слов в минуту больше."""
    from .prompts import lang
    return int(lang(str(db.get_setting(con, "channel_language", "ru") or "ru"))["wpm"])


def story_view(con: sqlite3.Connection, sid: str, full: bool = False, wpm: int | None = None) -> dict[str, Any] | None:
    s = con.execute("SELECT s.*, d.name AS dname FROM stories s LEFT JOIN directions d ON d.id=s.direction_id WHERE s.id=?", (sid,)).fetchone()
    if not s:
        return None
    parts = con.execute(
        "SELECT p.*, sp.kind, sp.link_confidence, sp.link_reason FROM story_parts sp JOIN raw_posts p ON p.id=sp.post_id WHERE sp.story_id=? ORDER BY sp.ord",
        (sid,)).fetchall()
    o = parts[0] if parts else None
    sc = con.execute("SELECT * FROM story_scores WHERE story_id=?", (sid,)).fetchone()
    axes = json.loads(sc["axes_json"]) if sc else None
    from .usage import projects_using
    proj = projects_using(con, sid)[:1]  # в том числе сборники: вторая и дальше история
    return {
        "id": s["id"], "title": s["title"], "titleRu": s["title_ru"] or "", "subreddit": o["subreddit"] if o else "", "author": ("u/" + o["author"]) if o and o["author"] else "",
        "category": s["dname"] or "Без направления", "directionId": s["direction_id"],
        "summary": (sc["summary"] if sc else "") or s["summary_ru"] or "", "words": s["words_total"], "minutes": est_minutes(s["words_total"], wpm or channel_wpm(con)),
        "updates": s["updates_count"],
        "date": _date(max((p["created_utc"] or 0) for p in parts) if parts else s["created_at"]),
        "upvotes": o["score"] if o else 0, "comments": o["num_comments"] if o else 0,
        "score": sc["overall"] if sc else s["quick_score"], "quickScore": not sc and s["quick_score"] is not None, "scores": axes, "status": s["status"], "rejectReason": s["reject_reason"],
        "favorite": bool(s["favorite"]), "url": o["url"] if o else "", "hasResolution": bool(sc["has_resolution"]) if sc else False,
        "deleted": any(p["deleted"] for p in parts), "source": o["source"] if o else "manual", "projectId": proj[0] if proj else None,
        "parts": [{
            "kind": p["kind"], "title": p["title"], "date": _date(p["created_utc"]), "words": p["words"],
            "excerpt": p["body"] if full else p["body"][:400], "url": p["url"], "deleted": bool(p["deleted"]),
            "linkConfidence": p["link_confidence"], "linkReason": p["link_reason"],
        } for p in parts],
    }


def list_stories(con: sqlite3.Connection) -> list[dict[str, Any]]:
    ids = [r[0] for r in con.execute("SELECT id FROM stories ORDER BY updated_at DESC LIMIT 2000")]
    wpm = channel_wpm(con)
    return [v for v in (story_view(con, i, wpm=wpm) for i in ids) if v]


def full_text(con: sqlite3.Connection, sid: str) -> str:
    v = story_view(con, sid, full=True)
    if not v:
        return ""
    return "\n\n".join(f"### {p['title']}\n\n{p['excerpt']}" for p in v["parts"])
