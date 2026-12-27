"""Задание «Персонажи и сцены»: главный агент читает сценарий и выдаёт актёров (постоянная внешность)
и сцены с промптами картинок. Результат — plan.json в папке проекта."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import prompts, script, worker
from .script_job import _ask, project_lang, project_settings, set_project

SHOTS = {"Общий", "Средний", "Крупный", "Деталь", "POV", "Перебивка"}


def plan_path(con, pid: str) -> Path:
    return script.project_dir(con, pid) / "plan.json"


def _key(title: str) -> str:
    """Название части для сравнения: без регистра, номера («2.»), кавычек и лишних пробелов."""
    t = re.sub(r"^[\s\d.)#:-]+", "", title.strip().lower())
    return re.sub(r"[\s«»\"'„“”]+", " ", t).strip()


def assign_sections(scenes: list[dict[str, Any]], sections: list[dict[str, Any]], weights: list[float] | None = None) -> None:
    """Часть сценария для каждой сцены. Не узнанная — та же, что у предыдущей. Но если узнана меньше чем половина сцен или
    они легли не во все части (Claude подписал части по-своему — немецкий проект 2026-12-14: все 42 сцены «прилипли»
    к вступлению, а последняя картинка растянулась на 11 минут), сцены раскладываются по частям по порядку,
    по длине частей (weights — секунды озвучки, иначе слова)."""
    known = [s["section"] for s in scenes if s["section"]]
    degenerate = len(scenes) >= 2 * len(sections) and (len(known) < len(scenes) / 2 or len(set(known)) < max(2, len(sections) // 2))
    if not degenerate:
        prev = sections[0]["title"]
        for s in scenes:
            prev = s["section"] = s["section"] or prev
        return
    w = weights if weights and len(weights) == len(sections) else [float(x.get("words") or 1) for x in sections]
    total, n = sum(w) or 1.0, len(scenes)
    counts = [max(1, round(n * x / total)) for x in w]
    while sum(counts) > n:
        counts[counts.index(max(counts))] -= 1
    while sum(counts) < n:
        counts[counts.index(max(counts))] += 1
    k = 0
    for sec, c in zip(sections, counts):
        for _ in range(c):
            if k < n:
                scenes[k]["section"] = sec["title"]
                k += 1


def parse_plan(text: str, sections: list[dict[str, Any]]) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("в ответе нет JSON")
    j = json.loads(m.group(0))
    chars = [c for c in j.get("characters", []) if isinstance(c, dict) and c.get("name")]
    by_key = {_key(s["title"]): s["title"] for s in sections}
    scenes = []
    for i, s in enumerate(x for x in j.get("scenes", []) if isinstance(x, dict) and x.get("prompt")):
        scenes.append({
            "id": i + 1, "section": by_key.get(_key(str(s.get("section") or ""))),
            "title": str(s.get("title", ""))[:80], "description": str(s.get("description", ""))[:400],
            "shot": s.get("shot") if s.get("shot") in SHOTS else "Средний", "camera": str(s.get("camera", "Статика"))[:60],
            "light": str(s.get("light", ""))[:60], "emotion": str(s.get("emotion", ""))[:40], "location": str(s.get("location", ""))[:80],
            "chars": [c for c in s.get("chars", []) if isinstance(c, str)][:6], "duration": int(s.get("duration") or 20),
            "kind": "image", "prompt": str(s["prompt"])[:2000], "status": "draft", "image": None,
        })
    if not chars or len(scenes) < 3:
        raise ValueError("мало персонажей или сцен")
    assign_sections(scenes, sections)
    for i, c in enumerate(chars):
        c["id"] = f"c{i + 1}"
        c["portrait"] = None
    title = re.sub(r"\s+", " ", str(j.get("title") or "")).strip(" .«»\"")[:120]
    return {"title": title, "characters": chars, "scenes": scenes} if title else {"characters": chars, "scenes": scenes}


# стиль «Авто»: по направлению истории (мистика — нуар, остальное — кинематографический реализм)
AUTO_STYLE = {"мистик": "noir", "свекров": "drama", "карма": "drama", "измен": "drama"}


def auto_style(con, pid: str) -> str:
    r = con.execute("SELECT d.name FROM projects p JOIN stories s ON s.id=p.story_id LEFT JOIN directions d ON d.id=s.direction_id "
                    "WHERE p.id=?", (pid,)).fetchone()
    name = (r[0] or "").lower() if r else ""
    return next((v for k, v in AUTO_STYLE.items() if k in name), "cine")


class PlanJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("plan", "main")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        con, pid = ctx.con, ctx.project_id
        assert pid
        from . import chain
        out = plan_path(con, pid)
        if out.exists():  # план уже есть (сбой после записи) — цепочка продолжается; повторно ничего не ставится
            if not ctx.aborted():
                chain.after_plan(con, pid)
            return str(out)
        got = script.load(con, pid)
        if not got:
            raise worker.Permanent("нет сценария")
        row, sections = got
        code, localize = project_lang(con, pid)
        seconds = round(script.total_words(sections) / prompts.lang(code)["wpm"] * 60)
        from .voice_job import manifest
        vm = manifest(con, pid)["sections"]
        per = [(x["title"], float(vm[x["id"]]["seconds"])) for x in sections if vm.get(x["id"], {}).get("seconds")]
        if len(per) == len(sections):  # озвучка есть — берём её настоящую длительность
            seconds = round(sum(p[1] for p in per))
        else:
            per = None
        style = project_settings(con, pid).get("style", "auto")
        if style == "auto":
            style = auto_style(con, pid)
        set_project(con, pid, "running", "Claude продумывает персонажей и сцены")
        ans = _ask("plan_scenes", prompts.plan_system(code, localize), prompts.plan_user(script.render(sections), seconds, style, per), con)
        try:
            plan = parse_plan(ans.text, sections)
        except (ValueError, json.JSONDecodeError) as e:
            raise worker.Transient(f"план сцен не разобран: {e}")
        plan["style"] = style
        script.write_json(out, plan)
        if plan.get("title"):  # название проекта — по готовому сценарию (адаптация меняет героев и сюжет)
            con.execute("UPDATE projects SET title=? WHERE id=?", (plan["title"], pid))
        if ctx.aborted():  # задание отменили, пока Claude думал, — план сохранён, но дальше ничего не запускаем
            return str(out)
        set_project(con, pid, "running", "Персонажи и сцены готовы — Flow рисует", step=1)
        # дальше само: портреты героев → обложки → картинки сцен (Flow); озвучка идёт параллельно; картинки Flow бесплатны
        chain.after_plan(con, pid)
        return str(out)


worker.register("plan", PlanJob())
