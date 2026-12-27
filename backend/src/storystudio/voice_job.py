"""Озвучка сценария через Lumean: по заказу на каждую часть (переозвучить можно одну часть, а не весь ролик).

Для каждой части сохраняются звук (voice/<id>.mp3), точные тайм-коды слов (voice/<id>.json — result.json Lumean)
и субтитры (voice/<id>.srt). Опись — voice/voice.json: часть → файл, длительность, хэш текста.
Часть озвучивается заново, только если её текст изменился (хэш) — деньги не тратятся повторно.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any

from . import lumean, prompts, script, worker
from .script_job import project_settings, set_project

log = logging.getLogger("storystudio.voice")

READY = {"completed", "result_delivered"}
FAILED = {"failed", "compensated", "cancelled"}
PARALLEL = 4  # у Lumean до 5 заказов ElevenLabs одновременно


def voice_dir(con, pid: str) -> Path:
    return script.project_dir(con, pid) / "voice"


def manifest(con, pid: str) -> dict[str, Any]:
    f = voice_dir(con, pid) / "voice.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sections": {}}


def save_manifest(con, pid: str, m: dict[str, Any]) -> None:
    script.write_json(voice_dir(con, pid) / "voice.json", m)


def text_hash(template: str, text: str) -> str:
    return hashlib.sha256(f"{template}\n{text}".encode()).hexdigest()[:16]


def template_of(con, pid: str) -> str:
    from .routes.system import get_settings
    ps, st = project_settings(con, pid), get_settings(con)
    code = ps.get("language") or st.get("channel_language", "ru")
    t = ps.get("voice") or (st.get("voice_defaults") or {}).get(code) \
        or (st.get("voice_template") if code == st.get("channel_language", "ru") else None)
    if not t:
        raise worker.Permanent("не выбран голос диктора — Ресурсы → Голоса → «Сделать основным»")
    return str(t)


def pin_template(con, pid: str, tpl: str) -> None:
    """Голос проекта запоминается в его настройках, когда им озвучено: смена основного голоса потом не делает
    готовую озвучку «устаревшей» (иначе проект не дошёл бы до монтажа)."""
    con.execute("UPDATE projects SET settings_json=json_set(settings_json, '$.voice', ?) "
                "WHERE id=? AND COALESCE(json_extract(settings_json, '$.voice'), '')=''", (tpl, pid))


def todo(con, pid: str) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Какие части нужно озвучить: нет файла или текст/голос изменились."""
    got = script.load(con, pid)
    if not got:
        raise worker.Permanent("нет сценария")
    tpl = template_of(con, pid)
    m = manifest(con, pid)
    d = voice_dir(con, pid)
    need = []
    for s in got[1]:
        h = text_hash(tpl, s["text"])
        cur = m["sections"].get(s["id"])
        if not (cur and cur.get("hash") == h and (d / cur["file"]).exists()):
            need.append({**s, "hash": h})
    if len(need) < len(got[1]):  # часть уже озвучена этим голосом — он и есть голос проекта
        pin_template(con, pid, tpl)
    return tpl, need, m


def voice_ready(con, pid: str) -> bool:
    """Озвучка готова: у каждой части есть звук по её нынешнему тексту и голосу проекта (то же считает шаг «Озвучка»)."""
    try:
        return not todo(con, pid)[1]
    except worker.Permanent:
        return False


def speech_texts(con, pid: str, need: list[dict[str, Any]]) -> dict[str, str]:
    """Текст для голоса (вычитка под озвучку): числа и сокращения прописью, «ё», ударения в словах, которые голос может
    прочитать неверно. Сценарий не меняется; субтитры строятся по таймингам озвучки, поэтому показывают этот текст (без знаков ударения). Запоминается по хэшу части."""
    import re

    from .script_job import _ask, project_lang
    from .textclean import clean, strip_stress
    f = voice_dir(con, pid) / "speech.json"
    cache: dict[str, str] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    miss = [s for s in need if s["hash"] not in cache]
    if miss:
        code = project_lang(con, pid)[0]
        set_project(con, pid, "running", "Claude готовит текст для голоса: ударения, числа, сокращения")
        got: dict[str, Any] = {}
        try:
            ans = _ask("check_script", prompts.speech_system(code), prompts.speech_user(miss), con)
            m = re.search(r"\{.*\}", ans.text, re.S)
            got = json.loads(m.group(0)) if m else {}
        except Exception as e:  # noqa: BLE001 — не вышло: озвучивается текст сценария как есть
            log.warning("вычитка под голос не удалась: %s", e)
        for s in miss:
            t = got.get(s["id"]) if isinstance(got.get(s["id"]), str) else None
            ratio = len(strip_stress(t or "")) / max(1, len(s["text"]))
            cache[s["hash"]] = clean(t) if t and 0.85 <= ratio <= 2.2 else clean(s["text"])
        script.write_json(f, cache)
    return {s["id"]: cache.get(s["hash"], s["text"]) for s in need}


def duration(path: Path) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=30)
        return round(float(out.stdout.strip()), 2)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def _after_voice(con, pid: str, ctx: worker.StepCtx) -> None:
    """Озвучка готова: в цепочке — проверка, всё ли готово (chain.maybe_finish: если картинки и обложки тоже готовы,
    проект идёт на проверку или в монтаж; иначе это сделает последний закончивший этап)."""
    from . import chain
    if ctx.aborted():  # задание отменили — цепочку не трогаем
        return
    if ctx.params.get("chain"):
        if not (script.project_dir(con, pid) / "plan.json").exists() and not chain.active(con, pid, ("plan",), ctx.job_id):
            worker.enqueue(con, "plan", {}, project_id=pid, title="Персонажи и сцены")  # старые проекты: план ещё не делали
        if not chain.maybe_finish(con, pid, exclude=ctx.job_id):
            set_project(con, pid, "running", "Озвучка готова — дорисовываются картинки")
    else:
        set_project(con, pid, "review", "Озвучка готова", step=3)


class VoiceJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("voice", "native")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        con, pid = ctx.con, ctx.project_id
        assert pid
        tpl, need, m = todo(con, pid)
        pin_template(con, pid, tpl)  # голос проекта — тот, которым озвучивается
        d = voice_dir(con, pid)
        d.mkdir(parents=True, exist_ok=True)
        if not need:
            _after_voice(con, pid, ctx)
            return str(d / "voice.json")
        try:
            lu = lumean.Lumean()
        except lumean.LumeanError as e:
            raise worker.Permanent(str(e))
        speech = speech_texts(con, pid, need)  # что слышит зритель: ударения, «ё», числа прописью
        try:
            pending = list(need)
            running: dict[str, dict[str, Any]] = {}  # order id → часть
            done = 0
            deadline = time.time() + 60 * 60
            while (pending or running) and time.time() < deadline:
                if ctx.cancelled():  # заказы Lumean доделаются сами; после паузы находятся по имени и не оплачиваются снова
                    raise worker.Paused() if ctx.paused() else worker.Transient("остановлено")
                while pending and len(running) < PARALLEL:
                    s = pending.pop(0)
                    name = f"storystudio-{pid}-{s['id']}-{s['hash'][:8]}"
                    try:  # заказ с таким именем уже есть (оборвалась связь) — не платим второй раз
                        old = lu.find_order(name)
                        oid = str(old["id"]) if old and str(old.get("status", "")).lower() not in FAILED else lu.create_order(tpl, speech.get(s["id"], s["text"]), name)
                    except lumean.LumeanError as e:
                        msg = str(e)
                        if "баланс" in msg.lower() or "insufficient" in msg.lower():
                            raise worker.Permanent(f"Lumean: не хватает баланса — {msg}")
                        raise worker.Transient(msg)
                    running[oid] = s
                set_project(con, pid, "running", f"Lumean озвучивает: {done} из {len(need)} частей")
                time.sleep(4)
                for oid, s in list(running.items()):
                    try:
                        o = lu.get_order(oid)
                    except lumean.LumeanError:
                        continue
                    st = str(o.get("status", "")).lower()
                    if st == "partially_completed":
                        try:
                            lu.retry_failed(oid)
                        except lumean.LumeanError as e:
                            log.warning("Lumean: повтор части «%s» не принят: %s", s["title"], e)
                        continue
                    if st in FAILED:
                        raise worker.Transient(f"Lumean не озвучил часть «{s['title']}» ({st})")
                    if st not in READY:
                        continue
                    res = o.get("result") or {}
                    files = res.get("files") or []
                    if not files:
                        raise worker.Transient(f"Lumean не отдал звук части «{s['title']}»")
                    audio = d / f"{s['id']}.mp3"
                    try:
                        audio.write_bytes(lu.download(files[0]))
                    except lumean.LumeanError as e:  # заказ оплачен и готов — повтор скачает его же (найдётся по имени)
                        raise worker.Transient(f"Lumean: звук части «{s['title']}» не скачался — {e}")
                    extra = {}
                    for path in res.get("service_files") or []:
                        base = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
                        if base in ("result.json", "subtitles.srt"):
                            ext = "json" if base.endswith(".json") else "srt"
                            try:
                                (d / f"{s['id']}.{ext}").write_bytes(lu.download(path))
                                extra[ext] = f"{s['id']}.{ext}"
                            except Exception:  # noqa: BLE001 — тайм-коды — бонус, звук важнее
                                pass
                    m["sections"][s["id"]] = {"file": audio.name, "hash": s["hash"], "seconds": duration(audio), "title": s["title"],
                                              "order": oid, "timings": extra.get("json"), "srt": extra.get("srt")}
                    save_manifest(con, pid, m)
                    del running[oid]
                    done += 1
            if pending or running:
                raise worker.Transient("Lumean не успел за час")
        finally:
            lu.close()
        _after_voice(con, pid, ctx)
        return str(d / "voice.json")


worker.register("voice", VoiceJob())
