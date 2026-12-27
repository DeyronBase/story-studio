"""Задание «поиск историй»: шаг на каждое направление, затем оценка быстрым ИИ.

Каждый шаг идемпотентен: посты и истории записываются через upsert, поэтому повтор шага
после сбоя ничего не дублирует.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from . import ai, archive, db, llm, prompts, reddit, stories, worker
from .routes.directions import list_directions

log = logging.getLogger("storystudio.scan")

# Можно подменить в тестах
def _client() -> reddit.Reddit | archive.Archive:
    """С ключами Reddit — официальный API; без них — открытый архив Arctic Shift."""
    try:
        return reddit.Reddit(reddit.Creds.from_store())
    except reddit.NoCredentials:
        return archive.Archive()


make_client: Callable[[], reddit.Reddit | archive.Archive] = _client


def _funnel(con, jid: int, key: str, data: dict[str, int]) -> None:
    db.set_setting(con, f"scan_funnel:{jid}:{key}", data)


def _saved_before(con, jid: int, did: str) -> int:
    """Сколько историй уже нашли другие направления этого поиска (для лимита «Сколько найти»)."""
    return sum(v.get("историй", 0) for k, v in funnel_parts(con, jid) if k != did)


class Scan:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [(f"dir:{d}", "native") for d in params["directions"]] + [("score", "cheap")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        if ctx.step_key == "score":
            self.score(ctx)
        else:
            self.direction(ctx, ctx.step_key.split(":", 1)[1])
        return None

    def direction(self, ctx: worker.StepCtx, did: str) -> None:
        con, p = ctx.con, ctx.params
        d = next((x for x in list_directions(con) if x["id"] == did), None)
        if not d:
            return
        r = make_client()  # без ключей Reddit — архив Arctic Shift, поэтому NoCredentials здесь не бывает
        f = {"получено": 0, "подошло": 0, "историй": 0, "с обновлениями": 0}
        try:
            seen: dict[str, dict[str, Any]] = {}
            t = p.get("period", "month")
            for sub in d["subreddits"]:
                if ctx.cancelled():
                    return
                try:
                    for post in r.top(sub, t=t, pages=p.get("pages", 4)):
                        seen[post["id"]] = post
                    for kw in (p["keywords"] if p.get("keywords") is not None else d["keywords"])[:p.get("max_keywords", 4)]:
                        for post in r.search(sub, kw, t="year" if t in ("month", "week") else t):
                            seen.setdefault(post["id"], post)
                except reddit.RedditAuthError as e:
                    raise worker.Permanent(str(e))
                except reddit.RedditError as e:
                    log.warning("r/%s: %s", sub, e)
            f["получено"] = len(seen)
            known_updates = stories.known_part_ids(con)
            removed = set(db.get_setting(con, "removed_posts", []) or [])
            opts = {k: p[k] for k in ("min_words", "min_upvotes", "no_nsfw", "english") if k in p}
            candidates = [x for x in seen.values() if x["id"] not in known_updates and not stories.passes(x, d, opts)]
            f["подошло"] = len(candidates)
            authors_done: dict[str, list[dict[str, Any]]] = {}
            limit = p.get("max_authors", 40)
            used: set[str] = set()  # посты, уже вошедшие в историю в этом проходе
            saved: set[str] = set()
            for post in sorted(candidates, key=lambda x: -x["score"]):
                if ctx.cancelled():
                    return
                if post["id"] in used:
                    continue
                if p.get("limit") and len(saved) + _saved_before(con, ctx.job_id, did) >= p["limit"]:
                    break
                author = post.get("author") or ""
                history: list[dict[str, Any]] = []
                if author and author != "[deleted]" and (author in authors_done or len(authors_done) < limit):
                    if author not in authors_done:
                        try:
                            authors_done[author] = list(r.user_posts(author))
                        except reddit.RedditError:
                            authors_done[author] = []
                    history = authors_done[author]
                original = post
                if stories.is_update(post["title"]):
                    found = stories.find_original(post, history)
                    if found and not found.get("deleted"):
                        original = found
                if original["words"] < d["minWords"] // 2 and original is not post:
                    original = post
                ups = stories.link_updates(original, history)
                if (d["requireUpdates"] or p.get("require_updates")) and not ups and not stories.has_inline_updates(original):
                    continue
                if original["id"] in used or original["id"] in removed:  # удалённые пользователем не возвращаются
                    continue
                sid = stories.save_story(con, original, ups, did)
                used.update([original["id"], *(u["id"] for u, _, _ in ups)])
                if sid not in saved:
                    saved.add(sid)
                    f["историй"] += 1
                    f["с обновлениями"] += bool(ups)
        finally:
            r.close()
            _funnel(con, ctx.job_id, did, f)

    def score(self, ctx: worker.StepCtx) -> None:
        con = ctx.con
        from .routes.system import get_settings

        s = get_settings(con)
        # ИИ оценивает только лучших по бесплатной предварительной оценке — остальные ждут, их можно оценить позже
        ids = [r[0] for r in con.execute(
            "SELECT s.id FROM stories s LEFT JOIN story_scores sc ON sc.story_id=s.id WHERE sc.story_id IS NULL AND s.status!='rejected'")]
        ranked = []
        for sid in ids:
            v = stories.story_view(con, sid)
            if v:
                text = stories.full_text(con, sid)
                ranked.append((stories.pre_rank(text, v["words"], v["upvotes"], v["comments"],
                                                v["updates"] > 0 or stories.has_inline_updates({"body": text})), sid))
        top = int(ctx.params.get("max_score", s.get("ai_score_top", 10)))
        todo = [sid for _, sid in sorted(ranked, reverse=True)[:top]]
        scored = rejected = 0
        for sid in todo:
            if ctx.cancelled():
                break
            _funnel(con, ctx.job_id, "~score", {"оценено": scored, "отклонено": rejected})
            v = stories.story_view(con, sid)
            try:
                ans = llm.ask("score_story", prompts.uiz(ai.SYSTEM), ai.score_prompt(stories.full_text(con, sid), v["words"] if v else 0), s)
                res = ai.parse_score(ans.text)
            except llm.LLMError as e:
                msg = str(e)
                if any(x in msg for x in ("не установлен", "нет ключа", "не подошёл", "не подключён")):
                    log.info("оценка пропущена: %s", e)
                    _funnel(con, ctx.job_id, "~score", {"оценено": scored, "отклонено": rejected, "без оценки": len(todo) - scored})
                    return  # истории остаются без оценки, это не ошибка поиска
                raise worker.Transient(msg)
            except Exception as e:  # неверный JSON и т.п.
                raise worker.Transient(f"оценка: {e}")
            reason = None
            p = ctx.params
            if p.get("require_resolution") and not res["has_resolution"]:
                reason = "нет развязки"
            elif p.get("no_minors") and res["minors_central"]:
                reason = "история о детях"
            elif p.get("cast") == "few" and res["main_characters"] > 3:
                reason = "много героев"
            elif p.get("cast") == "many" and 0 < res["main_characters"] < 4:
                reason = "мало героев"
            scored += 1
            rejected += bool(reason)
            with db.tx(con):
                if reason:
                    con.execute("UPDATE stories SET status='rejected', reject_reason=? WHERE id=? AND status='new'", (reason, sid))
                con.execute(
                    "INSERT OR REPLACE INTO story_scores (story_id,model,axes_json,overall,has_resolution,summary,scored_at,rubric_version) VALUES (?,?,?,?,?,?,?,?)",
                    (sid, ans.engine, json.dumps(res["axes"]), res["overall"], int(res["has_resolution"]), res["summary"], int(time.time()), ai.RUBRIC_VERSION))
        _funnel(con, ctx.job_id, "~score", {"оценено": scored, "отклонено": rejected})
        # новые истории — быстрая разметка (русский заголовок и кратко, направление по смыслу, быстрая оценка)
        worker.enqueue(con, "triage", {}, title="Разметка историй")


worker.register("scan", Scan())


def funnel_parts(con, jid: int) -> list[tuple[str, dict[str, int]]]:
    prefix = f"scan_funnel:{jid}:"
    return [(r[0][len(prefix):], json.loads(r[1])) for r in con.execute("SELECT key, value_json FROM settings WHERE key LIKE ?", (prefix + "%",))]


def funnel(con, jid: int) -> dict[str, int]:
    total: dict[str, int] = {}
    for _, part in funnel_parts(con, jid):
        for k, v in part.items():
            total[k] = total.get(k, 0) + v
    return total
