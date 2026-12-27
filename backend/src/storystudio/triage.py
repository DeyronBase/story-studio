"""Быстрая разметка всех найденных историй (Haiku, пачками): русский заголовок, кратко по-русски, направление
по смыслу и быстрая оценка 0–100.

Зачем: сабреддиты у направлений общие (BestofRedditorUpdates есть в нескольких), поэтому по сабреддиту историю
не разложить — нужен смысл. Глубокая оценка Opus (scan → score) остаётся для лучших и заменяет быструю.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from . import db, llm, prompts, worker

log = logging.getLogger("storystudio.triage")
BATCH = 15

SYSTEM = ("You sort Reddit stories for a Russian-language YouTube storytelling channel. For every story give: a natural Russian "
          "title (not a word-for-word translation, a short catchy title of the story, up to 90 characters), a one-sentence Russian "
          "summary (up to 220 characters), the best matching direction id from the list, and a quick score 0-100 of how good it is "
          "for a narrated video (a clear conflict, emotions, a resolution, enough material). Answer with a JSON array only.")


def _prompt(items: list[dict[str, Any]], dirs: list[dict[str, Any]]) -> str:
    dl = "\n".join(f"- {d['id']}: {d['name']}" for d in dirs)
    st = "\n\n".join(f"[{x['id']}] r/{x['sub']} — {x['title']}\n{x['text'][:700]}" for x in items)
    return (f"DIRECTIONS:\n{dl}\n\nSTORIES:\n{st}\n\n"
            'Answer: [{"id": "...", "title_ru": "...", "summary_ru": "...", "direction": "d1", "score": 70}, ...] '
            "— one object per story, the same ids, JSON only.")


def parse(text: str) -> list[dict[str, Any]]:
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        out = json.loads(m.group(0))
    except ValueError:
        return []
    return [x for x in out if isinstance(x, dict) and x.get("id")]


def triage(con, ids: list[str], settings: dict[str, Any], progress=None) -> int:
    from . import stories
    dirs = [dict(r) for r in con.execute("SELECT id, name FROM directions")]
    valid = {d["id"] for d in dirs}
    done = 0
    for k in range(0, len(ids), BATCH):
        items = []
        for sid in ids[k:k + BATCH]:
            v = stories.story_view(con, sid, full=True)
            if v:
                items.append({"id": sid, "sub": v.get("subreddit", ""), "title": v["title"], "text": stories.full_text(con, sid)})
        if not items:
            continue
        try:
            ans = llm.ask("triage", prompts.uiz(SYSTEM), _prompt(items, dirs), settings)
        except llm.LLMError as e:
            raise worker.Transient(str(e)) from e
        got = {x["id"]: x for x in parse(ans.text)}
        with db.tx(con):
            for it in items:
                x = got.get(it["id"])
                if not x:
                    continue
                d = x.get("direction") if x.get("direction") in valid else None
                score = x.get("score")
                con.execute("UPDATE stories SET title_ru=?, summary_ru=?, quick_score=?, direction_id=COALESCE(?, direction_id) WHERE id=?",
                            (str(x.get("title_ru") or "")[:120] or None, str(x.get("summary_ru") or "")[:300] or None,
                             int(score) if isinstance(score, (int, float)) else None, d, it["id"]))
                if x.get("title_ru"):  # проект, названный английским заголовком, получает русский
                    con.execute("UPDATE projects SET title=? WHERE story_id=? AND title=?", (str(x["title_ru"])[:120], it["id"], it["title"]))
                done += 1
        if progress:
            progress(done, len(ids))
    return done


class TriageJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("triage", "native")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        from .routes.system import get_settings
        con = ctx.con
        where = "" if ctx.params.get("all") else " AND title_ru IS NULL"
        ids = [r[0] for r in con.execute(f"SELECT id FROM stories WHERE status!='rejected'{where} ORDER BY created_at DESC")]
        n = triage(con, ids, get_settings(con))
        log.info("разметка: %s из %s", n, len(ids))
        return None  # результат — в базе; очередь ждёт путь к файлу, а не текст


worker.register("triage", TriageJob())
