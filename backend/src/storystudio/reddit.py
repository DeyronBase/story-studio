"""Клиент официального Reddit Data API (oauth.reddit.com).

Только официальный доступ через одобренное приложение (script app): никакого скрейпинга,
обхода ограничений и чужих сервисов-зеркал. Лимит: не больше 60 запросов в минуту,
плюс подчиняемся заголовкам X-Ratelimit-*. User-Agent по правилам Reddit.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterator

import httpx

from . import secrets
from .config import VERSION
from .logs import remember_secret

log = logging.getLogger("storystudio.reddit")

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
GONE = ("[removed]", "[deleted]")


class RedditError(Exception):
    pass


class RedditAuthError(RedditError):
    pass


class NoCredentials(RedditError):
    pass


@dataclass
class Creds:
    client_id: str
    client_secret: str
    username: str | None = None
    password: str | None = None

    @classmethod
    def from_store(cls) -> "Creds":
        cid, sec = secrets.get_secret("reddit_client_id"), secrets.get_secret("reddit_client_secret")
        if not cid or not sec:
            raise NoCredentials("нет ключей Reddit")
        return cls(cid, sec, secrets.get_secret("reddit_username"), secrets.get_secret("reddit_password"))


def user_agent(username: str | None) -> str:
    return f"windows:studio.story.app:{VERSION} (by /u/{username or 'unknown'})"


def words(text: str) -> int:
    return len(re.findall(r"\b\w[\w'’-]*\b", text or ""))


def post_from_api(d: dict[str, Any]) -> dict[str, Any]:
    body = d.get("selftext") or ""
    gone = body in GONE or bool(d.get("removed_by_category")) or d.get("author") in (None, "[deleted]")
    return {
        "id": d["id"], "source": "reddit", "subreddit": d.get("subreddit"), "author": d.get("author"),
        "title": d.get("title") or "", "body": "" if body in GONE else body,
        "url": "https://www.reddit.com" + d["permalink"] if d.get("permalink") else d.get("url"),
        "created_utc": int(d.get("created_utc") or 0), "score": int(d.get("score") or 0),
        "num_comments": int(d.get("num_comments") or 0), "deleted": gone, "words": words(body),
        "over_18": bool(d.get("over_18")), "is_self": bool(d.get("is_self", True)),
    }


class RateLimiter:
    """Не чаще qpm запросов в минуту + пауза, если Reddit сказал, что лимит кончился."""

    def __init__(self, qpm: int = 60, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.interval = 60.0 / qpm
        self.clock, self.sleep = clock, sleep
        self.next_at = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            delay = self.next_at - self.clock()
            if delay > 0:
                self.sleep(delay)
            self.next_at = max(self.clock(), self.next_at) + self.interval

    def observe(self, headers: httpx.Headers) -> None:
        try:
            remaining = float(headers.get("x-ratelimit-remaining", "nan"))
            reset = float(headers.get("x-ratelimit-reset", "0"))
        except ValueError:
            return
        if remaining == remaining and remaining < 2:  # не NaN и почти исчерпан
            with self.lock:
                self.next_at = max(self.next_at, self.clock() + reset + 1)


class Reddit:
    def __init__(self, creds: Creds, transport: httpx.BaseTransport | None = None,
                 limiter: RateLimiter | None = None, sleep: Callable[[float], None] = time.sleep):
        self.creds = creds
        for v in (creds.client_secret, creds.password):
            if v:
                remember_secret(v)
        self.http = httpx.Client(transport=transport, timeout=30, headers={"User-Agent": user_agent(creds.username)})
        self.limiter = limiter or RateLimiter(sleep=sleep)
        self.sleep = sleep
        self.token: str | None = None
        self.token_until = 0.0

    # ---- авторизация
    def _auth(self) -> None:
        if self.creds.username and self.creds.password:
            data = {"grant_type": "password", "username": self.creds.username, "password": self.creds.password}
        else:
            data = {"grant_type": "client_credentials"}
        self.limiter.wait()
        r = self.http.post(TOKEN_URL, data=data, auth=(self.creds.client_id, self.creds.client_secret))
        if r.status_code in (400, 401, 403):
            raise RedditAuthError("Reddit не принял ключи")
        r.raise_for_status()
        j = r.json()
        if "access_token" not in j:
            raise RedditAuthError(j.get("error", "Reddit не выдал токен"))
        self.token = j["access_token"]
        remember_secret(self.token)
        self.token_until = time.time() + int(j.get("expires_in", 3600)) - 60

    # ---- запрос с повторами
    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        params = {"raw_json": 1, **(params or {})}
        for attempt in range(5):
            if not self.token or time.time() >= self.token_until:
                self._auth()
            self.limiter.wait()
            try:
                r = self.http.get(API + path, params=params, headers={"Authorization": f"bearer {self.token}"})
            except httpx.TransportError as e:
                log.warning("сеть: %s", e)
                self.sleep(min(60, 2 ** attempt * 2))
                continue
            self.limiter.observe(r.headers)
            if r.status_code == 401:
                self.token = None
                continue
            if r.status_code == 429 or r.status_code >= 500:
                self.sleep(min(120, 2 ** attempt * 5))
                continue
            if r.status_code in (403, 404):
                raise RedditError(f"{path}: недоступно ({r.status_code})")
            r.raise_for_status()
            return r.json()
        raise RedditError(f"{path}: Reddit не отвечает")

    # ---- методы
    def _listing(self, path: str, params: dict[str, Any], pages: int) -> Iterator[dict[str, Any]]:
        after = None
        for _ in range(pages):
            j = self.get(path, {**params, "limit": 100, **({"after": after} if after else {})})
            data = j.get("data", {})
            for ch in data.get("children", []):
                if ch.get("kind") == "t3":
                    yield post_from_api(ch["data"])
            after = data.get("after")
            if not after:
                break

    def top(self, sub: str, t: str = "month", pages: int = 2) -> Iterator[dict[str, Any]]:
        return self._listing(f"/r/{sub}/top", {"t": t}, pages)

    def search(self, sub: str, q: str, t: str = "year", pages: int = 1) -> Iterator[dict[str, Any]]:
        return self._listing(f"/r/{sub}/search", {"q": q, "restrict_sr": 1, "sort": "top", "t": t, "type": "link"}, pages)

    def user_posts(self, author: str, pages: int = 1) -> Iterator[dict[str, Any]]:
        return self._listing(f"/user/{author}/submitted", {"sort": "new"}, pages)

    def info(self, ids: list[str]) -> list[dict[str, Any]]:
        """Перепроверка постов (удалены ли). До 100 за запрос."""
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), 100):
            j = self.get("/api/info", {"id": ",".join("t3_" + x for x in ids[i:i + 100])})
            out += [post_from_api(c["data"]) for c in j.get("data", {}).get("children", []) if c.get("kind") == "t3"]
        return out

    def post(self, post_id: str) -> dict[str, Any]:
        got = self.info([post_id])
        if not got:
            raise RedditError("пост не найден")
        return got[0]

    def close(self) -> None:
        self.http.close()




def post_id_from_url(url: str) -> str | None:
    m = re.search(r"/comments/([a-z0-9]{5,10})", url, re.I) or re.search(r"redd\.it/([a-z0-9]{5,10})", url, re.I)
    return m.group(1).lower() if m else None
