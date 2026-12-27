"""HTTP API для окна программы. Слушает только 127.0.0.1 и требует токен, который знает лишь окно."""

from __future__ import annotations

import hmac
import json
import sqlite3
from pathlib import Path
from typing import Iterator

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .config import VERSION

ALLOWED_ORIGINS = ["http://tauri.localhost", "https://tauri.localhost", "tauri://localhost", "http://localhost:1420"]


def create_app(token: str, db_file: Path | None = None, start_worker: bool = True) -> FastAPI:
    from contextlib import asynccontextmanager

    from . import jobs_registry  # noqa: F401  (регистрирует виды заданий)
    from .worker import Worker

    def _warm_voice_catalog() -> None:
        """Каталог голосов языка канала — заранее, в фоне: окно «Добавить голос» открывается без ожидания."""
        import threading

        def run() -> None:
            try:
                from . import db as dbm, lumean, secrets as sec
                if not sec.status().get("lumean"):
                    return
                con = dbm.connect()
                code = dbm.get_setting(con, "channel_language", "ru")
                con.close()
                lu = lumean.Lumean()
                try:
                    lu.full_catalog(code)
                finally:
                    lu.close()
            except Exception:  # noqa: BLE001 — не вышло — каталог скачается при открытии окна
                pass
        threading.Thread(target=run, daemon=True).start()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_worker:
            app.state.worker.start()
            _warm_voice_catalog()
        yield
        app.state.worker.stop()
        from . import flow

        flow.stop_idle()  # Flow с незаконченной работой остаётся — следующий запуск подхватит её

    app = FastAPI(title="Story Studio", version=VERSION, docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.worker = Worker(db_file)
    app.state.token = token
    app.state.db_file = db_file
    app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"])

    con = db.connect(db_file)
    db.migrate(con)
    _repair(con)
    con.close()

    from .routes import register

    register(app)
    return app


def _repair(con: sqlite3.Connection) -> None:
    """Поправки данных при запуске; каждая повторяется безвредно."""
    from .routes.system import migrate_voice_default

    with db.tx(con):  # история готового ролика — «использована», а не «в работе»
        con.execute("UPDATE stories SET status='produced' WHERE status='in_production' AND id IN "
                    "(SELECT story_id FROM projects WHERE status='done' AND story_id IS NOT NULL)")
        for (sj,) in con.execute("SELECT settings_json FROM projects WHERE status='done'").fetchall():  # сборники
            try:
                ids = json.loads(sj or "{}").get("stories") or []
            except ValueError:
                continue
            for sid in ids:
                con.execute("UPDATE stories SET status='produced' WHERE status='in_production' AND id=?", (sid,))
    migrate_voice_default(con)


def require_token(request: Request, x_studio_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_studio_token, request.app.state.token):
        raise HTTPException(status_code=401, detail="нет доступа")


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    con = db.connect(request.app.state.db_file)
    try:
        yield con
    finally:
        con.close()


Auth = Depends(require_token)
DB = Depends(get_db)

