"""Проверка подключений. Только реальные данные: версия программы, наличие ключа, ответ сервиса."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass

from . import secrets

NO_WINDOW = 0x0800_0000 if os.name == "nt" else 0


@dataclass
class Conn:
    id: str
    name: str
    status: str  # ok | warn | off
    detail: str
    action: str  # check | install | keys | accounts


def _version(cmd: list[str], pattern: str = r"(\d+\.\d+(?:\.\d+)?)") -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(pattern, (out.stdout or "") + (out.stderr or ""))
    return m.group(1) if m else "?"


def claude_logged_in() -> bool:
    """Выполнен ли вход в Claude Code. Старая версия без этой команды — считаем, что да: ошибку покажет сама работа."""
    try:
        out = subprocess.run([shutil.which("claude") or "claude", "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=20, creationflags=NO_WINDOW)
        return json.loads(out.stdout).get("loggedIn") is not False
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return True


def check_all(settings: dict) -> list[dict]:
    s = secrets.status()
    out: list[Conn] = []

    reddit_keys = s["reddit_client_id"] and s["reddit_client_secret"]
    out.append(Conn("reddit", "Reddit", "ok",
                    "Официальный API — свои ключи" if reddit_keys else "Поиск через архив Arctic Shift — ключи не нужны · новые посты через ~2 дня", "keys"))

    v = _version(["claude", "--version"])
    login = bool(v) and not claude_logged_in()
    out.append(Conn("claude", "Claude Code", "ok" if v and not login else "warn", "Нужен вход — в терминале: claude auth login" if login else f"Версия {v}" if v else "Не найден — нужен: пишет сценарии, планы сцен и упаковку", "check" if v else "install"))

    v = _version(["codex", "--version"])
    out.append(Conn("codex", "Codex", "ok" if v else "off", f"Версия {v}" if v else "Необязательно — запасной агент", "check" if v else "install"))

    from . import flow

    acc = [a for a in flow.load_accounts() if a.get("on", True)]
    ready = [a for a in acc if a.get("check") == "ok"]
    if not flow.get().installed():
        out.append(Conn("flow", "Google Flow", "off", "flow-mcp не установлен", "accounts"))
    elif not acc:
        out.append(Conn("flow", "Google Flow", "warn", "Нет аккаунтов — добавьте", "accounts"))
    else:
        out.append(Conn("flow", "Google Flow", "ok" if ready else "warn",
                        f"Аккаунтов с входом: {len(ready)} из {len(acc)}" if ready else "Нужен вход в аккаунт", "accounts"))

    # Google Vids больше не используется: ведущий делается во Flow (решение пользователя 2026-12-10)
    out.append(Conn("lumean", "Lumean", "ok" if s["lumean_api_key"] else "warn", "Ключ сохранён" if s["lumean_api_key"] else "Нужен ключ", "keys"))

    v = _version(["ffmpeg", "-version"], r"ffmpeg version (\S+?)(?:-|\s)")
    out.append(Conn("ffmpeg", "FFmpeg", "ok" if v else "warn", f"Версия {v}" if v else "Не найден — нужен для монтажа и проверки видео", "check" if v else "install"))

    from . import models
    m = models.status()
    if m["missing"] and not m["running"]:  # проверка подключений заодно повторяет скачивание, если оно оборвалось
        models.ensure()
        m = models.status()
    out.append(Conn("models", "Модели параллакса", "ok" if not m["missing"] else "warn",
                    "Глубина, вырезка, дорисовка фона" if not m["missing"]
                    else f"Скачиваются: {m['done_mb']:.0f} из {m['total_mb']} МБ" if m["running"]
                    else f"Не скачались ({m['error'] or 'нет связи'}) — повторится при проверке", "check"))

    model = settings.get("cheap_ai_model", "")
    out.append(Conn("cheap_ai", "Дополнительный ИИ", "ok" if s["cheap_ai_key"] else "off",
                    model if s["cheap_ai_key"] else "Необязательно — запасной ИИ по API", "keys"))
    return [asdict(c) for c in out]
