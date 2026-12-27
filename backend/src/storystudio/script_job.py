"""Задания сценария.

script       — source (текст истории в папку проекта) → write (главный агент) → check (быстрая модель)
script_edit  — edit (главный агент применяет правку) → check

Каждый шаг возвращает файл; повтор после сбоя не плодит версии (шаг сначала ищет уже сделанную работу).
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from . import llm, prompts, script, stories, worker
from .routes.system import get_settings

log = logging.getLogger("storystudio.script")


def set_project(con, pid: str, status: str, note: str, **extra: Any) -> None:
    """Состояние проекта. Шаг (step) только растёт: этапы идут параллельно и в новом порядке, поздний этап
    со старым номером не отбрасывает проект назад."""
    cols = {"status": status, "current_stage": note, "updated_at": int(time.time()), **extra}
    sets = ", ".join("step=MAX(step, ?)" if k == "step" else k + "=?" for k in cols)
    con.execute(f"UPDATE projects SET {sets} WHERE id=?", (*cols.values(), pid))


def project_lang(con, pid: str) -> tuple[str, bool]:
    """Язык проекта (запоминается при создании) и перенос истории в страну языка."""
    ps, st = project_settings(con, pid), get_settings(con)
    return str(ps.get("language") or st.get("channel_language", "ru")), bool(ps.get("localize", st.get("localize", True)))


def host_timing(con, pid: str) -> dict[str, Any] | None:
    """Тайминги видео ведущего проекта (когда опускает и поднимает голову, когда машет) — меряются по его кадрам."""
    from . import host_job, hostclips
    hid = project_settings(con, pid).get("avatar")
    if not hid or hid == "none":
        return None
    try:
        h = host_job.load(hid)
    except OSError:
        return None
    return hostclips.timing(host_job.host_dir(hid), h, save=host_job.save)


def project_target(con, pid: str, length: str, code: str) -> tuple[int, int]:
    """Сколько слов писать: по материалу историй (задаётся при создании проекта), иначе по выбранной длительности."""
    t = project_settings(con, pid).get("target")
    return (int(t[0]), int(t[1])) if t else prompts.length_target(length, code)


def project_settings(con, pid: str) -> dict[str, Any]:
    r = con.execute("SELECT settings_json FROM projects WHERE id=?", (pid,)).fetchone()
    return json.loads(r[0]) if r else {}


def source_text(con, pid: str) -> str:
    return (script.project_dir(con, pid) / "source.md").read_text(encoding="utf-8")


def _ask(task: str, system: str, user: str, con, schema: dict[str, Any] | None = None) -> llm.Answer:
    try:
        return llm.ask(task, prompts.uiz(system), prompts.uiz(user), get_settings(con), schema=schema)
    except llm.LLMError as e:
        msg = str(e)
        if any(x in msg for x in ("не установлен", "не подключён", "нет ключа", "не подошёл")):
            raise worker.Permanent(msg)
        raise worker.Transient(msg)  # лимит, сеть, таймаут — повторим позже


def narration_person(con, pid: str) -> str:
    """Мистика — от первого лица (как «Таёжные истории»), остальное — от третьего (как «Душевные истории»)."""
    r = con.execute("SELECT d.name FROM projects p JOIN stories s ON s.id=p.story_id LEFT JOIN directions d ON d.id=s.direction_id "
                    "WHERE p.id=?", (pid,)).fetchone()
    return "first" if r and r[0] and "мистик" in r[0].lower() else "third"


def _parse(con, pid: str, ans: llm.Answer) -> list[dict[str, Any]]:
    """Разбор ответа агента; сырой ответ всегда сохраняется рядом — видно, что пришло, если формат не тот."""
    raw = script.project_dir(con, pid) / "script" / f"raw-{int(time.time())}.md"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text(ans.text, encoding="utf-8")
    try:
        return script.parse(ans.text)
    except script.ScriptFormatError as e:
        raise worker.Transient(f"агент вернул сценарий не в том формате ({e}); ответ: {raw.name}")


def humanize(con, pid: str, sections: list[dict[str, Any]], code: str) -> list[dict[str, Any]]:
    """Второй проход Claude: сценарий звучит как живой рассказчик (правила blader/humanizer, переложены на русскую речь).
    Страховка: части, их порядок и длина (±15%) должны совпасть — иначе остаётся исходный текст."""
    try:
        ans = _ask("write_script", prompts.humanize_system(code), prompts.humanize_user(script.render(sections)), con)
        new = script.parse(ans.text)
    except Exception as e:  # noqa: BLE001 — не вышло: сценарий остаётся как был
        log.warning("очеловечивание не удалось: %s", e)
        return sections
    w0, w1 = script.total_words(sections), script.total_words(new)
    if [x["kind"] for x in new] != [x["kind"] for x in sections] or not (0.85 <= w1 / max(1, w0) <= 1.15):
        log.warning("очеловечивание отклонено: части %s→%s, слов %s→%s", len(sections), len(new), w0, w1)
        return sections
    return [{**o, "text": n["text"], "words": n.get("words", o.get("words"))} for o, n in zip(sections, new)]


def _norm(t: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", t.lower()).split())


def find_section(quote: str, sections: list[dict[str, Any]]) -> str | None:
    """Часть сценария, где стоит цитата: точное вхождение, иначе — наибольшее совпадение слов."""
    q = _norm(quote)
    if not q:
        return None
    for s in sections:
        if q in _norm(s["text"]):
            return s["title"]
    qw = set(q.split())
    best = max(sections, key=lambda s: len(qw & set(_norm(s["text"]).split())), default=None)
    return best["title"] if best and len(qw & set(_norm(best["text"]).split())) >= max(3, len(qw) * 0.6) else None


def build_checks(text: str, sections: list[dict[str, Any]], words: int, target: tuple[int, int]) -> list[dict[str, Any]] | None:
    """Пять постоянных пунктов + строки «PROBLEM | вид | цитата | что не так». Длину считаем сами."""
    problems = []
    for line in text.splitlines():
        parts = [x.strip().strip("*`\"") for x in line.strip().lstrip("-*• ").split("|")]
        if len(parts) >= 4 and parts[0].upper() == "PROBLEM":
            problems.append({"kind": parts[1].lower(), "quote": parts[2], "text": " | ".join(parts[3:])})
        elif re.match(r"^\W*PROBLEM\W*:", line, re.I):  # «PROBLEM: "цитата" объяснение» — без разделителей
            rest = re.sub(r"^\W*PROBLEM\W*:\s*", "", line, flags=re.I)
            q = re.search(r"[\"“]([^\"”]{8,})[\"”]", rest)
            problems.append({"kind": "invented", "quote": q.group(1) if q else "", "text": rest})
    if not problems and "NO PROBLEMS" not in text.upper():
        return None  # ответ оборвался или не в том виде
    out: list[dict[str, Any]] = []
    for kind, ok_text in prompts.CHECK_KINDS.items():
        if kind == "length":
            lo, hi = target
            out.append({"ok": True, "text": ok_text, "section": None} if lo <= words <= hi
                       else {"ok": False, "text": f"Длина {words} слов, нужно {lo}–{hi}", "section": None})
            continue
        mine = [p for p in problems if p["kind"] == kind and p["text"]]
        if not mine:
            out.append({"ok": True, "text": ok_text, "section": None})
        for p in mine:
            out.append({"ok": False, "text": p["text"][:300], "section": find_section(p["quote"], sections)})
    return out


def ready_text(con, pid: str) -> str | None:
    """Проект из своего готового сценария (история с source='script'): текст озвучивается слово в слово."""
    sid = con.execute("SELECT story_id FROM projects WHERE id=?", (pid,)).fetchone()[0]
    ids = project_settings(con, pid).get("stories") or [sid]
    if len(ids) != 1 or con.execute("SELECT 1 FROM story_parts sp JOIN raw_posts p ON p.id=sp.post_id "
                                    "WHERE sp.story_id=? AND p.source='script'", (ids[0],)).fetchone() is None:
        return None
    return "\n\n".join(r[0] for r in con.execute("SELECT p.body FROM story_parts sp JOIN raw_posts p ON p.id=sp.post_id "
                                                 "WHERE sp.story_id=? ORDER BY sp.ord", (ids[0],)))


def _check(ctx: worker.StepCtx) -> str:
    con, pid = ctx.con, ctx.project_id
    got = script.load(con, pid)  # type: ignore[arg-type]
    if not got:
        raise worker.Permanent("нет сценария для проверки")
    row, sections = got
    if ready_text(con, pid) is not None:  # свой готовый сценарий сверять не с чем — он и есть источник
        checks: list[dict[str, Any]] = [{"ok": True, "text": "Свой готовый сценарий — озвучивается слово в слово", "section": None}]
        script.set_checks(con, pid, row["n"], checks)  # type: ignore[arg-type]
        out = Path(row["path"]).with_suffix(".checks.json")
        out.write_text(json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")
        return _after_check(ctx, out)
    length = project_settings(con, pid).get("length", "20")  # type: ignore[arg-type]
    code, localize = project_lang(con, pid)  # type: ignore[arg-type]
    target = project_target(con, pid, length, code)  # type: ignore[arg-type]
    set_project(con, pid, "running", "Проверка сценария")  # type: ignore[arg-type]
    adapt = str(project_settings(con, pid).get("adapt") or "")  # type: ignore[arg-type]
    ans = _ask("check_script", prompts.check_system(code, localize, bool(adapt.strip())),
               prompts.check_user(script.render(sections), source_text(con, pid), target, script.total_words(sections), adapt), con)  # type: ignore[arg-type]
    checks = build_checks(ans.text, sections, script.total_words(sections), target)
    if checks is None:
        raise worker.Transient("проверка вернула ответ не в том виде")
    script.set_checks(con, pid, row["n"], checks)  # type: ignore[arg-type]
    out = Path(row["path"]).with_suffix(".checks.json")
    out.write_text(json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")
    return _after_check(ctx, out)


def _after_check(ctx: worker.StepCtx, out: Path) -> str:
    con, pid = ctx.con, ctx.project_id
    if ctx.aborted():  # задание отменили, пока шла проверка — дальше ничего не запускаем
        return str(out)
    if project_settings(con, pid).get("reviewScript", get_settings(con).get("review_script", False)):  # type: ignore[arg-type]
        set_project(con, pid, "review", "Сценарий ждёт проверки")  # type: ignore[arg-type]
    else:
        set_project(con, pid, "waiting", "Сценарий утверждён", step=1)  # type: ignore[arg-type]
        # без проверки — дальше само: озвучка и персонажи со сценами одновременно (chain.py)
        from . import chain
        chain.start_after_script(con, pid)  # type: ignore[arg-type]
    return str(out)


class ScriptJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("source", "native"), ("write", "main"), ("check", "fast")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        con, pid = ctx.con, ctx.project_id
        assert pid
        if ctx.step_key == "source":
            sid = con.execute("SELECT story_id FROM projects WHERE id=?", (pid,)).fetchone()[0]
            ids = project_settings(con, pid).get("stories") or [sid]
            if len(ids) == 1:
                text = stories.full_text(con, ids[0])
            else:  # сборник: истории подряд, каждая со своим заголовком
                text = "\n\n".join(f"=== STORY {i + 1} of {len(ids)}: {(stories.story_view(con, x) or {}).get('title', '')} ===\n\n{stories.full_text(con, x)}"
                                     for i, x in enumerate(ids))
            if not text.strip():
                raise worker.Permanent("у истории нет текста")
            p = script.project_dir(con, pid) / "source.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            return str(p)
        if ctx.step_key == "write":
            done = con.execute("SELECT path FROM script_versions WHERE project_id=? AND n=1", (pid,)).fetchone()
            if done:  # шаг уже сделал работу до сбоя
                return done[0]
            ready = ready_text(con, pid)
            if ready is not None:  # свой готовый сценарий: без Claude, слово в слово
                n = script.save_version(con, pid, script.split_ready(ready), "user", "Свой сценарий")
                return con.execute("SELECT path FROM script_versions WHERE project_id=? AND n=?", (pid, n)).fetchone()[0]
            set_project(con, pid, "running", "Claude пишет сценарий")
            title = con.execute("SELECT title FROM projects WHERE id=?", (pid,)).fetchone()[0]
            length = project_settings(con, pid).get("length", "20")
            code, localize = project_lang(con, pid)
            person, channel = narration_person(con, pid), str(project_settings(con, pid).get("channel") or "")
            target, n = project_target(con, pid, length, code), len(project_settings(con, pid).get("stories") or [1])
            ht = host_timing(con, pid)  # приветствие и прощание — под видео выбранного ведущего
            adapt = str(project_settings(con, pid).get("adapt") or "")  # своя адаптация сюжета (если задана)
            ans = _ask("write_script", prompts.write_system(length, person, localize, channel, code, target, n, ht, adapt),
                       prompts.write_user(title, source_text(con, pid), length, person, localize, channel, code, target, n, ht, adapt), con)
            sections = _parse(con, pid, ans)
            set_project(con, pid, "running", "Claude делает текст живым, как у рассказчика")
            sections = humanize(con, pid, sections, code)
            n = script.save_version(con, pid, sections, "claude", "Первая версия")
            return con.execute("SELECT path FROM script_versions WHERE project_id=? AND n=?", (pid, n)).fetchone()[0]
        if ctx.step_key == "check":
            return _check(ctx)
        raise worker.Permanent(f"неизвестный шаг {ctx.step_key}")


class ScriptEdit:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("edit", "main"), ("check", "fast")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        con, pid, p = ctx.con, ctx.project_id, ctx.params
        assert pid
        if ctx.step_key == "edit":
            mine = con.execute("SELECT path FROM script_versions WHERE project_id=? AND note=?", (pid, p["note"])).fetchone()
            if mine:
                return mine[0]
            got = script.load(con, pid, p.get("from"))
            if not got:
                raise worker.Permanent("нет сценария для правки")
            set_project(con, pid, "running", "Claude правит сценарий")
            adapted = bool(str(project_settings(con, pid).get("adapt") or "").strip())
            ans = _ask("edit_script", prompts.edit_system(project_lang(con, pid)[0], adapted),
                       prompts.edit_user(p["instruction"], script.render(got[1]), source_text(con, pid), project_lang(con, pid)[0]), con)
            sections = _parse(con, pid, ans)
            n = script.save_version(con, pid, sections, "claude", p["note"])
            return con.execute("SELECT path FROM script_versions WHERE project_id=? AND n=?", (pid, n)).fetchone()[0]
        return _check(ctx)


worker.register("script", ScriptJob())
worker.register("script_edit", ScriptEdit())


def edit_note(instruction: str) -> str:
    """Подпись версии: начало инструкции + метка времени, чтобы повтор шага нашёл свою версию."""
    short = " ".join(instruction.split())[:60]
    return f"{short} · {time.strftime('%H:%M:%S')}"
