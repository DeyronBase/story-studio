"""Упаковка ролика: 3 обложки в стиле канала, 3 варианта названия, описание с тайм-кодами.

Три обложки — три РАЗНЫХ стиля, снятых с роликов ниши с 1–4 млн просмотров (YouTube, «истории из жизни», 2026-12-11):
  1 teaser   — «стена текста»: крупная завязка-обрыв заглавными во всю высоту (белая с жёлтыми ключевыми словами),
               справа эмоциональное лицо героини, фон кадра виден (не плоская плашка);
  2 portrait — героиня крупно + огромное красивое название в 2–3 слова (жёлтое/белое, разные начертания) и мелкая подпись;
  3 drama    — кинокадр-сцена на весь экран, огромный белый заголовок слева и красная плашка (этот пользователь утвердил).
Обложку ЦЕЛИКОМ, вместе с русским текстом, рисует Flow (Nano Banana 3) по описанию Claude — программа текст не накладывает
(решение пользователя 2026-12-11).
Тайм-коды — настоящие стыки частей озвучки.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import script, worker
from .script_job import project_settings, set_project

W, H = 1280, 720

def system(code: str = "ru") -> str:
    from .prompts import lang
    L = lang(code)
    return (f"You package videos for a {L['name']}-language YouTube storytelling channel ({L['genre']}: family dramas, betrayal, "
            f"in-laws, karma, family secrets, mysticism). Write everything the viewer sees in {L['name']}, in the channel's style: "
            "emotional, intriguing, cut on «…».")


# Как пишут текст обложек ролики ниши с 0,5–4 млн просмотров (разбор 2026-12-11):
#  «Сын сдал избу с угасающей матерью ЗЕЧКЕ, чтобы быстрее получить наследство… А приехав через 5 лет, замер…»
#  «Уезжая на месяц, богач ОСТАВИЛ НЕХОДЯЧУЮ ДОЧЬ НА ЗЕЧКУ, которую все гнали. А когда вернулся… рухнул на колени…»
#  «Выйдя из тюрьмы, ХИРУРГ С ЗОЛОТЫМИ РУКАМИ устроился к богачу сиделкой. А когда в особняк пришла его жена — окостенел…»
#  «Соня улыбалась, смотря на любовницу, мужа и свекровь. Эти трое ещё долго будут вздрагивать, вспоминая её месть…»
# Жёлтым — только ядро конфликта (то, от чего «как так?!»), а не служебные слова.
COVER_TEXT_RULE = (
    "HOW THE COVER WORDS ARE WRITTEN (taken from the niche videos with 0.5–4M views; the examples are Russian — keep the same "
    "structure, but write the real words in the video language):\n"
    "- The teaser is ONE mini-plot sentence in the third person about a named heroine or a role (\"Вера\", \"жена\", "
    "\"свекровь\"), never \"я\": [who] + [an unfair, risky or contrasting act/situation with a concrete detail — a number, a "
    "place, a thing] + a time turn (\"А когда…\", \"А через 5 лет…\", \"На следующий день…\") + it stops on a physical reaction "
    "without the reason (\"замерла\", \"побелела\", \"рухнул на колени\", \"выронила телефон\") and «…». "
    "Example shape: \"НА СВАДЬБЕ ДРУГ МУЖА НЕ ПОДНЯЛ НА ВЕРУ ГЛАЗ. А ЧЕРЕЗ 2 ГОДА ОНА НАШЛА ОДНО ФОТО — И ПОБЕЛЕЛА…\".\n"
    "- YELLOW marks ONLY the conflict core: the 2–5 words that make the viewer think \"how could they?!\" (the unfair act, the "
    "shocking person, the forbidden secret). One yellow group, at most two. Never yellow on filler words (\"почему\", \"годами\", "
    "\"а когда\"). Name in the prompt exactly which words are yellow.\n"
    "- The hook promises a payoff the viewer wants: a revealed secret, justice, revenge, a reversal — without telling it.\n"
    "- Portrait title: a 2–3 word concept like a film name built on the core (\"ЧУЖАЯ СВАДЬБА\", \"МУДРАЯ МЕСТЬ\", "
    "\"ПРОИГРАННАЯ ЖЕНА\"); the yellow word is the emotional key word.\n"
    "- Drama title: a short line in the heroine's voice or a blunt fact, 2–4 lines (\"ВСЕ ЗНАЛИ, КРОМЕ МЕНЯ…\").\n"
    "- Words must be true to the script, spelled correctly, no swearing, no graphic violence.\n")


COVER_RULE = (
    "The three covers are THREE DIFFERENT STYLES, copied from the most viewed videos of this niche — follow each exactly. "
    "All: YouTube thumbnail 16:9, photorealistic, cinematic warm-and-dark grading, the heroine exactly as in CHARACTERS, crisp "
    "perfectly spelled {LANG} text, no logos, no borders.\n"
    "Cover 1 (kind \"teaser\") — a WALL OF TEXT: the left 60% is filled top to bottom with a teaser sentence in heavy condensed "
    "sans-serif ALL CAPS, 5–8 short lines of 2–4 words, mostly white with 2–3 key words in bright yellow, ending with «…» right at "
    "the turn of the story (who did what, and what happened then); behind the text the real scene of the story, darkened and "
    "slightly blurred so the text reads (NOT a flat black panel); the right 40% — a tight close-up of the heroine's face with a "
    "strong emotion (tears, shock), looking at the viewer.\n"
    "Cover 2 (kind \"portrait\") — a beautiful emotional portrait of the heroine (waist-up, in the story's setting, soft "
    "background) on one side; on the other side a HUGE decorative title of 2–3 words that names the story like a film title "
    "(e.g. \"ДРУГ МУЖА\", \"ЧУЖАЯ ТАЙНА\"), first word bright yellow in a bold condensed face, second word white in an elegant "
    "script or italic face, under it a small white caps caption (e.g. \"ЖИЗНЕННАЯ ИСТОРИЯ\").\n"
    "Cover 3 (kind \"drama\") — a dark cinematic full-frame scene of the emotional peak, the heroine large on the right as part "
    "of the scene with a strong emotion, other people behind her out of focus; the left 45% darker with a HUGE white bold "
    "condensed title in {LANG} CAPS, 2–4 lines of 1–3 words, ending with «…»; under it a red rectangular label with a short "
    "white lowercase caption (the genre, e.g. \"семейная драма\").\n"
    "Three different texts, each a hook, never a spoiler.\n" + COVER_TEXT_RULE)


def _prompt(script_md: str, cast: str, mystic: bool, keep: list[str] | None = None, code: str = "ru",
            chapters: list[str] | None = None) -> str:
    from .prompts import lang
    L = lang(code)
    n = L["name"]
    tr = (f' "chapters": ["the {len(chapters)} part titles below translated into {n}, short, same order"],\n' if chapters else "")
    return (f"SCRIPT:\n{script_md[:14000]}\n\nCHARACTERS:\n{cast}\n\n"
            + ("PART TITLES (in Russian, for the YouTube timecodes):\n" + "\n".join(f"- {c}" for c in chapters) + "\n\n" if chapters else "")
            + f"VIDEO LANGUAGE: {n}. Titles, description, tags, timecode titles and ALL words on the covers are in {n}.\n"
            "Make the packaging. The three covers are drawn ENTIRELY by an image model (Nano Banana) together with their "
            f"{n} text — so each cover prompt must spell out the exact {n} words in quotes, their colour and placement. "
            "Answer with JSON only:\n"
            f'{{"titles": ["3 YouTube titles in {n}, up to 90 characters, intriguing, no clickbait lies"],\n'
            f' "description": "2–3 short paragraphs in {n}: what the story is about without spoilers, a question to the viewer",\n'
            f' "tags": ["15 YouTube tags in {n}: the story topic, the genre ({L["genre"]} and the usual genre words of {n} story channels), key words"],\n'
            + tr
            + ' "covers": [{"kind": "teaser", "prompt": "English prompt"}, {"kind": "portrait", "prompt": "..."}, {"kind": "drama", "prompt": "..."}]}\n'
            + COVER_RULE.replace("{LANG}", n)
            + ("These covers are KEPT — the new ones must have different titles and different moments, never repeat their words:\n"
               + "\n".join(f"- {k[:600]}" for k in keep) + "\n" if keep else "")
            + f"Write every {n} word of the covers explicitly inside the prompts, spelled correctly in {n}. "
            + (f"This is a mystical story: make it scary — dark forest/night, the red label says it is a mystical story (in {n}). " if mystic else "")
            + "JSON only.")


def parse(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    if not d.get("covers") or not d.get("titles"):
        raise worker.Transient("Claude не дал упаковку в нужном виде")
    from .textclean import clean  # невидимые символы, длинные тире — и в текстах, и в словах для обложек
    d["titles"] = [clean(str(t)) for t in d.get("titles") or []]
    d["description"] = clean(str(d.get("description") or ""))
    d["tags"] = [clean(str(t)) for t in d.get("tags") or []]
    d["chapters"] = [clean(str(t)) for t in d["chapters"]] if isinstance(d.get("chapters"), list) else d.get("chapters")
    for c in d.get("covers") or []:
        if isinstance(c, dict) and c.get("prompt"):
            c["prompt"] = clean(str(c["prompt"]))
    return d


def timecodes(con, pid: str) -> list[tuple[str, str]]:
    """Тайм-коды: стыки частей озвучки (+ вступление ведущего, если будет в ролике)."""
    from .render_job import _voice
    sections = _voice(con, pid)[0]
    out = []
    for s in sections:
        t = int(s["offset"])
        out.append((f"{t // 60}:{t % 60:02d}", s["title"]))
    return out


def localized_timecodes(con, pid: str, d: dict[str, Any]) -> list[tuple[str, str]]:
    """Тайм-коды по озвучке, названия частей — на языке ролика (перевод из упаковки). Озвучки нет — []."""
    try:
        tc = timecodes(con, pid)
    except worker.Permanent:
        return []
    tr = dict(zip(d.get("chapter_src") or [], d.get("chapter_titles") or []))
    return [(t, tr.get(name) or name) for t, name in tc]


def fill_timecodes(con, pid: str) -> None:
    """Озвучка готова после упаковки — дописать тайм-коды (без Claude) и обновить папку результата."""
    pj = script.project_dir(con, pid) / "pack" / "pack.json"
    if not pj.exists():
        return
    d = json.loads(pj.read_text(encoding="utf-8"))
    tc = localized_timecodes(con, pid, d)
    if tc:
        d["timecodes"] = tc
        script.write_json(pj, d)
    from . import export
    try:
        export.export(con, pid)
    except OSError:
        pass


class PackJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("pack", "flow")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        from .draw_job import THROTTLED, _account, _draw
        from .flow import image_opts
        from .script_job import _ask
        con, pid = ctx.con, ctx.project_id
        assert pid
        base = script.project_dir(con, pid)
        out = base / "pack"
        work = out / "work"
        work.mkdir(parents=True, exist_ok=True)
        got = script.load(con, pid)
        if not got:
            raise worker.Permanent("нет сценария")
        plan = json.loads((base / "plan.json").read_text(encoding="utf-8")) if (base / "plan.json").exists() else {}
        if ctx.params.get("chain"):  # в цепочке обложки идут после портретов: без них героиня на обложках была бы чужой
            no_face = [c["name"] for c in plan.get("characters", []) if not (c.get("portrait") and (base / c["portrait"]).exists())]
            if not plan or no_face:
                raise worker.Permanent(f"нет портретов героев ({', '.join(no_face)}) — повторите «Портреты героев», затем это задание"
                                       if no_face else "сначала персонажи и сцены")
        cast = "\n".join(f"- {c['name']}: {c.get('look', '')}; {c.get('hair', '')}" for c in plan.get("characters", []))
        mystic = plan.get("style") == "noir" or "мистик" in json.dumps(project_settings(con, pid), ensure_ascii=False).lower()
        from .script_job import project_lang
        code = project_lang(con, pid)[0]
        sysmsg = system(code)
        # названия частей — по-русски (интерфейс), в тайм-коды — перевод; переводятся по сценарию, озвучка не нужна
        chapters = [s["title"] for s in got[1]] if code != "ru" else None
        pj = out / "pack.json"
        d = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else {}
        if not d.get("covers") or not isinstance(d["covers"][0], dict):
            set_project(con, pid, "running", "Claude пишет название, описание и обложки")
            d = parse(_ask("plan_scenes", sysmsg, _prompt(script.render(got[1]), cast, mystic, code=code, chapters=chapters), con).text)
            tr = d.pop("chapters", None)
            if chapters and isinstance(tr, list) and len(tr) == len(chapters):
                d["chapter_src"], d["chapter_titles"] = chapters, [str(x).strip() for x in tr]
            d["timecodes"] = localized_timecodes(con, pid, d)  # [] — если озвучки ещё нет: допишутся, когда будет
            d["language"] = code
            script.write_json(pj, d)
        redo = [i for i in ctx.params.get("redo_covers") or [] if i < len(d["covers"])]
        if redo and d.get("covers_job") != ctx.job_id:  # новые описания только для выбранных обложек, остальные не трогаем
            set_project(con, pid, "running", "Claude придумывает новые обложки")
            keep = [c.get("prompt", "") for i, c in enumerate(d["covers"]) if i not in redo]
            new = parse(_ask("plan_scenes", sysmsg, _prompt(script.render(got[1]), cast, mystic, keep, code=code), con).text)["covers"]
            for i in redo:
                d["covers"][i] = new[i % len(new)]
                (out / f"cover{i + 1}.jpg").unlink(missing_ok=True)
            d["covers_job"] = ctx.job_id  # повтор этого же задания не переписывает и не стирает уже нарисованное
            script.write_json(pj, d)
        if not d.get("tags"):  # упаковка без тегов (старая) — дописать (лёгкий уровень)
            from .prompts import lang as _lang
            Ln = _lang(code)
            ans = _ask("tags", f"You write YouTube tags for a {Ln['name']}-language storytelling channel.",
                       f"Title: {(d.get('titles') or [''])[0]}\nDescription: {d.get('description', '')}\n\n"
                       f'Answer with JSON only: ["15 tags in {Ln["name"]}: topic, genre ({Ln["genre"]} and similar), key words"]', con)
            m = re.search(r"\[.*\]", ans.text, re.S)
            try:
                d["tags"] = [str(t) for t in json.loads(m.group(0))][:20] if m else []
            except ValueError:
                d["tags"] = []
            script.write_json(pj, d)
        # обложки целиком рисует Flow — вместе с текстом на языке ролика (решение пользователя); Nano Banana 3 точнее пишет текст
        files_out = [out / f"cover{i}.jpg" for i in range(1, len(d["covers"]) + 1)]
        need = [i for i, f in enumerate(files_out) if not f.exists()]
        if need:
            f, s = _account(con)
            set_project(con, pid, "running", f"Flow рисует обложки: {len(need)}")
            portraits = [str(base / c["portrait"]) for c in plan.get("characters", [])[:1] if c.get("portrait")]
            opts = image_opts({**s, "flow_aspect": "16:9", "flow_host_image_model": "nano_banana_3"}, host=True)
            items = [{"prompt": d["covers"][i]["prompt"], **opts,
                      **({"reference_images": portraits} if portraits else {})} for i in need]
            files = _draw(f, f"{pid}-pack", items, ctx)
            for i, fp in zip(need, files):
                if fp and Path(fp).exists():
                    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", fp, "-vf",
                                    f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", "-q:v", "2", str(files_out[i])],
                                   capture_output=True, timeout=120, creationflags=0x08000000)
            if files.throttled:
                raise worker.Transient(THROTTLED, delay=300)
            if not all(fo.exists() for fo in files_out):
                raise worker.Transient("Flow нарисовал не все обложки — повтор")
        shutil.copyfile(files_out[0], base / "cover.jpg")  # обложка проекта в списках
        d["covers_files"] = [f"pack/{fo.name}" for fo in files_out]
        script.write_json(pj, d)
        from . import export
        export.export(con, pid)  # папка готового результата обновляется
        if ctx.aborted():  # задание отменили — цепочку и состояние проекта не трогаем
            return str(pj)
        if ctx.params.get("chain"):  # обложки готовы — дальше всё решает цепочка (ждёт озвучку и сцены или заканчивает)
            from . import chain
            if not chain.maybe_finish(con, pid, exclude=ctx.job_id):
                set_project(con, pid, "running", "Обложки и описание готовы — дорисовываются сцены")
            return str(pj)
        set_project(con, pid, "review", "Упаковка готова: обложки, название, описание", step=4)
        return str(pj)


worker.register("pack", PackJob())
