"""Здоровье сервера, обычные настройки и секреты."""

from __future__ import annotations

import sqlite3
from pathlib import Path
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import connections, db, secrets
from ..api import DB, Auth

router = APIRouter(prefix="/api")

# Обычные (не секретные) настройки и их значения по умолчанию
DEFAULTS: dict[str, Any] = {
    "agent": "claude",
    "agent_model": "opus",
    "fast_engine": "agent",
    "api_reserve": True,
    "setup_dismissed": False,  # мастер первого запуска закрыт пользователем
    "channel_name": "",  # для приветствия в начале сценария
    "voice_defaults": {},  # основной голос для каждого языка роликов: {"ru": id шаблона Lumean, "es": …}
    "voice_favorites": [],  # избранные голоса (id шаблонов Lumean) — первыми в списках
    "voice_template": "",  # прежний голос по умолчанию языка канала; держится равным voice_defaults[язык канала]
    "channel_language": "ru",  # язык новых проектов по умолчанию (prompts.LANGS); у каждого проекта — свой
    "localize": True,  # сценарий переносит историю в Россию (имена, города, рубли), как на каналах-образцах
    "ai_score_top": 10,  # сколько лучших историй за поиск оценивает ИИ (остальные — только бесплатной формулой)
    "cheap_ai_base_url": "https://openrouter.ai/api/v1",
    "cheap_ai_model": "google/gemini-2.5-flash-lite",
    "flow_inflight": 2,  # больше — Google чаще отвечает «unusual activity»
    "flow_pause": "p3",
    # генерация во Flow — каждый вызов берёт модель и качество только отсюда, состояние окна Flow не используется
    "flow_image_model": "nano_banana_21",
    "export_dir": "",                  # папка готовых роликов; пусто — «Видео/Story Studio»
    "upscale_images": True,            # каждая картинка Flow — через Upscayl (выключить на слабом компьютере)
    "upscale_model": "realesrgan-x4plus",
    "flow_video_model": "veo_31_lite",
    "flow_video_res": "720p",
    "flow_video_seconds": 8,
    "flow_aspect": "16:9",
    "flow_clip_credits": 30,
    "video_length": "20",  # минуты по умолчанию для нового проекта: 12 | 20 | 40 | 60
    "review_script": False,   # остановиться и дать проверить сценарий
    "review_export": False,  # перед монтажом не останавливаться — по умолчанию до готового ролика (пользователь 2026-12-12)
    "render_device": "auto",   # рендер: auto — видеокарта, если есть (NVIDIA/Intel/AMD); gpu; cpu
    "render_threads": 0,       # сцен одновременно: 0 — программа подстраивается под компьютер (ядра, память)
    "keep_awake": True,
    "ui_language": "ru",  # язык интерфейса: ru | uk | en — на нём же Claude пишет служебное (названия сцен, описания)
    "ui_theme": "dark",   # тема: dark | light
}

# Настройки, которые больше ничего не делают: окно старой версии может их прислать — молча пропускаем
RETIRED = {"fallback_agent", "flow_url", "flow_home", "flow_mode", "flow_switch_empty", "flow_show_chrome", "flow_credit_limit",
           "video_format", "check_deleted", "require_rights", "reddit_username_hint", "vids_dir", "vids_port"}


def _same_kind(default: Any, value: Any) -> bool:
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    return type(default) is type(value)


@router.get("/health")
def get_health() -> dict[str, Any]:
    from ..config import VERSION, data_dir
    return {"ok": True, "version": VERSION, "data_dir": str(data_dir())}


@router.get("/render/profile", dependencies=[Auth])
def get_render_profile(con: sqlite3.Connection = DB) -> dict[str, Any]:
    """На чём рендерит этот компьютер: кодировщик, ядра, свободная память, сколько сцен одновременно."""
    from ..render_job import render_profile
    return render_profile(con)


@router.get("/languages", dependencies=[Auth])
def get_languages() -> list[dict[str, str]]:
    """Языки роликов: сценарий, озвучка, субтитры, названия, описание и обложки — на выбранном языке."""
    from ..prompts import languages
    return languages()


@router.get("/settings", dependencies=[Auth])
def get_settings(con: sqlite3.Connection = DB) -> dict[str, Any]:
    return {k: db.get_setting(con, k, v) for k, v in DEFAULTS.items()}


def migrate_voice_default(con: sqlite3.Connection) -> None:
    """Голос по умолчанию — один источник: voice_defaults[язык]. Прежний voice_template переносится туда один раз."""
    if db.get_setting(con, "voice_migrated", False):
        return
    s = get_settings(con)
    ch, vd = s.get("channel_language") or "ru", dict(s.get("voice_defaults") or {})
    with db.tx(con):
        if s.get("voice_template") and not vd.get(ch):
            vd[ch] = s["voice_template"]
            db.set_setting(con, "voice_defaults", vd)
        db.set_setting(con, "voice_migrated", True)


@router.put("/settings", dependencies=[Auth])
def put_settings(patch: dict[str, Any], con: sqlite3.Connection = DB) -> dict[str, Any]:
    patch = {k: v for k, v in patch.items() if k not in RETIRED}
    unknown = set(patch) - set(DEFAULTS)
    if unknown:
        raise HTTPException(400, f"неизвестные настройки: {', '.join(sorted(unknown))}")
    for k, v in patch.items():
        if not _same_kind(DEFAULTS[k], v):
            raise HTTPException(400, f"неверный тип для {k}")
    if {"voice_template", "voice_defaults", "channel_language"} & set(patch):
        # голос по умолчанию — voice_defaults[язык]; voice_template держится равным голосу языка канала
        cur = get_settings(con)
        ch = patch.get("channel_language") or cur.get("channel_language") or "ru"
        vd = dict((patch["voice_defaults"] if "voice_defaults" in patch else cur.get("voice_defaults")) or {})
        if "voice_template" in patch and not (patch.get("voice_defaults") or {}).get(ch):
            if patch["voice_template"]:  # выбран по-старому (мастер первого запуска)
                vd[ch] = patch["voice_template"]
            else:
                vd.pop(ch, None)
        elif not vd.get(ch) and cur.get("voice_template") and ch == cur.get("channel_language"):
            vd[ch] = cur["voice_template"]  # прислали голоса других языков — голос языка канала остаётся
        patch["voice_defaults"], patch["voice_template"] = vd, vd.get(ch, "")
    with db.tx(con):
        for k, v in patch.items():
            db.set_setting(con, k, v)
    return get_settings(con)


class SecretIn(BaseModel):
    value: str


@router.get("/secrets", dependencies=[Auth])
def list_secrets() -> dict[str, bool]:
    """Только признак «задан», без значений."""
    return secrets.status()


@router.put("/secrets/{name}", dependencies=[Auth])
def put_secret(name: str, body: SecretIn) -> dict[str, bool]:
    try:
        secrets.set_secret(name, body.value)
    except secrets.UnknownSecret:
        raise HTTPException(404, "неизвестный секрет")
    except ValueError:
        raise HTTPException(400, "пустое значение")
    return {"set": True}


@router.delete("/secrets/{name}", dependencies=[Auth])
def delete_secret(name: str) -> dict[str, bool]:
    try:
        secrets.delete_secret(name)
    except secrets.UnknownSecret:
        raise HTTPException(404, "неизвестный секрет")
    return {"set": False}


@router.get("/connections", dependencies=[Auth])
def get_connections(con: sqlite3.Connection = DB) -> list[dict[str, Any]]:
    return connections.check_all(get_settings(con))


@router.get("/storage", dependencies=[Auth])
def storage() -> dict[str, Any]:
    from ..config import data_dir

    root = data_dir()
    size = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
    return {"dir": str(root), "bytes": size}


@router.post("/storage/open", dependencies=[Auth])
def storage_open() -> dict[str, Any]:
    """Открыть папку данных в проводнике."""
    from ..config import data_dir
    if os.name == "nt":
        os.startfile(str(data_dir()))  # type: ignore[attr-defined]
    return {"ok": True}


@router.post("/storage/choose", dependencies=[Auth])
def storage_choose() -> dict[str, Any]:
    """Выбрать другую папку данных в окне проводника: данные копируются туда, старая папка остаётся как была."""
    import shutil as _sh

    from ..config import POINTER, data_dir, db_path, forget_data_dir
    from ._dialogs import ask
    if os.environ.get("STORYSTUDIO_HOME"):
        raise HTTPException(400, f"Папка данных задана переменной окружения STORYSTUDIO_HOME ({os.environ['STORYSTUDIO_HOME']}) — "
                                 "она главнее выбора в настройках. Уберите переменную и перезапустите программу.")
    picked = ask("Папка данных Story Studio", folder=True)
    if not picked:
        return {"changed": False}
    src, dst = data_dir().resolve(), Path(picked).resolve()
    if dst == src:
        return {"changed": False}
    if dst.exists() and any(dst.iterdir()) and not (dst / "database").exists():
        dst = dst / "StoryStudio"  # непустая чужая папка — кладём внутрь
    if dst == src:
        return {"changed": False}
    if src in dst.parents or dst in src.parents:
        raise HTTPException(400, "Новая папка не может быть внутри текущей папки данных, а текущая — внутри новой. Выберите отдельную папку.")
    db_file = db_path().resolve()
    skip = {db_file.name, db_file.name + "-wal", db_file.name + "-shm", db_file.name + "-journal"}
    _sh.copytree(src, dst, dirs_exist_ok=True,
                 ignore=lambda d, names: [n for n in names if n in skip] if Path(d).resolve() == db_file.parent else [])
    # база — целиком и согласованно, даже если сейчас в неё пишут (файл -wal простым копированием не переносится)
    (dst / "database").mkdir(parents=True, exist_ok=True)
    s_con, d_con = sqlite3.connect(db_file), sqlite3.connect(dst / "database" / db_file.name)
    try:
        s_con.backup(d_con)
    finally:
        s_con.close()
        d_con.close()
    POINTER.write_text(str(dst), encoding="utf-8")
    forget_data_dir()
    return {"changed": True, "dir": str(dst)}


@router.get("/limits", dependencies=[Auth])
def get_limits(con: sqlite3.Connection = DB) -> list[dict[str, Any]]:
    from .. import limits

    return limits.summary(get_settings(con))


@router.post("/limits/claude", dependencies=[Auth])
def refresh_claude_limits() -> dict[str, Any]:
    """Свежие лимиты Claude: крошечный вызов (≈0,001 $), лимиты приходят в его ответе (rate_limit_event)."""
    from .. import limits, llm
    try:
        llm.claude_cli("Reply with one word: OK", "OK", "haiku", timeout=90)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    return limits.claude_limit()


@router.get("/flow/accounts", dependencies=[Auth])
def get_flow_accounts(con: sqlite3.Connection = DB) -> dict[str, Any]:
    import threading

    from .. import flow

    threading.Thread(target=flow.refresh_stale, daemon=True).start()  # кредиты и тариф обновятся в фоне, экран перечитает
    return {"accounts": [flow.view(a) for a in flow.load_accounts()]}


@router.post("/flow/accounts", dependencies=[Auth])
def add_flow_account() -> dict[str, Any]:
    """Новый аккаунт Flow: свой профиль Chrome; открывается окно для входа в Google."""
    from .. import flow

    try:
        return flow.view(flow.add())
    except Exception as e:
        raise HTTPException(400, str(e))


class FlowProgramIn(BaseModel):
    text: str = ""


@router.get("/flow/program", dependencies=[Auth])
def get_flow_program(con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Версия программы Flow и что с ней сейчас происходит (обновление, починка)."""
    from .. import flow_program
    j = con.execute("SELECT id, status, error, params_json FROM jobs WHERE kind='flowfix' ORDER BY id DESC LIMIT 1").fetchone()
    return {**flow_program.view(), "job": {"id": j["id"], "status": j["status"], "error": j["error"]} if j else None}


@router.post("/flow/program/{action}", dependencies=[Auth])
def flow_program_action(action: str, request: Request, body: FlowProgramIn | None = None, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """check — есть ли новая версия; update — обновить; fix — починить с Claude; reset — вернуть версию из установщика."""
    from .. import flow_program, worker
    busy = con.execute("SELECT 1 FROM jobs WHERE kind='flowfix' AND status IN ('queued','running')").fetchone()
    try:
        if action == "check":
            flow_program.check_updates()
        elif action not in ("update", "fix", "reset"):
            raise HTTPException(404, "Нет такого действия")
        elif busy:
            raise HTTPException(409, "Flow уже обновляется")
        elif action == "reset":
            q = ",".join("?" * len(worker.LANES["flow"]))
            if con.execute(f"SELECT 1 FROM jobs WHERE status='running' AND kind IN ({q})", tuple(worker.LANES["flow"])).fetchone():
                raise HTTPException(409, "Flow сейчас работает — дождитесь конца задания")
            flow_program.reset()
        else:
            worker.enqueue(con, "flowfix", {"mode": action, "text": (body.text if body else "").strip()[:4000]},
                           title="Обновление Flow" if action == "update" else "Починка Flow")
            request.app.state.worker.wake()
    except worker.Permanent as e:
        raise HTTPException(502, str(e))
    return get_flow_program(con)


@router.post("/flow/accounts/{n}/{action}", dependencies=[Auth])
def flow_account_action(n: int, action: str) -> dict[str, Any]:
    """signin — показать окно Flow этого аккаунта; check — проверить вход и кредиты; on/off — включить/выключить."""
    from .. import flow

    if n not in {a["n"] for a in flow.load_accounts()}:
        raise HTTPException(404, "нет такого аккаунта")
    try:
        if action == "signin":
            flow.signin(n)
            return flow.view(flow.check(n))
        if action == "check":
            return flow.view(flow.check(n))
        if action in ("on", "off"):
            return flow.view(flow.set_on(n, action == "on"))
    except Exception as e:
        raise HTTPException(400, str(e))
    raise HTTPException(404, "неизвестное действие")


@router.get("/setup", dependencies=[Auth])
def setup_state(con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Мастер первого запуска: что уже готово. Обязательно: Claude Code, вход во Flow, ключ Lumean, голос диктора."""
    import shutil as _sh

    from .. import flow, host_job, secrets
    s = get_settings(con)
    hosts_dir = host_job.host_dir("x").parent
    steps = {
        "claude": bool(_sh.which("claude")),
        "flow": any(a.get("on", True) and a.get("check") == "ok" for a in flow.load_accounts()),
        "lumean": bool(secrets.status()["lumean_api_key"]),
        "voice": bool((s.get("voice_defaults") or {}).get(s.get("channel_language") or "ru")),
        "host": hosts_dir.exists() and any((d / "host.json").exists() for d in hosts_dir.iterdir()),
    }
    required = ("claude", "flow", "lumean", "voice")
    return {**steps, "ready": all(steps[k] for k in required), "dismissed": bool(s.get("setup_dismissed")),
            "language": s.get("channel_language", "ru"), "channel": s.get("channel_name", "")}
