"""Поиск историй без ключей Reddit — через открытый архив Arctic Shift (arctic-shift.photon-reddit.com).

Почему так: новые приложения Reddit API с ноября 2025 года одобряются вручную (почти только для модерации),
RSS Reddit закрыт с 13.11.2026, анонимные запросы к API Reddit отклоняются. Arctic Shift — бесплатный архив
публичных постов с открытым API; мы его не обходим и не нагружаем: пауза между запросами, повтор при «slow down».

Тот же набор методов, что у reddit.Reddit, поэтому поиск, импорт и склейка обновлений работают без изменений.
Особенности архива: посты появляются примерно через 2 дня; рейтинг перечитывается позже, но может отставать;
по рейтингу архив не сортирует — «лучшие за период» собираем по отрезкам периода и сортируем сами;
удаление поста после сбора архив не отражает, поэтому перепроверка удалённых — только с ключами Reddit.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from .reddit import RedditError, post_from_api

log = logging.getLogger(__name__)

BASE = "https://arctic-shift.photon-reddit.com/api"
UA = "StoryStudio/0.1 (personal story research tool)"
FIELDS = "id,subreddit,author,title,selftext,url,created_utc,score,num_comments,over_18"  # другие поля архив не принимает
PERIOD_DAYS = {"day": 1, "week": 7, "month": 31, "year": 365, "all": 3650}


class Archive:
    kind = "archive"

    def __init__(self, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep,
                 pause: float = 1.0, max_pages: int = 15, clock: Callable[[], float] = time.time):
        self.http = httpx.Client(base_url=BASE, headers={"User-Agent": UA}, timeout=60, transport=transport)
        self.sleep, self.pause, self.max_pages, self.clock = sleep, pause, max_pages, clock
        self._last = 0.0

    def _get(self, path: str, params: dict[str, Any], tries: int = 3) -> list[dict[str, Any]]:
        for attempt in range(tries):
            wait = self.pause - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.http.get(path, params=params)
            except httpx.HTTPError as e:
                err = f"архив не отвечает ({type(e).__name__})"
            else:
                try:
                    j = r.json()
                except ValueError:
                    j = {}
                if r.status_code == 200 and j.get("data") is not None:
                    return j["data"]
                err = j.get("error") or f"ошибка {r.status_code}"
                if r.status_code in (400, 404, 422) and "Timeout" not in err:
                    raise RedditError(f"архив: {err}")
            self.sleep(3 * (attempt + 1))  # «Timeout. Maybe slow down a bit» — ждём и повторяем
        raise RedditError(f"архив: {err}")

    def _posts(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [post_from_api(x) for x in rows if x.get("id")]

    def top(self, sub: str, t: str = "month", pages: int = 2) -> Iterator[dict[str, Any]]:
        """Посты сабреддита за период, по рейтингу. Архив отдаёт по 100 по времени и по рейтингу не сортирует:
        период делим на отрезки (их столько, сколько страниц, но не больше max_pages) и в каждом берём 100 самых новых —
        так «год» и «всё время» не сводятся к самым старым постам. Сортируем сами."""
        now = int(self.clock())
        start = now - PERIOD_DAYS.get(t, 31) * 86400
        n = max(1, min(pages, self.max_pages))
        step = (now - start) / n
        got: list[dict[str, Any]] = []
        for k in range(n - 1, -1, -1):  # от новых отрезков к старым
            lo, hi = int(start + k * step), (now if k == n - 1 else int(start + (k + 1) * step))
            try:
                rows = self._get("/posts/search", {"subreddit": sub, "after": lo, "before": hi, "limit": 100, "sort": "desc", "fields": FIELDS})
            except RedditError:
                if not got:
                    raise
                log.info("архив: r/%s — дальше отрезки не загрузились, берём собранные %d", sub, len(got))
                break
            got += self._posts(rows)
        return iter(sorted({p["id"]: p for p in got}.values(), key=lambda p: -p["score"]))

    def search(self, sub: str, q: str, t: str = "year", pages: int = 1) -> Iterator[dict[str, Any]]:
        """Поиск по словам архив часто не успевает выполнить — тогда просто ничего не добавляем."""
        after = int(self.clock() - PERIOD_DAYS.get(t, 365) * 86400)
        try:
            rows = self._get("/posts/search", {"subreddit": sub, "query": q, "after": after, "limit": 100, "fields": FIELDS}, tries=1)
        except RedditError as e:
            log.info("архив: поиск «%s» в r/%s не выполнен: %s", q, sub, e)
            return iter(())
        return iter(self._posts(rows))

    def user_posts(self, author: str, pages: int = 1) -> Iterator[dict[str, Any]]:
        return iter(self._posts(self._get("/posts/search", {"author": author, "limit": 100, "sort": "desc", "fields": FIELDS})))

    def info(self, ids: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), 100):
            out += self._posts(self._get("/posts/ids", {"ids": ",".join(ids[i:i + 100]), "fields": FIELDS}))
        return out

    def post(self, post_id: str) -> dict[str, Any]:
        got = self.info([post_id])
        if not got:
            raise RedditError("поста нет в архиве (новые появляются примерно через 2 дня)")
        return got[0]

    def close(self) -> None:
        self.http.close()
