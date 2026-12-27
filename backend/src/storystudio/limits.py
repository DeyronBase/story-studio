"""Лимиты для нижней панели. Только то, что реально известно; иначе честное «нет данных»."""

from __future__ import annotations

import json
import time
from typing import Any

from . import secrets


def summary(settings: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [claude_limit()]
    from . import flow

    acc = [{"on": bool(a.get("on", True)), "credits": a.get("credits")} for a in flow.load_accounts()]
    if not acc:
        items.append({"id": "flow", "name": "Кредиты Flow", "value": "—", "sub": "нет аккаунтов", "pct": None})
    else:
        on = [a for a in acc if a["on"] and isinstance(a["credits"], (int, float))]
        total = int(sum(a["credits"] for a in on))
        top = max([a["credits"] for a in on] or [0])
        n = len([a for a in acc if a["on"]])
        word = "аккаунте" if n % 10 == 1 and n % 100 != 11 else "аккаунтах"
        items.append({"id": "flow", "name": "Кредиты Flow", "value": f"{total:,}".replace(",", " ") if on else "—",
                      "sub": f"на {n} {word}", "pct": round(100 * total / (top * len(on))) if top else 0})
    items.append(lumean_balance())
    return items


def claude_limit() -> dict[str, Any]:
    """Лимиты подписки Claude из последнего ответа Claude Code (событие rate_limit_event)."""
    from datetime import datetime

    from .llm import limits_file
    try:
        d = json.loads(limits_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"id": "claude", "name": "Лимит Claude", "value": "—", "sub": "обновится после вызова Claude", "pct": None}
    w = d.get("windows") or {}
    five, week = w.get("five_hour") or {}, w.get("seven_day") or {}
    now = time.time()
    p5 = round(100 * float(five.get("utilization") or 0)) if five.get("resetsAt", 0) > now else 0  # окно сбросилось — 0
    pw = round(100 * float(week.get("utilization") or 0)) if week.get("resetsAt", 0) > now else 0
    reset = datetime.fromtimestamp(five["resetsAt"]).strftime("%H:%M") if five.get("resetsAt", 0) > now else None
    sub = " · ".join(x for x in ("5 ч", f"сброс в {reset}" if reset else "", f"неделя {pw}%") if x)  # части переводит окно
    return {"id": "claude", "name": "Лимит Claude", "value": f"{p5}%", "sub": sub, "pct": p5, "week": pw}


_lumean_cache: dict[str, Any] = {}


def lumean_balance() -> dict[str, Any]:
    """Баланс основного кошелька Lumean (GET /wallets). Кэш 5 минут — боковая панель обновляется каждую минуту."""
    if not secrets.status()["lumean_api_key"]:
        return {"id": "lumean", "name": "Lumean", "value": "—", "sub": "нет ключа", "pct": None}
    if _lumean_cache.get("at", 0) > time.time() - 300:
        return _lumean_cache["item"]
    from . import lumean
    try:
        lu = lumean.Lumean()
        try:
            data = lu._data(lu.http.get("/wallets", timeout=8))
        finally:
            lu.close()
        items = data.get("items", []) if isinstance(data, dict) else []
        main = next((w for w in items if w.get("purpose") == "main"), items[0] if items else None)
        if not main:
            raise lumean.LumeanError("нет кошелька")
        amount = float(main.get("balance_formatted") or 0)
        conv = main.get("balance_converted") or {}
        money = f"≈ {conv['amount'] / 10 ** conv.get('precision', 2):,.2f} {conv.get('symbol', '')}".replace(",", " ") if conv.get("amount") is not None else ""
        item = {"id": "lumean", "name": "Баланс Lumean", "value": f"{amount:,.2f}".replace(",", " ").replace(".", ","),
                "sub": f"LUMC {money}".strip(), "pct": None}
    except Exception as e:  # сеть, ключ — показываем честно, не роняем панель
        item = {"id": "lumean", "name": "Баланс Lumean", "value": "—", "sub": str(e)[:60], "pct": None}
    _lumean_cache.update(at=time.time(), item=item)
    return item
