"""Lumean — озвучка голосами ElevenLabs (тот же сервис, что в ASTRA: pipeline/adapters/lumean.py).

API: https://api.lumean.app/api/public, ключ в заголовке X-API-KEY (хранится в защищённом хранилище Windows).
Голос в Lumean — это «шаблон» (template): голос ElevenLabs + модель + настройки. «Добавить голос» = создать шаблон
из голоса каталога, взяв настройки (модель, формат звука) у существующего шаблона того же языка.
"""

from __future__ import annotations

import copy
from typing import Any

import httpx

from . import secrets
from .logs import remember_secret

BASE = "https://api.lumean.app/api/public"
SERVICE = "elevenlabs"
PREFIX = "StoryStudio · "
_refreshing: set[str] = set()  # языки, чей каталог сейчас обновляется в фоне


class LumeanError(Exception):
    pass


NARRATION = {"narrative_story", "audiobook", "informative_educational"}


def voice_row(v: dict[str, Any], language: str) -> dict[str, Any]:
    x = v.get("details") or {}
    return {
        "voiceId": v["voice_id"], "name": v.get("name", ""), "description": " ".join(str(x.get("description") or v.get("description") or "").split())[:240],
        "gender": x.get("gender") or v.get("gender") or "", "age": x.get("age") or v.get("age") or "", "accent": x.get("accent") or "",
        "useCase": x.get("use_case") or "", "native": (x.get("language") or "") == language, "featured": bool(x.get("featured")),
        "usageYear": int(x.get("usage_character_count_1y") or 0), "usageWeek": int(x.get("usage_character_count_7d") or 0),
        "added": int(x.get("cloned_by_count") or 0), "preview": v.get("preview_url") or "",
    }


def rank(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Рейтинг: родной язык, использование за год, добавления, голос для историй. Лучшие 10 родных помечаются."""
    import math
    for r in rows:
        r["score"] = round(math.log10(r["usageYear"] + 1) + 0.5 * math.log10(r["added"] + 1)
                           + (1.0 if r["useCase"] in NARRATION else 0) + (0.5 if r["featured"] else 0), 2)
    rows.sort(key=lambda r: (not r["native"], -r["score"]))
    for i, r in enumerate(rows):
        r["top"] = r["native"] and i < 10
    return rows


class Lumean:
    def __init__(self, key: str | None = None, transport: httpx.BaseTransport | None = None) -> None:
        key = key if key is not None else secrets.get_secret("lumean_api_key")
        if not key:
            raise LumeanError("нет ключа Lumean — Настройки → Подключения → Lumean → Ключи")
        remember_secret(key)
        self.http = httpx.Client(base_url=BASE, headers={"X-API-KEY": key, "Accept": "application/json"}, timeout=40, transport=transport)

    def close(self) -> None:
        self.http.close()

    def _call(self, method: str, url: str, **kw: Any) -> Any:
        """Запрос к Lumean: обрыв связи и таймаут — тоже LumeanError (задание повторит позже, а не упадёт)."""
        try:
            r = self.http.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise LumeanError(f"Lumean: нет связи ({type(e).__name__})")
        return self._data(r)

    def _data(self, r: httpx.Response) -> Any:
        try:
            j = r.json()
        except ValueError:
            raise LumeanError(f"Lumean: ошибка {r.status_code}")
        if r.status_code in (401, 403):
            raise LumeanError("Lumean не принял ключ")
        if not isinstance(j, dict):
            raise LumeanError(f"Lumean: непонятный ответ ({r.status_code})")
        if r.status_code >= 400 or j.get("success") is False:
            raise LumeanError(f"Lumean: {j.get('message') or r.status_code}")
        d = j.get("data")
        return d if d is not None else {}

    # ---- каталог ElevenLabs
    def catalog(self, language: str = "ru", gender: str = "", age: str = "", search: str = "", page: int = 1,
                narration: bool = False) -> dict[str, Any]:
        """Каталог ElevenLabs по языку — лучшие сверху. Сам каталог не сортирует, поэтому скачиваем его целиком
        (раз в сутки, кэш в папке данных) и ранжируем по настоящему использованию голоса за год и числу добавлений.
        Голоса, для которых язык родной, — выше голосов, которые «тоже умеют» на нём говорить (с акцентом)."""
        rows = self.full_catalog(language)
        q = search.strip().lower()
        sel = [r for r in rows if (not gender or r["gender"] == gender) and (not age or r["age"] == age)
               and (not q or q in r["name"].lower() or q in r["description"].lower())
               and (not narration or r["useCase"] in NARRATION)]
        per = 24
        start = (max(1, page) - 1) * per
        return {"items": sel[start:start + per], "hasMore": len(sel) > start + per, "page": max(1, page), "total": len(sel)}

    def full_catalog(self, language: str) -> list[dict[str, Any]]:
        """Весь каталог голосов языка. Хранится сутки; устаревший отдаётся сразу, а свежий докачивается в фоне —
        окно «Добавить голос» не ждёт по 40 секунд."""
        import json
        import threading
        import time

        from .config import data_dir
        cache = data_dir() / "library" / f"voices-elevenlabs-{language}.json"
        try:
            rows = json.loads(cache.read_text(encoding="utf-8"))
            if cache.stat().st_mtime < time.time() - 86400 and language not in _refreshing:
                _refreshing.add(language)

                def refresh() -> None:
                    lu = None
                    try:
                        lu = Lumean()
                        lu._download_catalog(language, cache)
                    except Exception:  # noqa: BLE001 — не обновилось — остаётся вчерашний
                        pass
                    finally:
                        if lu:
                            lu.close()
                        _refreshing.discard(language)
                threading.Thread(target=refresh, daemon=True).start()
            return rows
        except (OSError, ValueError):
            return self._download_catalog(language, cache)

    def _download_catalog(self, language: str, cache) -> list[dict[str, Any]]:
        """Скачать каталог: по 8 страниц одновременно; страницы, на которые провайдер ответил «недоступен», — повторно."""
        import json
        import time
        from concurrent.futures import ThreadPoolExecutor

        def page(n: int) -> dict[str, Any] | None:
            for attempt in range(4):
                try:
                    return self._call("GET", "/voices", params={"provider": SERVICE, "language": language, "page": n, "per_page": 30})
                except LumeanError:
                    time.sleep(1.5 * (attempt + 1))
            return None
        first = page(1)
        raw: list[dict[str, Any]] = list((first or {}).get("items", []))
        n, more = 2, bool(first and first.get("has_more"))
        with ThreadPoolExecutor(max_workers=8) as ex:
            while more and n <= 40:
                got = list(ex.map(page, range(n, n + 8)))
                for d in got:
                    if d is None:
                        continue
                    raw += d.get("items", [])
                more = all(d is not None and d.get("has_more") for d in got)
                n += 8
        if not raw:
            raise LumeanError("каталог голосов сейчас недоступен — попробуйте позже")
        seen: set[str] = set()
        raw = [v for v in raw if v.get("voice_id") and not (v["voice_id"] in seen or seen.add(v["voice_id"]))]
        rows = rank([voice_row(v, language) for v in raw])
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return rows

    def voice_info(self, voice_id: str) -> dict[str, str] | None:
        """Имя и пример голоса по его ID (поиск в каталоге). Ссылка на пример живёт недолго — берём свежую."""
        d = self._call("GET", "/voices", params={"provider": SERVICE, "page": 1, "per_page": 5, "voice_id": voice_id})
        v = next((x for x in d.get("items", []) if x.get("voice_id") == voice_id), None)
        return {"name": v.get("name", ""), "preview": v.get("preview_url") or "", "gender": v.get("gender") or "",
                "age": v.get("age") or ""} if v else None

    # ---- заказы озвучки
    def preview(self, template_id: str, text: str) -> dict[str, Any]:
        """Бесплатный расчёт цены без заказа. → {lmc, chars, ready}"""
        d = self._call("POST", "/orders/chunks/preview", json={"template_id": template_id, "input_text": text})
        sm = d.get("summary") or {}
        return {"lmc": float(sm.get("cost_lmc") or 0), "chars": int(sm.get("total_effective_length") or len(text)),
                "ready": d.get("status") == "ready", "blocked": bool(sm.get("has_blocked_content"))}

    def create_order(self, template_id: str, text: str, name: str) -> str:
        d = self._call("POST", "/orders", json={"template_id": template_id, "input_text": text, "name": name[:250]})
        if not isinstance(d, dict) or not d.get("id"):
            raise LumeanError("Lumean не вернул номер заказа")
        return str(d["id"])

    def find_order(self, name: str) -> dict[str, Any] | None:
        """Заказ с таким именем (если сеть оборвалась после создания — чтобы не заплатить дважды)."""
        d = self._call("GET", "/orders", params={"search": name, "per_page": 20})
        items = d.get("items") if isinstance(d, dict) else d
        return next((o for o in items or [] if o.get("name") == name), None)

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self._call("GET", f"/orders/{order_id}")

    def retry_failed(self, order_id: str) -> None:
        self._call("POST", f"/orders/{order_id}/items/retry-failed")

    def download(self, path: str) -> bytes:
        d = self._call("POST", "/storage/url", json={"path": path})
        url = d.get("url") if isinstance(d, dict) else None
        if not url:
            raise LumeanError("Lumean не дал ссылку на файл")
        try:
            r = httpx.get(url, timeout=120, follow_redirects=True)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LumeanError(f"Lumean: файл не скачался ({type(e).__name__})")
        return r.content

    # ---- шаблоны (голоса аккаунта)
    def templates(self) -> list[dict[str, Any]]:
        out, page = [], 1
        while page <= 30:
            d = self._call("GET", "/templates/browse", params={"service": SERVICE, "per_page": 100, "page": page})
            for it in d.get("items", []):
                tts = (it.get("config") or {}).get("tts_settings") or {}
                out.append({"id": it.get("id"), "name": it.get("name", ""), "voiceId": tts.get("voice_id", ""),
                            "language": tts.get("language_code", ""), "model": tts.get("model_id", ""), "config": it.get("config") or {}})
            if page >= int(d.get("last_page") or page):
                break
            page += 1
        return out

    def add_voice(self, voice_id: str, name: str, language: str = "ru") -> dict[str, Any]:
        """Новый шаблон из голоса каталога. Повторное добавление того же голоса возвращает уже созданный."""
        all_t = self.templates()
        title = f"{PREFIX}{' '.join(name.split())[:120]} · {language} · {voice_id[:6]}"
        same = next((t for t in all_t if t["name"] == title), None)
        if same:
            return same
        base = next((t for t in all_t if t["language"] == language and (t["config"].get("tts_settings") or {})), None) \
            or next((t for t in all_t if (t["config"].get("tts_settings") or {})), None)
        if not base:
            raise LumeanError("в аккаунте Lumean нет ни одного шаблона, с которого можно взять настройки озвучки")
        cfg = copy.deepcopy(base["config"])
        cfg["tts_settings"]["voice_id"] = voice_id
        cfg["tts_settings"]["language_code"] = language
        cfg["tts_settings"].pop("public_owner_id", None)
        d = self._call("POST", "/templates", json={"service_key": SERVICE, "name": title, "config": cfg})
        return {"id": d.get("id"), "name": title, "voiceId": voice_id, "language": language, "model": cfg["tts_settings"].get("model_id", "")}


def voice_label(t: dict[str, Any]) -> str:
    """Имя голоса для экрана: без служебной приставки и хвоста «· язык · id»."""
    n = t["name"]
    for p in (PREFIX, "ASTRA · "):
        if n.startswith(p):
            n = n[len(p):]
    return n.split(" · ")[0] if " · " in n else n
