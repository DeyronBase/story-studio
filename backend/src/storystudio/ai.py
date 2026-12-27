"""Быстрый ИИ: любой OpenAI-совместимый сервис (OpenRouter, Gemini, Groq, Ollama)."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from . import secrets
from .logs import remember_secret

AXES = ["conflict", "emotion", "intrigue", "twists", "resolution", "length", "visual"]
RUBRIC_VERSION = 1

SYSTEM = (
    "You rate Reddit stories for a Russian-language YouTube channel of narrated life stories (~20 minute videos), "
    "in the style of popular 'душевные истории' channels. On those channels the most-viewed topics are, in this order: "
    "1) a husband's betrayal or affair, the wife who finds out, and the cheater who later regrets or is punished; "
    "2) a humiliated, poor or looked-down-on person whom arrogant relatives or rich people mock, until the truth or karma "
    "turns everything around ('everyone froze when they found out'); "
    "3) a cruel mother-in-law or in-laws against the daughter-in-law; "
    "4) family secrets: a hidden child, paternity, adoption, lost siblings found, inheritance; "
    "5) a tyrant husband and the woman who frees herself; loyalty, waiting for love, a groom's betrayal; "
    "6) old parents abandoned or saved by their children; "
    "7) eerie true encounters in the woods or remote places. "
    "Low value: work/tech stories, petty everyday complaints, advice requests without events, stories without an ending. "
    "Return ONLY JSON: {\"conflict\":0-100,\"emotion\":0-100,\"intrigue\":0-100,\"twists\":0-100,"
    "\"resolution\":0-100,\"length\":0-100,\"visual\":0-100,\"has_resolution\":true|false,"
    "\"main_characters\":integer,\"minors_central\":true|false,"
    "\"summary_ru\":\"2 sentences in Russian, no spoilers of the ending\"}. "
    "emotion = how strongly a Russian-speaking viewer would feel for the hero (pity, anger, relief). "
    "resolution = how satisfying the ending is (justice, karma, clear outcome). "
    "length = how well the material fills 18-22 minutes of narration (about 1500-4000 source words is ideal). "
    "visual = how easy it is to illustrate with scenes. Be strict: average stories get 50-65."
)


class AIError(Exception):
    pass


def _json(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise AIError("ответ без JSON")
    return json.loads(m.group(0))


def chat(base_url: str, model: str, messages: list[dict[str, str]], key: str | None = None,
         transport: httpx.BaseTransport | None = None, timeout: float = 90) -> str:
    key = key if key is not None else secrets.get_secret("cheap_ai_key")
    if not key and "127.0.0.1" not in base_url and "localhost" not in base_url:
        raise AIError("нет ключа быстрого ИИ")
    remember_secret(key)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        with httpx.Client(transport=transport, timeout=timeout) as c:
            r = c.post(base_url.rstrip("/") + "/chat/completions", headers=headers,
                       json={"model": model, "messages": messages, "temperature": 0.2})
    except httpx.HTTPError as e:  # сеть, таймаут — повторим позже
        raise AIError(f"быстрый ИИ не ответил ({type(e).__name__})")
    if r.status_code in (401, 403):
        raise AIError("ключ быстрого ИИ не подошёл")
    if r.status_code == 429:
        raise AIError("лимит быстрого ИИ")
    if r.status_code >= 400:
        raise AIError(f"быстрый ИИ: ошибка {r.status_code}")
    try:
        return str(r.json()["choices"][0]["message"]["content"])
    except (ValueError, KeyError, IndexError, TypeError):
        raise AIError("быстрый ИИ ответил не в том виде")


def parse_score(content: str) -> dict[str, Any]:
    d = _json(content)
    axes = {a: max(0, min(100, int(round(float(d.get(a, 0)))))) for a in AXES}
    weights = {"conflict": 1.2, "emotion": 1.1, "intrigue": 1.2, "twists": 1.0, "resolution": 1.0, "length": 0.8, "visual": 0.7}
    overall = round(sum(axes[a] * w for a, w in weights.items()) / sum(weights.values()))
    return {"axes": axes, "overall": overall, "has_resolution": bool(d.get("has_resolution")),
            "summary": str(d.get("summary_ru") or "")[:600],
            "main_characters": int(d.get("main_characters") or 0), "minors_central": bool(d.get("minors_central"))}


def score_prompt(text: str, words: int) -> str:
    return f"Word count: {words}\n\n{text[:24000]}"  # ~6k слов достаточно для оценки

