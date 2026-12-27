"""Ведущий канала — целиком через Google Flow (решение пользователя 2026-12-10).

1. Форма (пол, возраст, внешность, одежда, обстановка) → промпт портрета: поп-фильтр микрофона по центру ЗАКРЫВАЕТ РОТ,
   в руках листы. Flow рисует один вариант (картинки бесплатны); не подошёл — перерисовать.
2. Пользователь выбирает вариант — это единственная картинка ведущего: все видео делаются с неё.
3. Видео (приветствие и петля «читает») — отдельным шагом, по настройкам генерации, тратит кредиты.
Всё лежит в <папка данных>/hosts/<id>/host.json и рядом.
"""

from __future__ import annotations

import json
import secrets as pysecrets
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import upscale, worker
from .config import data_dir

GENDER = {"male": "man", "female": "woman"}
AGE = {"young": "about 28 years old", "adult": "about 40 years old", "middle": "about 50 years old", "senior": "about 65 years old"}


def host_dir(hid: str) -> Path:
    return data_dir() / "hosts" / hid


def load(hid: str) -> dict[str, Any]:
    return json.loads((host_dir(hid) / "host.json").read_text(encoding="utf-8"))


def save(h: dict[str, Any]) -> None:
    d = host_dir(h["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "host.tmp"
    tmp.write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "host.json")


# Генерация ведущего — у каждого ведущего своя (окно ведущего в «Ресурсах»), отдельно от общей вкладки Flow:
# ведущему нужно качество — Nano Banana 3 для картинок, Omni в 1080p для видео.
GEN = {"image": "nano_banana_3", "video": "omni_flash", "res": "1080p"}


def gen_of(h: dict[str, Any]) -> dict[str, str]:
    return {**GEN, **(h.get("gen") or {})}


def with_gen(s: dict[str, Any], h: dict[str, Any]) -> dict[str, Any]:
    g = gen_of(h)
    return {**s, "flow_host_image_model": g["image"], "flow_host_video_model": g["video"], "flow_host_video_res": g["res"]}


def new_host(form: dict[str, Any]) -> dict[str, Any]:
    hid = "h_" + pysecrets.token_hex(3)
    form = dict(form)
    gen = form.pop("gen", None)
    h = {"id": hid, "name": form["name"], "form": form, "status": "drawing", "note": "Flow рисует портрет",
         "variants": [], "portrait": None, "reading": None, "created_at": int(time.time()), **({"gen": gen} if gen else {})}
    save(h)
    return h


def portrait_prompt(form: dict[str, Any]) -> str:
    who = f"a {GENDER.get(form.get('gender'), 'person')} {AGE.get(form.get('age'), '')}".strip()
    parts = [
        f"Photorealistic cinematic waist-up shot of {who}, a warm storyteller host of a story channel, sitting at a wooden desk, facing the camera.",
        f"Appearance: {form['look']}." if form.get("look") else "",
        f"Clothes: {form['outfit']}." if form.get("outfit") else "",
        f"Setting behind him or her: {form.get('setting') or 'a cozy home recording studio with warm amber lamps and bookshelves'}, softly out of focus.",
        "A professional studio microphone on a desk boom arm with a large round black pop filter placed directly in front of the face, "
        "centered, so the pop filter completely covers the mouth." if form.get("mic", True) else "",
        "Holds a few sheets of printed paper in both hands above the desk." if form.get("papers", True) else "",
        "Warm cinematic light, shallow depth of field, 16:9. No text, no logos.",
    ]
    return " ".join(p for p in parts if p)


def reading_prompt() -> str:
    return ("Exactly the same photo as the reference image: the same person, face, hair, clothes, desk, studio, light, "
            "camera position and framing. The microphone, its boom arm and the round pop filter stay in EXACTLY the same place "
            "and size as in the reference, in front of the mouth; the hands and the sheets of paper stay in the same place. "
            "Only the head and eyes are lowered: the person looks down at the papers and reads them attentively, "
            "not looking at the camera. No text.")




def _gray(path: Path, w: int = 160, h: int = 90) -> bytes:
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                       capture_output=True, timeout=60)
    return r.stdout


def frame_diff(a: Path, b: Path) -> float:
    """Насколько кадр b отличается от a (средняя разница яркости 0–255). Голова опущена у всех вариантов одинаково,
    поэтому разницу между вариантами дают сдвинутый микрофон, стойка, руки, листы и фон: меньше — точнее."""
    x, y = _gray(a), _gray(b)
    if not x or len(x) != len(y):
        return 1e9
    return sum(abs(p - q) for p, q in zip(x, y)) / len(x)


def match_pct(diff: float) -> int:
    return max(0, min(100, round(100 - diff * 4)))


def portrait_hd_prompt() -> str:
    return ("Exactly the same photo as the first reference image: the same person, face, hair, clothes, desk, studio, light, camera "
            "position and framing; the microphone, its boom arm and the round pop filter in EXACTLY the same place and size, in front "
            "of the mouth; the hands and the sheets of paper in exactly the same place. The only change: the person raises the head "
            "and looks straight into the camera with a warm friendly smile, like in the second reference image. No text.")


def edit_prompt(instruction: str) -> str:
    return ("The same person as in the reference image: exactly the same face, the same scene, desk, studio, light and camera angle, "
            "the microphone with the round pop filter in exactly the same place covering the mouth. "
            f"Change only this: {instruction.strip()}. Keep everything else identical. No text.")


# Картинка ведущего одна — портрет. Кадр «читает» (голова опущена) берётся из видео приветствия, которое Flow сделал
# из того же портрета, поэтому микрофон на нём на месте. Стыки без скачков:
#   приветствие: портрет → опускает голову (последний кадр = кадр «читает»)
#   петля:       «читает» → «читает» (голова всё время опущена)
#   прощание:    «читает» → поднимает голову, машет → портрет
LOCK = (" IMPORTANT: the microphone, its boom arm and the round pop filter are rigidly fixed and stay perfectly still in exactly the same place "
        "for the whole shot, covering the mouth; the desk, lamps and background do not move. Static locked-off tripod camera, no zoom, no pan, "
        "no cuts. No text.")
VIDEO = {
    "greeting": ("For the first 5 seconds the person keeps looking straight into the camera with a warm friendly smile and greets "
                 "the viewers with a slow welcoming nod; only in the last 2 seconds calmly lowers the head to the papers and starts reading. "
                 "Hands stay on the papers."),
    "loop": ("The person just sits and reads the sheets of paper continuously, without stopping, for the whole clip: "
             "head stays lowered over the papers, only the eyes move slowly along the lines from left to right and down to the next line. "
             "Neutral calm face, no emotions: no smile, no frown, no surprise, no talking, no nodding. "
             "Never looks up, never raises the head, does NOT turn or flip the pages; hands and papers stay still. "
             "Natural calm breathing, an occasional slow blink. Minimal movement — this clip is looped for many minutes."),
    "farewell": ("The person finishes reading, calmly raises the head from the papers, looks into the camera with a warm smile, "
                 "lifts one hand and gives a short friendly wave goodbye, then puts the hand back on the papers."),
}


def _video(ctx: worker.StepCtx, h: dict[str, Any], kind: str) -> str:
    from .draw_job import THROTTLED, _account, _draw
    from .flow import video_opts
    d = host_dir(h["id"])
    if not h.get("portrait"):
        raise worker.Permanent("сначала нужен портрет")
    if not (h.get("reading") and (d / h["reading"]).exists()):
        raise worker.Permanent("сначала поза «читает» — видео идут между портретом и ней")
    f, s = _account(ctx.con)
    s = with_gen(s, h)
    portrait, reading = d / h["portrait"], d / str(h.get("reading") or "")
    first, last = {"greeting": (portrait, reading), "loop": (reading, reading), "farewell": (reading, portrait)}[kind]
    item = {"prompt": VIDEO[kind] + LOCK, **video_opts(s, host=True), "first_frame": str(first), **({"last_frame": str(last)} if last else {})}
    files = _draw(f, f"host-{h['id']}", [item], ctx)
    fp = files[0] if files else None
    if not (fp and Path(fp).exists()):
        if files.throttled:
            raise worker.Transient(THROTTLED, delay=300)
        raise worker.Transient("Flow не сделал видео (кредиты списываются только за готовое)")
    from .flow import note_download
    note_download(f.n, fp, item.get("download_quality") == "upscaled")
    name = f"{kind}-{int(time.time())}{Path(fp).suffix}"  # новое имя — чтобы окно не показывало старое из кэша
    shutil.copyfile(fp, d / name)
    old = h.get(kind)
    h = load(h["id"])
    h.update({kind: name, "status": "ready", "note": "Готово", "stale": [x for x in h.get("stale", []) if x != kind]})
    save(h)
    if old and old != name:
        (d / old).unlink(missing_ok=True)
    return str(d / name)


class HostJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        st = params.get("stage", "variants")
        return [("greeting", "flow"), ("loop", "flow"), ("farewell", "flow")] if st == "all" else [(st, "flow")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        from .draw_job import THROTTLED, _account, _draw
        from .flow import image_opts
        h = load(ctx.params["hid"])
        d = host_dir(h["id"])
        if ctx.step_key in ("greeting", "loop", "farewell"):  # аккаунт Flow видео ищут сами
            return _video(ctx, h, ctx.step_key)
        f, s = _account(ctx.con)
        s = with_gen(s, h)
        opts = {**image_opts(s, host=True), "aspect_ratio": "16:9"}
        if ctx.step_key == "edit":
            files = _draw(f, f"host-{h['id']}", [{"prompt": edit_prompt(ctx.params["instruction"]), **opts,
                                                    "reference_images": [str(d / h["portrait"])]}], ctx)
            fp = files[0] if files else None
            if not (fp and Path(fp).exists()):
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
                raise worker.Transient("Flow не перерисовал портрет")
            name = f"edit-{int(time.time())}{Path(fp).suffix}"
            shutil.copyfile(fp, d / name)
            upscale.after_draw(d / name, s)  # каждая картинка Flow — через Upscayl (если включено)
            h.update(variants=[h["portrait"], name], status="choose", note="Выберите: прежний портрет или новый")
            save(h)
            return str(d / name)
        if ctx.step_key == "variants":
            have = [v for v in h["variants"] if (d / v).exists()]
            need = 1 - len(have)
            if need > 0:
                files = _draw(f, f"host-{h['id']}", [{"prompt": portrait_prompt(h["form"]), **opts} for _ in range(need)], ctx)
                for fp in files:
                    if fp and Path(fp).exists():
                        name = f"variant-{len(have) + 1}{Path(fp).suffix}"
                        shutil.copyfile(fp, d / name)
                        upscale.after_draw(d / name, s)
                        have.append(name)
                h["variants"] = have
                if files.throttled and not have:
                    h["note"] = "Google попросил притормозить — продолжу через 5 минут"
                    save(h)
                    raise worker.Transient(THROTTLED, delay=300)
            if not h["variants"]:
                raise worker.Transient("Flow не нарисовал ни одного варианта")
            h.update(status="choose", note="Выберите портрет")
            save(h)
            return str(d / "host.json")
        if ctx.step_key == "portrait_hd":
            # портрет заново в высоком разрешении ОТ позы «читает»: тот же кадр, только голова поднята — приветствие
            # и прощание идут между двумя кадрами, совпадающими во всём, кроме головы
            if not (h.get("reading") and (d / h["reading"]).exists()):
                raise worker.Permanent("сначала поза «читает»")
            files = _draw(f, f"host-{h['id']}", [{"prompt": portrait_hd_prompt(), **opts,
                                                  "reference_images": [str(d / h["reading"]), str(d / h["portrait"])]}], ctx)
            ok = [Path(x) for x in files if x and Path(x).exists()]
            if not ok:
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
                raise worker.Transient("Flow не перерисовал портрет")
            name = f"portrait-{int(time.time())}{ok[0].suffix}"
            shutil.copyfile(ok[0], d / name)
            upscale.after_draw(d / name, s)
            h = load(h["id"])
            h.update(portrait_prev=h.get("portrait"), portrait=name, status="ready", note="Портрет перерисован",
                     reading_match=match_pct(frame_diff(d / name, d / h["reading"])),
                     stale=sorted(set(h.get("stale", [])) | {k for k in ("greeting", "farewell") if h.get(k)}))
            save(h)
            return str(d / name)
        if ctx.step_key == "reading":
            # поза «читает» по портрету: один вариант (бесплатно); совпадение с портретом (микрофон, руки, фон) показывается,
            # не подошёл — кнопка «Поза» перерисует
            files = _draw(f, f"host-{h['id']}", [{"prompt": reading_prompt(), **opts, "reference_images": [str(d / h["portrait"])]}], ctx)
            ok = [Path(x) for x in files if x and Path(x).exists()]
            if not ok:
                if files.throttled:
                    raise worker.Transient(THROTTLED, delay=300)
                raise worker.Transient("Flow не нарисовал позу «читает»")
            name = f"reading-{int(time.time())}{ok[0].suffix}"
            shutil.copyfile(ok[0], d / name)
            upscale.after_draw(d / name, s)
            h = load(h["id"])
            old = h.get("reading")
            if old and old != name:
                h["stale"] = sorted(set(h.get("stale", [])) | {k for k in ("greeting", "loop", "farewell") if h.get(k)})
            h.update(reading=name, reading_match=match_pct(frame_diff(d / h["portrait"], d / name)), status="ready",
                     note="Портрет и поза «читает» готовы")
            h.pop("reading_variants", None)
            save(h)
            return str(d / "host.json")
        raise worker.Permanent(f"неизвестный этап {ctx.step_key}")


worker.register("host", HostJob())
