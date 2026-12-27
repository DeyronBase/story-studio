"""Видео-петли фона: атмосферные кадры под сюжет БЕЗ героев (дом, улица, стол со свечой, огонь в камине, дождь за окном).

Решение пользователя 2026-12-11: на фон — место и настроение части истории, а не персонажи; петля крутится долго
под рассказом. Порядок: Claude продумывает кадры (вместе со сценами — plan["backgrounds"]; для старых планов —
отдельным запросом), Flow рисует картинку (бесплатно), Veo 3.1 Lite оживляет её — первый и последний кадр — эта
картинка (видео фона ВСЕГДА Veo 3.1 Lite, Omni — только ведущему). Стык дополнительно сглаживается растворением.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import script, worker
from .script_job import project_settings, set_project

log = logging.getLogger("storystudio.bgloop")

XF = 0.5
NO_WINDOW = 0x0800_0000 if os.name == "nt" else 0  # ffmpeg без окна консоли
PROMPT = ("Living background of exactly this picture: the same shot, static locked-off camera, no zoom, no pan, no cuts, no people. "
          "Only gentle ambient motion of what is in the frame: flickering fire or candle flame, falling rain, drifting steam or smoke, "
          "swaying leaves or curtains, slowly changing light. Calm and seamless — the video starts and ends on exactly this frame. No text.")
NO_PEOPLE = " No people, no faces, no hands, no silhouettes. Static wide establishing shot, no text."


def pick(items: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """n штук равномерно по всему ролику (разные части истории)."""
    if not items or n <= 0:
        return []
    n = min(n, len(items))
    return [items[min(len(items) - 1, int((k + 0.5) * len(items) / n))] for k in range(n)]


def bg_ideas(con, pid: str, plan: dict[str, Any], n: int = 5) -> list[dict[str, str]]:
    """Атмосферные кадры фона для плана без них — Claude по сценарию (лёгкий уровень)."""
    from . import prompts
    from .script_job import _ask
    got = script.load(con, pid)
    sections = [s["title"] for s in got[1]] if got else []
    text = script.render(got[1]) if got else ""
    style = prompts.all_styles().get(plan.get("style", "cine"), prompts.STYLES["cine"])
    ans = _ask("bg_ideas", "You design looping background shots for a narrated story video.",
               f"SCRIPT:\n{text[:12000]}\n\nSECTIONS (in order): {json.dumps(sections, ensure_ascii=False)}\n\nStyle: {style}\n\n"
               + prompts.BACKGROUNDS_RULE + f"Give {n} of them.\n"
               'Answer with JSON only: [{"section": "exact section title", "title": "название по-русски", "prompt": "English prompt"}]', con)
    m = re.search(r"\[.*\]", ans.text, re.S)
    try:
        out = json.loads(m.group(0)) if m else []
    except ValueError:
        out = []
    out = [x for x in out if isinstance(x, dict) and x.get("prompt")]
    if not out:
        raise worker.Transient("Claude не придумал фоны")
    return [{"section": str(x.get("section", "")), "title": str(x.get("title", "")), "prompt": str(x["prompt"])} for x in out]


def seamless(src: Path, dst: Path) -> None:
    """Бесшовная петля: конец (последние XF с) растворяется в начало — при повторе стыка не видно."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)],
                           capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
        dur = float(r.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        dur = 0.0
    if dur <= XF * 3:
        shutil.copyfile(src, dst)
        return
    flt = (f"[0:v]fps=30,split[a][b];[a]trim={XF}:{dur},setpts=PTS-STARTPTS,fps=30[main];[b]trim=0:{XF},setpts=PTS-STARTPTS,fps=30[head];"
           f"[main][head]xfade=transition=fade:duration={XF}:offset={dur - 2 * XF:.3f},format=yuv420p[v]")
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-filter_complex", flt, "-map", "[v]",
                            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", str(dst)],
                           capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise worker.Transient("FFmpeg (петля): не уложился в 10 минут")
    if r.returncode != 0:
        raise worker.Transient(f"FFmpeg (петля): {r.stderr.strip()[-300:]}")


class BgLoopJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("loops", "flow")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        from .draw_job import THROTTLED, _account, _draw
        from .flow import image_opts, note_download, video_opts
        con, pid = ctx.con, ctx.project_id
        assert pid
        base = script.project_dir(con, pid)
        pp = base / "plan.json"
        plan = json.loads(pp.read_text(encoding="utf-8"))
        ps = project_settings(con, pid)
        n = int(ctx.params.get("n") or ps.get("bgLoops") or 3)
        if not plan.get("backgrounds"):
            set_project(con, pid, "running", "Claude продумывает фоны под сюжет", step=2)
            plan["backgrounds"] = bg_ideas(con, pid, plan, max(5, n))
            script.write_json(pp, plan)
        out_dir = base / "bg"
        out_dir.mkdir(exist_ok=True)
        lf = out_dir / "loops.json"
        loops = [x for x in (json.loads(lf.read_text(encoding="utf-8")) if lf.exists() else []) if "bg" in x]
        for i, b in enumerate(plan["backgrounds"]):
            b.setdefault("id", i + 1)
        chosen = pick(plan["backgrounds"], n)
        have = {x["bg"] for x in loops if (out_dir / x["file"]).exists()}
        todo = [b for b in chosen if b["id"] not in have]
        if todo:
            f, s = _account(con)
            aspect = ps.get("aspect", "16:9")
            # 1. картинка фона — бесплатно
            need_img = [b for b in todo if not (b.get("image") and (base / b["image"]).exists())]
            if need_img:
                set_project(con, pid, "running", f"Flow рисует фоны: {len(need_img)}", step=2)
                files = _draw(f, f"{pid}-bgimg", [{"prompt": b["prompt"] + NO_PEOPLE, **image_opts({**s, "flow_aspect": aspect})} for b in need_img], ctx)
                for b, fp in zip(need_img, files):
                    if fp and Path(fp).exists():
                        name = f"bg-{b['id']:02d}{Path(fp).suffix}"
                        shutil.copyfile(fp, out_dir / name)
                        b["image"] = f"bg/{name}"
                script.write_json(pp, plan)
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
            ready = [b for b in todo if b.get("image") and (base / b["image"]).exists()]
            # 2. Veo 3.1 Lite оживляет (видео фона — всегда Veo 3.1 Lite)
            if ready:
                set_project(con, pid, "running", f"Flow оживляет фон: {len(have)} из {len(chosen)}", step=2)
                items = [{"prompt": PROMPT, **video_opts({**s, "flow_aspect": aspect}),
                          "first_frame": str(base / b["image"]), "last_frame": str(base / b["image"])} for b in ready]
                files = _draw(f, f"{pid}-bg", items, ctx)
                for b, fp in zip(ready, files):
                    if fp and Path(fp).exists():
                        note_download(f.n, fp, items[0].get("download_quality") == "upscaled")
                        name = f"loop-bg{b['id']:02d}.mp4"
                        try:
                            seamless(Path(fp), out_dir / name)
                        except worker.Transient as e:  # клип оплачен — берём как есть, чтобы повтор не заказал его снова
                            log.warning("петля фона %s без сглаживания стыка: %s", b["id"], e)
                            shutil.copyfile(fp, out_dir / name)
                        loops = [x for x in loops if x["bg"] != b["id"]] + [{"bg": b["id"], "section": b.get("section", ""), "file": name}]
                        script.write_json(lf, loops)  # после каждого клипа: сбой дальше не теряет уже оплаченные
                script.write_json(lf, loops)
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
            if len({x["bg"] for x in loops} & {b["id"] for b in chosen}) < len(chosen):
                raise worker.Transient("Flow сделал не все фоны — повтор (кредиты списываются только за готовое)")
        if ctx.aborted():  # задание отменили — цепочку не трогаем
            return str(lf)
        if ctx.params.get("chain"):  # всё ли готово (озвучка, обложки) — решает цепочка
            from . import chain
            if not chain.maybe_finish(con, pid, exclude=ctx.job_id):
                set_project(con, pid, "running", "Фон готов — ждём озвучку")
            return str(lf)
        set_project(con, pid, "review", "Видео-петли фона готовы", step=2)
        return str(lf)


worker.register("bgloops", BgLoopJob())
