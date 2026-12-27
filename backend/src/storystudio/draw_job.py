"""Задание «Картинки» через свой flow-mcp: портреты героев, затем фоны сцен (портреты — образцы, чтобы лица не менялись).
Картинки Flow — 0 кредитов; у каждой сцены max_credits=0, поэтому платная генерация не начнётся никогда."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from . import script, upscale, worker
from .flow import Flow, image_opts, pick
from .routes.system import get_settings
from .plan_job import plan_path
from .script_job import project_settings, set_project


def _account(con) -> tuple[Flow, dict[str, Any]]:
    """Аккаунт Flow для работы (первый включённый с выполненным входом) и настройки программы."""
    s = get_settings(con)
    try:
        return pick(s), s
    except RuntimeError as e:
        msg = str(e)
        raise (worker.Permanent if "Настройки" in msg else worker.Transient)(f"Flow: {msg}")


THROTTLED = "Google попросил притормозить («unusual activity») — повтор через 5 минут, кредиты не списаны"


class Batch(list):
    """Пути готовых картинок (None — не получилась), ошибки Flow по каждой и признак: Google притормозил аккаунт."""
    throttled = False
    errors: list[str] = []


TRIES = 3  # попыток на сцену: заказ, повтор того же текста, повтор с переписанным текстом


def rewrite_prompt(con, prompt: str, error: str) -> str:
    """Flow отказал или не нарисовал — Claude переписывает текст сцены: смысл, герои и стиль те же,
    без того, что могло вызвать отказ."""
    from .script_job import _ask
    ans = _ask("rewrite_prompt",
               "You rewrite image prompts for Google Flow (Nano Banana) that the service refused or did not draw. Keep the scene's "
               "meaning, the characters' looks, the framing and the visual style. Remove or soften whatever may trigger a refusal: "
               "photographs or screens showing real-looking people inside the image, minors, violence, blood, nudity, weapons, "
               "drugs, brand names, readable text. Answer with the new English prompt only, no comments.",
               f"Refused prompt:\n{prompt}\n\nFlow said: {error or 'no picture'}\n\nNew prompt:", con)
    new = ans.text.strip().strip('"').strip()
    return new if len(new) > 40 else prompt


def _draw(f: Flow, folder: str, items: list[dict[str, Any]], ctx: worker.StepCtx, on_done=None) -> Batch:
    """Очередь картинок во Flow и ожидание. Возвращает путь к файлу для каждой (None — не получилась).
    on_done(i, path) — вызывается сразу, как только готова i-я: готовое сохраняется, не дожидаясь остальных."""
    from .flow import ledger_get, ledger_put
    keys = [hashlib.sha1(f"{folder}\n{json.dumps(it, sort_keys=True, ensure_ascii=False)}".encode()).hexdigest()[:20] for it in items]
    led = ledger_get()
    try:  # что из этого уже заказано раньше (до перезапуска программы) и flow-mcp ещё помнит — не заказываем повторно
        known = {j["id"]: j.get("status") for j in (f.call("status", {"detailed": True}, timeout=60).get("jobs") or [])}
    except RuntimeError:
        known = {}
    ids: list[str | None] = []
    for k in keys:
        e = led.get(k)
        ok = e and int(e.get("n", 0)) == f.n and known.get(e["id"]) not in (None, "cancelled", "failed")
        ids.append(e["id"] if ok else None)
    new = [i for i, x in enumerate(ids) if x is None]
    if new:
        try:
            q = f.call("generate", {"project": folder, "scenes": [items[i] for i in new]}, timeout=120)
        except RuntimeError as e:
            raise worker.Transient(f"Flow: {e}")
        for i, j in zip(new, q["jobs"]):
            ids[i] = j["id"]
        ledger_put({keys[i]: {"n": f.n, "id": ids[i], "folder": folder, "t": int(time.time())} for i in new})
    done_keys = {k: None for k in keys}
    deadline = time.time() + max(30 * 60, len(items) * 3 * 60)
    seen: set[int] = set()
    while time.time() < deadline:
        if ctx.cancelled():
            if ctx.paused():  # пауза: заказы во Flow доделываются, журнал остаётся — после паузы ждём их же, не заказываем снова
                raise worker.Paused()
            for i in ids:
                try:
                    f.call("cancel", {"job_id": i}, timeout=30)
                except RuntimeError:
                    pass
            ledger_put(done_keys)
            raise worker.Transient("остановлено")
        try:
            w = f.call("wait", {"job_ids": ids, "timeout_seconds": 60}, timeout=180)
        except RuntimeError as e:  # заказы в журнале — повтор ждёт их же
            raise worker.Transient(f"Flow: {e}")
        if on_done:
            by_id = {j["id"]: j for j in w.get("jobs") or []}
            for i, jid in enumerate(ids):
                fp = ((by_id.get(jid) or {}).get("files") or [None])[0]
                if i not in seen and (by_id.get(jid) or {}).get("status") == "done" and fp:
                    seen.add(i)
                    on_done(i, fp)
        if w.get("finished"):
            ledger_put(done_keys)  # заказы завершены — запись больше не нужна
            by_id = {j["id"]: j for j in w["jobs"]}
            out = Batch(((by_id.get(i) or {}).get("files") or [None])[0] for i in ids)
            # как в ASTRA: на «unusual activity» аккаунт отдыхает 5 минут; готовое из пачки вызывающий код сохраняет
            out.throttled = any("unusual activity" in str((by_id.get(i) or {}).get("error") or "") for i in ids)
            out.errors = [str((by_id.get(i) or {}).get("error") or "") for i in ids]
            try:  # кредиты и тариф после работы — чтобы на экране было честное число
                from .flow import check as _check
                _check(f.n)
            except Exception:  # noqa: BLE001
                pass
            return out
    raise worker.Transient("Flow не успел за 30 минут")


def cover_idea(con, pid: str, plan: dict[str, Any]) -> dict[str, str]:
    from . import prompts
    from .script_job import _ask
    got = script.load(con, pid)
    text = script.render(got[1]) if got else ""
    cast = "\n".join(f"- {c['name']}: {c.get('look','')}; {c.get('hair','')}; {c.get('outfit','')}" for c in plan.get("characters", []))
    style = prompts.all_styles().get(plan.get("style", "cine"), prompts.STYLES["cine"])
    ans = _ask("plan_scenes", "You design YouTube thumbnails for story videos.",
               f"STORY SCRIPT:\n{text[:12000]}\n\nCHARACTERS:\n{cast}\n\nStyle: {style}\n\n"
               "Design the thumbnail: the most dramatic, intriguing moment of this story, not a portrait. One or two main characters "
               "close to camera with a strong readable emotion, a clear story hint in the frame, high contrast, bold lighting, simple "
               "background, 16:9, no text, no letters, no logos.\n"
               'Answer with JSON only: {"idea": "идея по-русски, одна фраза", "prompt": "full English image prompt"}', con)
    m = re.search(r"\{.*\}", ans.text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    if not d.get("prompt"):
        raise worker.Transient("Claude не придумал обложку")
    return {"idea": str(d.get("idea", "")), "prompt": str(d["prompt"])}


class DrawJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        # обложка проекта — из упаковки (pack: cover1 → cover.jpg); отдельно рисуется только по просьбе (only=cover)
        if params.get("only") == "cover":
            return [("cover", "flow")]
        return [("portraits", "flow"), ("scenes", "flow")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        con, pid = ctx.con, ctx.project_id
        assert pid
        pp = plan_path(con, pid)
        if not pp.exists():
            raise worker.Permanent("сначала персонажи и сцены")
        plan = json.loads(pp.read_text(encoding="utf-8"))
        base = script.project_dir(con, pid)
        p = ctx.params
        only = p.get("only", "all")  # all | cover | cast | scenes
        if ctx.step_key == "cover":
            if only != "cover":  # старые задания с шагом обложки: обложку проекта делает упаковка — её не трогаем
                return str(pp)
            cv = plan.get("cover") or {}
            if not cv.get("prompt") and only == "cover":  # план старый, без обложки — Claude придумывает её по сценарию
                cv = cover_idea(con, pid, plan)
                plan["cover"] = cv
                script.write_json(pp, plan)
            have = [f for f in base.glob("cover.*")] if base.exists() else []
            if not cv.get("prompt") or (have and not p.get("redo_cover")):
                return str(pp)
            f, s = _account(con)
            set_project(con, pid, "running", "Flow рисует обложку")
            files = _draw(f, f"{pid}-cover", [{"prompt": cv["prompt"], **image_opts({**s, "flow_aspect": "16:9"})}], ctx)
            if files and files[0] and Path(files[0]).exists():
                for old in have:
                    old.unlink(missing_ok=True)
                shutil.copyfile(files[0], base / f"cover{Path(files[0]).suffix}")
            if files.throttled:
                raise worker.Transient(THROTTLED, delay=300)
            if not ctx.aborted():
                set_project(con, pid, "review", "Обложка готова")
            return str(pp)
        if only == "cover":
            return str(pp)
        if ctx.step_key == "portraits" and only == "scenes":
            return str(pp)
        if ctx.step_key == "scenes" and only == "cast":
            if not p.get("chain") and not ctx.aborted():  # в цепочке дальше обложки и сцены — проект не останавливается
                set_project(con, pid, "review", "Портреты героев готовы")
            return str(pp)
        bg = project_settings(con, pid).get("background", "images")
        if ctx.step_key == "scenes" and bg == "video" and not p.get("ids"):  # свой видеофайл вместо картинок — сцены не рисуем
            if ctx.aborted():
                return str(pp)
            if p.get("chain"):  # дальше — когда готова и озвучка (chain.maybe_finish)
                from . import chain
                if not chain.maybe_finish(con, pid, exclude=ctx.job_id):
                    set_project(con, pid, "running", "Фон — свой видеофайл, ждём озвучку")
                return str(pp)
            set_project(con, pid, "review", "Фон — свой видеофайл", step=2)
            return str(pp)
        if ctx.step_key == "scenes" and p.get("chain"):
            no_face = [c["name"] for c in plan["characters"] if not (c.get("portrait") and (base / c["portrait"]).exists())]
            if no_face:  # портреты не получились — без них лица в сценах разные: ждём пользователя
                raise worker.Permanent(f"нет портретов героев ({', '.join(no_face)}) — повторите «Портреты героев», затем это задание")
        f, s = _account(con)
        s = {**s, "flow_aspect": project_settings(con, pid).get("aspect", "16:9")}  # формат кадра — у проекта
        if ctx.step_key == "portraits":
            redo = set(p.get("cast_ids") or [])
            todo = [c for c in plan["characters"] if c["id"] in redo or not (c.get("portrait") and (base / c["portrait"]).exists())]
            if todo:
                set_project(con, pid, "running", f"Flow рисует портреты героев ({len(todo)})")
                files = _draw(f, f"{pid}-cast", [{"prompt": c["portrait_prompt"], **image_opts(s)}
                                              for c in todo], ctx)
                (base / "cast").mkdir(exist_ok=True)
                for c, fp in zip(todo, files):
                    if fp and Path(fp).exists():
                        dst = base / "cast" / f"{c['id']}{Path(fp).suffix}"
                        shutil.copyfile(fp, dst)
                        upscale.after_draw(dst, s)
                        c["portrait"] = str(dst.relative_to(base)).replace("\\", "/")
                script.write_json(pp, plan)
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
            missing = [c["name"] for c in plan["characters"] if not c.get("portrait")]
            if missing:
                raise worker.Transient(f"не нарисованы портреты: {', '.join(missing)}")
            return str(pp)
        # сцены
        limit = int(p.get("limit") or 10_000)
        ids = set(p.get("ids") or [])
        if ids:  # перерисовать выбранные сцены
            todo = [sc for sc in plan["scenes"] if sc["id"] in ids]
        else:
            todo = [sc for sc in plan["scenes"] if not (sc.get("image") and (base / sc["image"]).exists())][:limit]
        if todo:
            # все сцены сразу (Flow держит столько картинок одновременно, сколько задано), каждая сохраняется, как только
            # готова: прогресс виден, Flow не простаивает; повторно после перезапуска не заказывается (журнал заказов)
            portraits = {c["name"]: str(base / c["portrait"]) for c in plan["characters"] if c.get("portrait")}
            (base / "scenes").mkdir(exist_ok=True)
            # счёт — по всему проекту, как в шапке шага «Сцены»: «нарисовано 12 из 35»
            total = len(plan["scenes"])
            done = [sum(1 for x in plan["scenes"] if x not in todo and x.get("image") and (base / x["image"]).exists())]
            set_project(con, pid, "running", f"Flow рисует сцены: готово {done[0]} из {total}")
            def save_to(batch: list[dict[str, Any]]):
                def save(i: int, fp: str) -> None:
                    _save(batch[i], fp)
                return save

            def _save(sc: dict[str, Any], fp: str) -> None:
                if not Path(fp).exists():
                    return
                dst = base / "scenes" / f"{sc['id']:03d}{Path(fp).suffix}"
                shutil.copyfile(fp, dst)
                upscale.after_draw(dst, s)  # каждая картинка — через Upscayl (если включено)
                sc["image"] = str(dst.relative_to(base)).replace("\\", "/")
                if sc.get("status") != "done":
                    done[0] += 1
                sc["status"] = "done"
                sc.pop("error", None)
                script.write_json(pp, plan)
                set_project(con, pid, "running", f"Flow рисует сцены: готово {done[0]} из {total}")

            # не нарисованное заказывается снова: повтор того же текста, затем Claude переписывает текст сцены
            batch = list(todo)
            for attempt in range(1, TRIES + 1):
                for sc in batch:
                    sc["status"] = "drawing"
                items = []
                for sc in batch:
                    refs = [portraits[n] for n in sc["chars"] if n in portraits][:3]
                    items.append({"prompt": sc["prompt"], **image_opts(s), **({"reference_images": refs} if refs else {})})
                files = _draw(f, pid, items, ctx, on_done=save_to(batch))
                left = []
                for sc, fp, err in zip(batch, files, files.errors or [""] * len(batch)):
                    if sc.get("status") == "done":
                        continue
                    if fp and Path(fp).exists():
                        _save(sc, fp)
                        continue
                    sc["status"], sc["error"], sc["tries"] = "failed", err[:300], int(sc.get("tries") or 0) + 1
                    left.append(sc)
                script.write_json(pp, plan)
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
                if not left:
                    break
                if attempt < TRIES:
                    if attempt >= 2:  # второй отказ подряд — дело в тексте: переписываем
                        for sc in left:
                            set_project(con, pid, "running", f"Flow не нарисовал «{sc.get('title', sc['id'])}» — Claude переписывает сцену")
                            sc.setdefault("prompt_orig", sc["prompt"])
                            sc["prompt"] = rewrite_prompt(con, sc["prompt"], sc.get("error", ""))
                        script.write_json(pp, plan)
                    set_project(con, pid, "running", f"Flow рисует сцены заново: {len(left)} — попытка {attempt + 1} из {TRIES}")
                batch = left
            missing = [sc for sc in plan["scenes"] if not (sc.get("image") and (base / sc["image"]).exists())]
            if missing and not ids:
                # к монтажу не переходим, пока не готовы все картинки — повтор задания позже
                raise worker.Transient(f"не нарисованы сцены: {', '.join(str(m['id']) for m in missing[:8])} — повтор через 10 минут", delay=600)
        if ctx.aborted():  # задание отменили — цепочку не трогаем
            return str(pp)
        # цепочка: дальше видео-петли фона (если выбраны) или проверка, всё ли готово (озвучка идёт параллельно)
        if p.get("chain") and bg in ("mixed", "loops"):  # видео-петли: дальше Flow оживляет выбранные сцены
            set_project(con, pid, "running", "Картинки готовы — Flow оживляет фон", step=2)
            worker.enqueue(con, "bgloops", {"chain": True}, project_id=pid, title="Видео-петли фона")
            return str(pp)
        if p.get("chain"):  # всё ли готово (озвучка, обложки) — решает цепочка
            from . import chain
            if not chain.maybe_finish(con, pid, exclude=ctx.job_id):
                set_project(con, pid, "running", "Картинки готовы — ждём озвучку")
            return str(pp)
        set_project(con, pid, "review", "Картинки сцен готовы", step=2)
        return str(pp)


worker.register("draw", DrawJob())
