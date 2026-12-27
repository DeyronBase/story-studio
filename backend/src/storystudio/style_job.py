"""Задание «Образцы стилей»: Flow рисует одну и ту же сцену в каждом стиле — чтобы стиль было видно, а не угадывать по названию."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import worker
from .config import data_dir
from .prompts import all_styles

SCENE = ("A young woman sits by a rainy window in a cozy old Russian apartment in the evening, holding a letter, "
         "a cup of tea on the windowsill, a lamp glowing warmly behind her, thoughtful expression. No text.")


def folder() -> Path:
    return data_dir() / "styles" / "samples"


def sample_file(sid: str) -> Path | None:
    for f in folder().glob(f"{sid}.*") if folder().exists() else []:
        return f
    return None


class StyleJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("styles", "flow")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        from .draw_job import _account, _draw
        styles = all_styles()
        todo = [sid for sid in styles if not sample_file(sid)]
        folder().mkdir(parents=True, exist_ok=True)
        done = folder() / "done.txt"  # шаг возвращает файл (готовность проверяется по файлу), не папку
        if not todo:
            done.write_text(" ".join(sorted(styles)), encoding="utf-8")
            return str(done)
        f, s = _account(ctx.con)
        from .flow import image_opts
        files = _draw(f, "storystudio-styles", [{"prompt": f"{SCENE} Style: {styles[sid]}.", **image_opts(s)} for sid in todo], ctx)
        missing = []
        for sid, fp in zip(todo, files):
            if fp and Path(fp).exists():
                shutil.copyfile(fp, folder() / f"{sid}{Path(fp).suffix}")
            else:
                missing.append(sid)
        if files.throttled:
            from .draw_job import THROTTLED
            raise worker.Transient(THROTTLED, delay=300)
        if missing:
            raise worker.Transient(f"не нарисованы стили: {', '.join(missing)}")
        done.write_text(" ".join(sorted(styles)), encoding="utf-8")
        return str(done)


worker.register("styles", StyleJob())
