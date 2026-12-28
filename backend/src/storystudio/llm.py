"""Кто какую работу делает.

  Все задачи делает одна модель главного агента (по умолчанию Opus): так решил пользователь —
  Sonnet и Haiku ошибаются на проверках. Разница между уровнями только в таймауте:
  main  — сценарий и правки (долго), fast — оценка историй, проверки (коротко);
          быстрые задачи можно отдать «дополнительному ИИ» по API, если так выбрано.
  Дополнительный ИИ (любой OpenAI-совместимый API: OpenRouter, Gemini, Groq, Ollama, свой адрес)
  подменяет Claude, когда тот недоступен (не установлен, лимит, ошибка), если включено.
"""

from __future__ import annotations

import json
import time
import logging
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Literal

from . import ai, secrets

log = logging.getLogger("storystudio.llm")
NO_WINDOW = 0x0800_0000 if os.name == "nt" else 0

Tier = Literal["main", "fast", "light"]  # light — массовая простая работа на Haiku (разметка историй, правка текста сцены)

# Какая задача на каком уровне
TASKS: dict[str, Tier] = {
    "score_story": "fast",
    "check_script": "fast",
    "write_script": "main",
    "edit_script": "main",
    "plan_scenes": "main",
    "rewrite_prompt": "light",
    "triage": "light",
    "bg_ideas": "light",
    "tags": "light",
}


class LLMError(Exception):
    pass


@dataclass
class Answer:
    text: str
    engine: str  # "claude:sonnet", "api:google/gemini-2.5-flash-lite" …
    cost_usd: float | None = None


LOGIN = "Нужен вход в Claude Code: откройте терминал, выполните claude auth login и повторите"


def claude_error(text: str) -> str:
    """Ошибка Claude Code понятными словами: истёкший вход — самая частая причина."""
    if re.search(r"authenticat|OAuth|not logged in|/login|Invalid API key", text, re.I):
        return LOGIN
    return f"Claude Code: {text[:200]}"


def limits_file():
    from .config import data_dir
    return data_dir() / "claude_limits.json"


def _parse_output(stdout: str) -> dict[str, Any]:
    """Ответ claude -p: один JSON (--output-format json) или поток строк (stream-json). Из потока сохраняем
    событие rate_limit_event — в нём 5-часовой и недельный лимит подписки (использование и время сброса)."""
    try:
        return json.loads(stdout)
    except ValueError:
        pass
    result: dict[str, Any] | None = None
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "rate_limit_event":
            info = ev.get("rate_limit_info") or {}
            win = info.get("unifiedWindows") or {}
            if win:
                try:
                    limits_file().write_text(json.dumps({"windows": win, "status": info.get("status"), "at": int(time.time())}),
                                             encoding="utf-8")
                except OSError:
                    pass
        elif ev.get("type") == "result":
            result = ev
    if result is None:
        raise ValueError("нет результата")
    return result


@contextmanager
def system_file(text: str) -> Iterator[str]:
    """Правила для Claude — файлом: claude.cmd (установка через npm) обрезает аргумент на первом переводе строки,
    и от многострочных правил до Claude доходила только первая строка (найдено 2026-12-28)."""
    fd, path = tempfile.mkstemp(prefix="storystudio-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        yield path
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def claude_cli(system: str, user: str, model: str, timeout: float = 300,
               runner: Callable[..., subprocess.CompletedProcess] = subprocess.run, schema: dict[str, Any] | None = None) -> Answer:
    with system_file(system) as rules:
        return _claude_cli(rules, user, model, timeout, runner, schema)


def _claude_cli(system: str, user: str, model: str, timeout: float = 300,
               runner: Callable[..., subprocess.CompletedProcess] = subprocess.run, schema: dict[str, Any] | None = None) -> Answer:
    """Один ответ Claude Code без инструментов и без сохранения сессии. Текст идёт через stdin."""
    exe = shutil.which("claude")
    if not exe:
        raise LLMError("Claude Code не установлен")
    # Без инструментов, без MCP-серверов и пользовательских хуков: иначе каждый вызов тащит ~125 тыс. токенов контекста
    cmd = [exe, "-p", "--model", model, "--output-format", "stream-json", "--verbose", "--tools", "", "--no-session-persistence",
           "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands", "--system-prompt-file", system]
    if schema:  # Claude Code сам проверяет ответ по схеме — модель не может придумать свои поля
        cmd += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
    cost = 0.0
    for _attempt in range(2 if schema else 1):
        try:
            out = runner(cmd, input=user, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                         cwd=tempfile.gettempdir(), creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise LLMError("Claude Code не ответил вовремя")
        try:
            j = _parse_output(out.stdout)
        except ValueError:
            raise LLMError(claude_error((out.stderr or out.stdout).strip() or "пустой ответ"))
        if j.get("is_error") or j.get("subtype", "success") != "success":
            raise LLMError(claude_error(str(j.get("result") or j.get("subtype"))))
        cost += j.get("total_cost_usd") or 0
        if schema and j.get("structured_output") is not None:
            return Answer(json.dumps(j["structured_output"], ensure_ascii=False), f"claude:{model}", cost)
        # модель иногда отвечает текстом мимо схемы — один раз переспрашиваем
    return Answer(str(j.get("result", "")), f"claude:{model}", cost or None)


def api_ready(settings: dict[str, Any]) -> bool:
    url = settings.get("cheap_ai_base_url", "")
    return bool(secrets.get_secret("cheap_ai_key")) or "127.0.0.1" in url or "localhost" in url


def api_call(system: str, user: str, settings: dict[str, Any]) -> Answer:
    try:
        text = ai.chat(settings["cheap_ai_base_url"], settings["cheap_ai_model"],
                       [{"role": "system", "content": system}, {"role": "user", "content": user}])
    except ai.AIError as e:
        raise LLMError(str(e))
    return Answer(text, f"api:{settings['cheap_ai_model']}")


def ask(task: str, system: str, user: str, settings: dict[str, Any],
        cli: Callable[[str, str, str], Answer] | None = None, schema: dict[str, Any] | None = None) -> Answer:
    if cli is None:  # сценарий целиком пишется несколько минут — главному даём до 25 минут
        timeout = 1500 if TASKS.get(task, "fast") == "main" else 300
        cli = lambda s_, u_, m_: claude_cli(s_, u_, m_, timeout=timeout, schema=schema)  # noqa: E731
    tier = TASKS.get(task, "fast")
    use_api_first = tier == "fast" and settings.get("fast_engine") == "api"
    model = settings.get("light_model", "haiku") if tier == "light" else settings.get("agent_model", "opus")

    def agent() -> Answer:
        if settings.get("agent", "claude") != "claude":
            raise LLMError("Codex пока не подключён")
        return cli(system, user, model)

    first, second = (lambda: api_call(system, user, settings)), agent
    if not use_api_first:
        first, second = agent, (lambda: api_call(system, user, settings))
        if not (settings.get("api_reserve", True) and api_ready(settings)):
            second = None  # type: ignore[assignment]
    try:
        return first()
    except LLMError as e:
        if second is None:
            raise
        log.info("%s: %s — пробую запасной вариант", task, e)
        return second()
