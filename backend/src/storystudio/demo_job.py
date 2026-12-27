"""Проверочное задание: N шагов, каждый пишет файл. Используется в тестах восстановления."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from . import worker
from .config import data_dir


class Demo:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [(f"step_{i:02d}", "native") for i in range(int(params.get("n", 5)))]

    def run(self, ctx: worker.StepCtx) -> str | None:
        out_dir = data_dir() / "demo" / str(ctx.job_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        time.sleep(float(ctx.params.get("delay", 0)))
        with open(out_dir / "runs.log", "a", encoding="utf-8") as f:  # сколько раз шаг реально выполнялся
            f.write(ctx.step_key + "\n")
        fail = ctx.params.get("fail_once")
        if fail == ctx.step_key and not (out_dir / "failed_once").exists():
            (out_dir / "failed_once").touch()
            raise worker.Transient("временная ошибка для проверки")
        p: Path = out_dir / f"{ctx.step_key}.txt"
        p.write_text(f"готово {ctx.step_key}", encoding="utf-8")
        return str(p)


worker.register("demo", Demo())
