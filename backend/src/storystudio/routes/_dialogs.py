"""Окно выбора файла или папки Windows (tkinter в отдельном процессе — сервер не держит своё окно)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from fastapi import HTTPException

NO_WINDOW = 0x0800_0000 if os.name == "nt" else 0

_CODE = (
    "import json, sys, tkinter as t, tkinter.filedialog as f\n"
    "a = json.loads(sys.argv[1]); r = t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
    "p = f.askdirectory(title=a['title']) if a['dir'] else "
    "f.askopenfilename(title=a['title'], filetypes=[tuple(x) for x in a['types']])\n"
    "sys.stdout.write(p or '')\n"
)


def ask(title: str, types: list[tuple[str, str]] | None = None, folder: bool = False, timeout: int = 600) -> str:
    """Путь, выбранный пользователем; пусто — окно закрыли без выбора."""
    arg = json.dumps({"title": title, "dir": folder, "types": types or []}, ensure_ascii=False)
    try:
        out = subprocess.run([sys.executable, "-c", _CODE, arg], capture_output=True, text=True, encoding="utf-8",
                             timeout=timeout, creationflags=NO_WINDOW, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        raise HTTPException(400, "окно выбора не ответило")
    except OSError as e:
        raise HTTPException(400, f"окно выбора не открылось: {e}")
    return (out.stdout or "").strip()
