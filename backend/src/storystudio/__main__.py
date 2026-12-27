"""Запуск сервера: python -m storystudio --port N --parent-pid P.

Токен доступа берётся из переменной STORYSTUDIO_TOKEN (её задаёт окно программы).
Если окно закрылось или упало, сервер завершается сам — висящих процессов не остаётся.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time

import uvicorn

from . import logs
from .api import create_app


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _watch_parent(pid: int, log) -> None:
    while True:
        time.sleep(2)
        if not _alive(pid):
            log.info("окно программы закрыто — сервер завершается")
            try:
                from . import flow
                flow.stop_idle()
            except Exception:  # noqa: BLE001
                log.exception("Flow не закрылся")
            os._exit(0)


def _frozen_setup() -> None:
    """Установленная программа (exe из PyInstaller): ffmpeg лежит рядом, а «python -c код» (окно выбора файла,
    запуск flow-mcp отдельно от сервера) выполняет сам exe — отдельного Python у пользователя нет."""
    if not getattr(sys, "frozen", False):
        return
    here = os.path.dirname(os.path.abspath(sys.executable))
    os.environ["PATH"] = os.path.join(here, "ffmpeg") + os.pathsep + os.environ.get("PATH", "")
    if len(sys.argv) > 2 and sys.argv[1] == "-c":
        code = sys.argv[2]
        sys.argv = ["-c", *sys.argv[3:]]
        try:
            sys.stdout.reconfigure(encoding=os.environ.get("PYTHONIOENCODING") or "utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
        exec(compile(code, "<string>", "exec"), {"__name__": "__main__"})  # noqa: S102 — только свой код из flow.py и _dialogs.py
        sys.exit(0)


def main() -> None:
    _frozen_setup()
    ap = argparse.ArgumentParser(prog="storystudio")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--parent-pid", type=int, default=0)
    args = ap.parse_args()

    token = os.environ.pop("STORYSTUDIO_TOKEN", "")  # убираем из окружения: дочерние процессы (Claude, ffmpeg, Flow) его не получат
    if len(token) < 16:
        sys.exit("STORYSTUDIO_TOKEN не задан или слишком короткий")

    log = logs.setup()
    if args.parent_pid:
        threading.Thread(target=_watch_parent, args=(args.parent_pid, log), daemon=True).start()

    app = create_app(token)
    from . import models
    models.ensure()  # модели параллакса скачиваются в фоне при первом запуске
    log.info("сервер запущен на 127.0.0.1:%s", args.port)
    print(f"STORYSTUDIO_READY {args.port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
