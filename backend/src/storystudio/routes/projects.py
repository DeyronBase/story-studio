"""Проекты: создание из истории, список, сценарий (версии, ручные правки, правка через Claude, утверждение)."""

from __future__ import annotations

import errno
import json
import shutil
import secrets as pysecrets
import sqlite3
import time
import zlib
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import db, script, worker
from ..api import DB, Auth
from ..config import data_dir
from ..script_job import edit_note
from .system import get_settings

router = APIRouter(prefix="/api/projects", dependencies=[Auth])


def _latest_job(con: sqlite3.Connection, pid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM jobs WHERE project_id=? ORDER BY id DESC LIMIT 1", (pid,)).fetchone()


def project_cover(p: sqlite3.Row) -> str | None:
    """Обложка проекта для карточки: своя (cover.*, фаза «Упаковка»), иначе первая сцена, иначе портрет главного героя."""
    d = Path(p["dir"])
    for f in sorted(d.glob("cover.*")) if d.exists() else []:
        return f"projects/{p['id']}/{f.name}"
    try:
        plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for sc in plan.get("scenes", []):
        if sc.get("image") and (d / sc["image"]).exists():
            return f"projects/{p['id']}/{sc['image']}"
    for c in plan.get("characters", []):
        if c.get("portrait") and (d / c["portrait"]).exists():
            return f"projects/{p['id']}/{c['portrait']}"
    return None


def project_view(con: sqlite3.Connection, pid: str) -> dict[str, Any] | None:
    p = con.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        return None
    status, note = p["status"], p["current_stage"] or ""
    j = _latest_job(con, pid)
    if j is not None and j["status"] == "failed":
        status, note = "failed", f"Ошибка: {j['error'] or 'шаг не выполнен'}"
    elif j is not None and j["status"] == "queued" and not con.execute(
            "SELECT 1 FROM steps WHERE job_id=? AND status!='pending'", (j["id"],)).fetchone():
        status, note = "waiting", "В очереди"
    v = script.latest(con, pid)
    stages = _stages(con, pid, note)
    voice = next((x for x in stages or [] if x.get("id") == "voice"), None)
    return {
        "id": p["id"], "title": p["title"], "storyId": p["story_id"], "hue": p["hue"], "status": status, "step": p["step"],
        "note": note, "updatedAt": p["updated_at"], "createdAt": p["created_at"],
        "duration": voice.get("text") if voice and voice.get("state") == "done" else None,  # длина озвучки, «8:18»
        "settings": json.loads(p["settings_json"]), "scriptWords": v["words"] if v else None, "jobId": j["id"] if j is not None else None,
        "cover": project_cover(p), "stages": stages,
    }


def _stages(con: sqlite3.Connection, pid: str, note: str) -> list[dict[str, Any]] | None:
    from ..stages import stages
    try:
        return stages(con, pid, note)
    except Exception:  # noqa: BLE001 — этапы — подсказка для экрана, проект показывается и без них
        return None


@router.get("")
def list_projects(con: sqlite3.Connection = DB) -> list[dict[str, Any]]:
    ids = [r[0] for r in con.execute("SELECT id FROM projects ORDER BY updated_at DESC")]
    return [v for v in (project_view(con, i) for i in ids) if v]


def _get(con: sqlite3.Connection, pid: str) -> dict[str, Any]:
    v = project_view(con, pid)
    if not v:
        raise HTTPException(404, "проект не найден")
    return v


@router.get("/{pid}")
def get_project(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    return _get(con, pid)


VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
FFMPEG_MISSING = "не найден FFmpeg — установите его (Настройки → Подключения → FFmpeg) и перезапустите программу"


@router.post("/pick-video")
def pick_video() -> dict[str, Any]:
    """Окно выбора своего видеофайла для фона (на этом компьютере)."""
    import subprocess

    from ._dialogs import NO_WINDOW, ask
    path = ask("Видео для фона", [("Видео", "*.mp4 *.mov *.mkv *.webm *.avi *.m4v")])
    if not path:
        return {"path": ""}
    p = Path(path)
    if p.suffix.lower() not in VIDEO_EXT or not p.is_file():
        raise HTTPException(400, "это не видеофайл")
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height", "-of", "json", str(p)],
                           capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise HTTPException(400, FFMPEG_MISSING)
    except subprocess.TimeoutExpired:
        raise HTTPException(400, "видео не читается: ffprobe не ответил")
    try:
        info = json.loads(r.stdout)
        st = next(x for x in info.get("streams", []) if x.get("width"))
        from .. import previews
        return {"path": str(p), "name": p.name, "seconds": round(float(info["format"]["duration"]), 1), "width": st["width"], "height": st["height"],
                "thumb": previews.thumb(p)}
    except (ValueError, KeyError, StopIteration):
        raise HTTPException(400, "видео не читается")


class NewProject(BaseModel):
    storyId: str = ""
    storyIds: list[str] = Field(default_factory=list, max_length=6)  # сборник: несколько историй одного ролика
    voice: str = Field(default="", max_length=40)  # id шаблона Lumean; пусто — голос по умолчанию из настроек
    style: str = Field(default="cine", max_length=40)
    avatar: str = Field(default="a1", max_length=40)
    length: Literal["12", "20", "40", "60"] = "20"
    channel: str = Field(default="", max_length=60)  # название канала для приветствия; у каждого проекта своё
    aspect: Literal["16:9", "9:16"] = "16:9"  # горизонтальный ролик для YouTube или вертикальный (Shorts)
    reviewScript: bool = False
    reviewExport: bool = False
    camera: Literal["parallax", "zoom"] = "parallax"   # параллакс 2.5D (картинка «выдавливается» по глубине) или наезд
    background: Literal["images", "mixed", "loops", "video"] = "images"  # картинки / + видео-петли / только видео-петли / свой файл
    bgLoops: int = Field(default=3, ge=1, le=5)          # сколько видео-петель в режиме «картинки + видео»
    bgFile: str = Field(default="", max_length=1000)     # свой видеофайл (путь на этом компьютере)
    language: str = Field(default="", pattern=r"^(|[a-z]{2})$")  # язык ролика: сценарий, озвучка, субтитры, упаковка, обложки
    adapt: str = Field(default="", max_length=2000)  # своя адаптация сюжета (кто герои, что меняется); пусто — строго по истории


def target_words(length: str, src_words: int, code: str) -> list[int]:
    """Сколько слов писать: по материалу (пересказ ≈ 0,9 слова на слово оригинала), но не больше выбранной длительности.
    Историю не растягиваем."""
    from ..prompts import length_target
    from ..stories import RETELL
    lo, hi = length_target(length, code)
    natural = int(src_words * RETELL)
    top = min(hi, max(natural, 300))
    return [min(lo, int(top * 0.85)), top]


class PickIn(BaseModel):
    length: Literal["12", "20", "40", "60"] = "20"
    directionId: str | None = None


@router.post("/pick")
def pick_stories(body: PickIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Подобрать истории под длительность: одна длинная или сборник одного направления."""
    from ..pick import pick
    return pick(con, body.length, body.directionId)


@router.post("")
def create(body: NewProject, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    from ..usage import projects_using
    ids = list(dict.fromkeys(body.storyIds or ([body.storyId] if body.storyId else [])))
    if not ids:
        raise HTTPException(400, "выберите историю")
    rows = [con.execute("SELECT * FROM stories WHERE id=?", (i,)).fetchone() for i in ids]
    if not all(rows):
        raise HTTPException(404, "история не найдена")
    if any(r["status"] not in ("new", "shortlist") or projects_using(con, r["id"]) for r in rows):
        raise HTTPException(400, "история уже использована в другом проекте или отклонена")
    s = rows[0]
    body.storyId = ids[0]
    src_words = sum(r["words_total"] for r in rows)
    from ..prompts import LANGS
    st_ = get_settings(con)
    code = body.language if body.language in LANGS else st_.get("channel_language", "ru")
    if not (body.voice or (st_.get("voice_defaults") or {}).get(code)):
        raise HTTPException(400, "сначала выберите голос диктора: Ресурсы → Голоса")
    if body.background == "video":
        src_bg = Path(body.bgFile)
        if not (body.bgFile and src_bg.is_file() and src_bg.suffix.lower() in VIDEO_EXT):
            raise HTTPException(400, "выберите свой видеофайл для фона")
    if body.channel.strip():  # запоминаем — в следующем проекте подставится само
        db.set_setting(con, "channel_name", body.channel.strip())
    pid = "p_" + pysecrets.token_hex(4)
    folder = data_dir() / "projects" / pid
    folder.mkdir(parents=True, exist_ok=True)
    if body.background == "video":  # свой фон копируется в проект — исходный файл можно потом удалить
        (folder / "bg").mkdir(exist_ok=True)
        shutil.copyfile(body.bgFile, folder / "bg" / f"own{Path(body.bgFile).suffix.lower()}")
        body.bgFile = f"bg/own{Path(body.bgFile).suffix.lower()}"
    now = int(time.time())
    with db.tx(con):
        con.execute(
            "INSERT INTO projects (id,story_id,title,dir,settings_json,status,current_stage,created_at,updated_at,step,hue) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (pid, body.storyId, (s["title_ru"] or s["title"]) if len(ids) == 1 else f"Сборник: {(s['title_ru'] or s['title'])[:70]} и ещё {len(ids) - 1}", str(folder),
             json.dumps({**body.model_dump(exclude={"storyId", "storyIds", "language"}), "stories": ids, "target": target_words(body.length, src_words, code),
                         "language": code, "localize": bool(st_.get("localize", True))}), "waiting", "В очереди",
             now, now, 0, zlib.crc32(body.storyId.encode()) % 360))
        for i in ids:
            con.execute("UPDATE stories SET status='in_production', updated_at=? WHERE id=?", (now, i))
    worker.enqueue(con, "script", {}, project_id=pid, title=f"Сценарий: {s['title'][:60]}")
    request.app.state.worker.wake()
    return _get(con, pid)


# ---- сценарий

@router.get("/{pid}/script")
def get_script(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any] | None:
    _get(con, pid)
    return script.view(con, pid)


class Section(BaseModel):
    kind: str = Field(max_length=20)
    title: str = Field(max_length=120)
    text: str = Field(max_length=60_000)


class ScriptIn(BaseModel):
    sections: list[Section] = Field(min_length=1, max_length=60)


@router.put("/{pid}/script")
def save_script(pid: str, body: ScriptIn, con: sqlite3.Connection = DB) -> dict[str, Any] | None:
    _get(con, pid)
    if not script.latest(con, pid):
        raise HTTPException(400, "сценарий ещё не написан")
    secs = [{"kind": x.kind if x.kind in script.KINDS else "rising", "title": x.title.strip() or "Часть",
             "text": x.text.strip(), "words": script.words(x.text)} for x in body.sections if x.text.strip()]
    if not secs:
        raise HTTPException(400, "сценарий пустой — напишите текст хотя бы в одной части")
    script.save_version(con, pid, secs, "user", "Правка вручную", replace_last_user=True)
    return script.view(con, pid)


class EditIn(BaseModel):
    instruction: str = Field(min_length=3, max_length=2000)


def _busy(con: sqlite3.Connection, pid: str, kinds: tuple[str, ...] = ()) -> bool:
    """Задание ждёт или идёт — или шаг ещё выполняется (отменённое задание доделывает текущий шаг). kinds — только эти виды."""
    only = f" AND j.kind IN ({','.join('?' * len(kinds))})" if kinds else ""
    return bool(con.execute(f"SELECT 1 FROM jobs j WHERE j.project_id=? AND j.status IN ('queued','running'){only}", (pid, *kinds)).fetchone()
                or con.execute(f"SELECT 1 FROM steps st JOIN jobs j ON j.id=st.job_id WHERE j.project_id=? AND st.status='running'{only}",
                               (pid, *kinds)).fetchone())


@router.post("/{pid}/script/edit")
def edit_script(pid: str, body: EditIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    v = script.latest(con, pid)
    if not v:
        raise HTTPException(400, "сценарий ещё не написан")
    if _busy(con, pid):
        raise HTTPException(409, "по проекту уже идёт работа")
    worker.enqueue(con, "script_edit", {"instruction": body.instruction, "from": v["n"], "note": edit_note(body.instruction)},
                   project_id=pid, title="Правка сценария")
    request.app.state.worker.wake()
    return _get(con, pid)


class RevertIn(BaseModel):
    n: int = Field(ge=1)


@router.post("/{pid}/script/revert")
def revert(pid: str, body: RevertIn, con: sqlite3.Connection = DB) -> dict[str, Any] | None:
    _get(con, pid)
    got = script.load(con, pid, body.n)
    if not got:
        raise HTTPException(404, "нет такой версии")
    row, secs = got
    n = script.save_version(con, pid, secs, "user", f"Возврат к v{body.n}")
    if row["checks_json"]:
        script.set_checks(con, pid, n, json.loads(row["checks_json"]))
    return script.view(con, pid)


@router.post("/{pid}/script/approve")
def approve(pid: str, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    if not script.latest(con, pid):
        raise HTTPException(400, "сценарий ещё не написан")
    if _busy(con, pid):
        raise HTTPException(409, "по проекту ещё идёт работа")
    con.execute("UPDATE projects SET step=MAX(step,1), status='waiting', current_stage='Сценарий утверждён', updated_at=? WHERE id=?",
                (int(time.time()), pid))
    # дальше само: озвучка и персонажи со сценами одновременно, потом упаковка (chain.py)
    from .. import chain
    chain.start_after_script(con, pid)
    request.app.state.worker.wake()
    return _get(con, pid)


@router.post("/{pid}/retry")
def retry(pid: str, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    j = _latest_job(con, pid)
    if j is None or j["status"] != "failed":
        raise HTTPException(400, "повторять нечего")
    worker.retry(con, j["id"])
    request.app.state.worker.wake()
    return _get(con, pid)


@router.get("/{pid}/plan")
def get_plan(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any] | None:
    from ..plan_job import plan_path
    _get(con, pid)
    p = plan_path(con, pid)
    if not p.exists():
        return None
    plan = json.loads(p.read_text(encoding="utf-8"))
    # пути в plan.json — от папки проекта; экрану нужен путь для /api/files
    full = lambda x: f"projects/{pid}/{x}" if x and not str(x).startswith("projects/") else x  # noqa: E731
    for c in plan.get("characters", []):
        c["portrait"] = full(c.get("portrait"))
    for sc in plan.get("scenes", []):
        sc["image"] = full(sc.get("image"))
    if (plan.get("cover") or {}).get("file"):
        plan["cover"]["file"] = full(plan["cover"]["file"])
    return plan


class DrawIn(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=500)
    only: Literal["all", "cover", "cast", "scenes"] = "all"
    redo_cover: bool = False
    ids: list[int] | None = Field(default=None, max_length=500)  # перерисовать эти сцены
    cast_ids: list[str] | None = Field(default=None, max_length=50)  # перерисовать портреты этих героев


@router.post("/{pid}/draw")
def draw(pid: str, body: DrawIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    from ..plan_job import plan_path
    _get(con, pid)
    if not plan_path(con, pid).exists():
        raise HTTPException(400, "сначала персонажи и сцены")
    if _busy(con, pid):
        raise HTTPException(409, "по проекту уже идёт работа")
    params = {k: v for k, v in body.model_dump().items() if v not in (None, "all", False)}
    title = {"cover": "Обложка", "cast": "Портреты героев", "scenes": "Картинки сцен"}.get(body.only, "Портреты и сцены")
    worker.enqueue(con, "draw", params, project_id=pid, title=title)
    request.app.state.worker.wake()
    return _get(con, pid)


class CharIn(BaseModel):
    look: str | None = Field(default=None, max_length=1000)
    hair: str | None = Field(default=None, max_length=300)
    outfit: str | None = Field(default=None, max_length=300)
    traits: str | None = Field(default=None, max_length=500)
    portrait_prompt: str | None = Field(default=None, max_length=3000)


class SceneIn(BaseModel):
    prompt: str | None = Field(default=None, min_length=10, max_length=3000)
    description: str | None = Field(default=None, max_length=1000)


PLAN_WRITERS = ("plan", "draw", "bgloops")  # задания, которые сами записывают plan.json


def _edit_plan(con: sqlite3.Connection, pid: str, key: str, oid: str | int, patch: dict[str, Any]) -> dict[str, Any]:
    from ..plan_job import plan_path
    _get(con, pid)
    if _busy(con, pid, PLAN_WRITERS):  # задание само пишет plan.json — правка потерялась бы
        raise HTTPException(409, "план сцен сейчас меняется (персонажи, картинки или видео-петли) — правка после этого")
    p = plan_path(con, pid)
    if not p.exists():
        raise HTTPException(404, "плана сцен ещё нет")
    plan = json.loads(p.read_text(encoding="utf-8"))
    item = next((x for x in plan[key] if x["id"] == oid), None)
    if not item:
        raise HTTPException(404, "не найдено")
    item.update({k: v for k, v in patch.items() if v is not None})
    script.write_json(p, plan)
    return plan


@router.patch("/{pid}/plan/characters/{cid}")
def edit_character(pid: str, cid: str, body: CharIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    return _edit_plan(con, pid, "characters", cid, body.model_dump())


@router.patch("/{pid}/plan/scenes/{sid}")
def edit_scene(pid: str, sid: int, body: SceneIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    return _edit_plan(con, pid, "scenes", sid, body.model_dump())


@router.delete("/{pid}")
def delete_project(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Удалить проект: папка — в корзину (<папка данных>/trash), потом записи из базы, история снова «новая»."""
    p = con.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "проект не найден")
    if _busy(con, pid):
        raise HTTPException(409, "по проекту идёт работа — сначала остановите её в «Очереди»")
    folder = Path(p["dir"])
    if folder.exists():  # сначала папка: если файлы заняты, проект остаётся целым
        trash = data_dir() / "trash"
        trash.mkdir(exist_ok=True)
        dst = trash / f"{pid}-{int(time.time())}"
        try:
            try:
                folder.rename(dst)  # переименование не оставляет полупустой папки, если файл занят
            except OSError as e:
                if getattr(e, "winerror", None) != 17 and e.errno != errno.EXDEV:  # не другой диск — значит, заняты
                    raise
                shutil.move(str(folder), str(dst))
        except OSError:
            raise HTTPException(409, "файлы проекта заняты другой программой (открыт ролик, картинка или папка) — закройте их и удалите снова")
    with db.tx(con):
        jids = [r[0] for r in con.execute("SELECT id FROM jobs WHERE project_id=?", (pid,))]
        for j in jids:
            con.execute("DELETE FROM steps WHERE job_id=?", (j,))
        con.execute("DELETE FROM jobs WHERE project_id=?", (pid,))
        con.execute("DELETE FROM script_versions WHERE project_id=?", (pid,))
        con.execute("DELETE FROM projects WHERE id=?", (pid,))
        for sid in json.loads(p["settings_json"] or "{}").get("stories") or [p["story_id"]]:
            con.execute("UPDATE stories SET status='new', updated_at=? WHERE id=? AND status='in_production'", (int(time.time()), sid))
    return {"ok": True}


# ---- озвучка

@router.get("/{pid}/voice")
def get_voice(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Части сценария и их озвучка: файл, длительность, устарела ли (текст изменился после озвучки)."""
    from .. import voice_job
    _get(con, pid)
    got = script.load(con, pid)
    if not got:
        return {"sections": [], "seconds": 0, "ready": 0, "total": 0}
    m = voice_job.manifest(con, pid)
    try:
        tpl = voice_job.template_of(con, pid)
    except worker.Permanent:
        tpl = ""
    out = []
    for s in got[1]:
        v = m["sections"].get(s["id"])
        fresh = bool(v) and v.get("hash") == voice_job.text_hash(tpl, s["text"])
        out.append({"id": s["id"], "title": s["title"], "words": s["words"], "chars": len(s["text"]),
                    "file": f"projects/{pid}/voice/{v['file']}" if v else None, "seconds": v.get("seconds") if v else None,
                    "stale": bool(v) and not fresh, "timings": bool(v and v.get("timings"))})
    return {"sections": out, "seconds": round(sum(x["seconds"] or 0 for x in out), 1),
            "ready": sum(1 for x in out if x["file"] and not x["stale"]), "total": len(out)}


@router.post("/{pid}/voice/price")
def voice_price(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Сколько стоит озвучить то, что ещё не озвучено (бесплатный расчёт Lumean)."""
    from .. import lumean, voice_job
    _get(con, pid)
    try:
        tpl, need, _ = voice_job.todo(con, pid)
    except worker.Permanent as e:
        raise HTTPException(400, str(e))
    if not need:
        return {"lmc": 0, "chars": 0, "parts": 0}
    try:
        lu = lumean.Lumean()
        try:
            pr = [lu.preview(tpl, s["text"]) for s in need]
        finally:
            lu.close()
    except lumean.LumeanError as e:
        raise HTTPException(400, str(e))
    return {"lmc": round(sum(p["lmc"] for p in pr), 4), "chars": sum(p["chars"] for p in pr), "parts": len(need),
            "blocked": any(p["blocked"] for p in pr)}


@router.post("/{pid}/voice")
def start_voice(pid: str, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    if not script.load(con, pid):
        raise HTTPException(400, "сначала сценарий")
    if _busy(con, pid):
        raise HTTPException(409, "по проекту уже идёт работа")
    worker.enqueue(con, "voice", {}, project_id=pid, title="Озвучка")
    request.app.state.worker.wake()
    return _get(con, pid)


# ---- монтаж

@router.get("/{pid}/render")
def get_render(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    f = script.project_dir(con, pid) / "video" / "render.json"
    if not f.exists():
        return {"file": None}
    info = json.loads(f.read_text(encoding="utf-8"))
    return {**info, "file": f"projects/{pid}/{info['file']}", "srt": f"projects/{pid}/{info['srt']}"}


class RenderIn(BaseModel):
    host: str | None = Field(default=None, max_length=40)


@router.post("/{pid}/render")
def start_render(pid: str, body: RenderIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    if _busy(con, pid):
        raise HTTPException(409, "по проекту уже идёт работа")
    worker.enqueue(con, "render", {k: v for k, v in body.model_dump().items() if v}, project_id=pid, title="Монтаж")
    request.app.state.worker.wake()
    return _get(con, pid)


# ---- упаковка: обложки, названия, описание с тайм-кодами

@router.get("/{pid}/pack")
def get_pack(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    f = script.project_dir(con, pid) / "pack" / "pack.json"
    if not f.exists():
        return {"covers": []}
    d = json.loads(f.read_text(encoding="utf-8"))
    tc = "\n".join(f"{t} {name}" for t, name in d.get("timecodes", []))
    return {"titles": d.get("titles", []), "description": d.get("description", ""), "timecodes": tc, "tags": d.get("tags", []),
            "covers": [f"projects/{pid}/{c}" for c in d.get("covers_files", [])]}


class PackReq(BaseModel):
    covers: list[int] | None = None  # какие обложки перерисовать (0..2); пусто — все; без упаковки — сделать всё


@router.post("/{pid}/pack")
def start_pack(pid: str, request: Request, body: PackReq | None = None, con: sqlite3.Connection = DB) -> dict[str, Any]:
    _get(con, pid)
    if not script.load(con, pid):
        raise HTTPException(400, "сначала сценарий")
    if _busy(con, pid):
        raise HTTPException(409, "по проекту уже идёт работа")
    has = (script.project_dir(con, pid) / "pack" / "pack.json").exists()
    redo = sorted({i for i in (body.covers if body and body.covers else [0, 1, 2]) if 0 <= i < 3}) if has else []
    worker.enqueue(con, "pack", {"redo_covers": redo} if redo else {}, project_id=pid,
                   title="Упаковка: перерисовать обложки" if redo else "Упаковка: обложки и описание")
    request.app.state.worker.wake()
    return _get(con, pid)


# ---- папка готового результата (ролик, обложки, описание.txt)

@router.get("/{pid}/export")
def get_export(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    from .. import export
    _get(con, pid)
    return export.contents(con, pid)


@router.post("/{pid}/export/open")
def open_export(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    from .. import export
    _get(con, pid)
    out = export.export(con, pid)
    export.open_folder(out)
    return export.contents(con, pid)


# ---- шаг «Видео»: настройки (как в макете), раскладка для просмотра, музыка

class VideoOpts(BaseModel):
    intro: Literal["0", "greet", "15", "30"] | None = None  # нет / по приветствию (15 и 30 — из старых проектов, = по приветствию)
    corner: Literal["tl", "tr", "bl", "br"] | None = None
    shape: Literal["circle", "round"] | None = None
    size: Literal["s", "m", "l"] | None = None
    subs: Literal["big", "karaoke", "none"] | None = None
    music: str | None = Field(default=None, max_length=300)
    musicVolume: int | None = Field(default=None, ge=2, le=50)
    transitions: bool | None = None
    srt: bool | None = None
    host: str | None = Field(default=None, max_length=40)
    camera: Literal["parallax", "zoom"] | None = None  # движение картинок сцен — настройка проекта
    subFont: Literal["Arial", "Segoe UI", "Impact", "Bahnschrift", "Georgia", "Verdana", "Tahoma", "Trebuchet MS", "Calibri"] | None = None
    subSize: int | None = Field(default=None, ge=30, le=96)
    subColor: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    subHighlight: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    subOutline: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    subOutlineW: int | None = Field(default=None, ge=0, le=10)
    subBox: bool | None = None
    subPos: Literal["bottom", "middle", "top"] | None = None


@router.patch("/{pid}/video")
def set_video(pid: str, body: VideoOpts, con: sqlite3.Connection = DB) -> dict[str, Any]:
    from ..render_job import video_opts
    p = _get(con, pid)
    ps = dict(p["settings"])
    patch = {k: v for k, v in body.model_dump().items() if v is not None and k not in ("host", "camera")}
    if body.camera:
        ps["camera"] = body.camera
    ps["video"] = {**(ps.get("video") or {}), **patch}
    if body.host is not None:
        ps["avatar"] = body.host
    con.execute("UPDATE projects SET settings_json=?, updated_at=? WHERE id=?", (json.dumps(ps, ensure_ascii=False), int(time.time()), pid))
    return {"video": video_opts(ps), "host": ps.get("avatar"), "camera": ps.get("camera") or "parallax"}


@router.get("/{pid}/layout")
def get_layout(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Раскладка ролика для просмотра и ленты: то же, что соберёт монтаж."""
    from ..render_job import host_box, layout, sub_margins
    _get(con, pid)
    try:
        L = layout(con, pid)
    except worker.Permanent as e:
        return {"ready": False, "reason": str(e)}
    base = L["base"]
    rel = lambda p: f"projects/{pid}/{Path(p).resolve().relative_to(base.resolve()).as_posix()}" if p else None  # noqa: E731
    voice = base / "video" / "work" / "voice.m4a"
    stamp = voice.with_suffix(".v2")  # склейка с мягкими стыками (2026-12-14) — прежняя склейка встык пересобирается
    if L["files"] and (not voice.exists() or not stamp.exists()
                       or voice.stat().st_mtime < max((f.stat().st_mtime for f in L["files"]), default=0)):
        voice.parent.mkdir(parents=True, exist_ok=True)
        from ..render_job import voice_filter
        import subprocess
        try:
            vin, vflt = voice_filter(L["files"])  # те же мягкие стыки и паузы, что в монтаже
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *vin, "-filter_complex", vflt, "-map", "[voice]",
                            "-c:a", "aac", "-b:a", "160k", str(voice)], capture_output=True, creationflags=0x08000000, timeout=600)
        except FileNotFoundError:
            raise HTTPException(400, FFMPEG_MISSING)
        except subprocess.TimeoutExpired:
            raise HTTPException(400, "FFmpeg не успел склеить озвучку — попробуйте ещё раз")
        stamp.touch()
    h = L["host"]
    hrel = (lambda x: f"hosts/{h['id']}/{x}" if x else None) if h else (lambda x: None)
    hosts_ok = h is not None
    bx, by, side = host_box(L["vo"])
    checks = [
        [True, "1920×1080, 30 кадров/с"],
        [True, f"Длительность {int(L['total'] // 60)}:{int(L['total'] % 60):02d}"],
        [not L["missing"] or L["bg"] == "video", "Все картинки сцен готовы" if not L["missing"] or L["bg"] == "video" else f"Не готовы сцены: {len(L['missing'])}"],
        [bool(L["cues"]), "Субтитры синхронны с голосом" if L["cues"] else "Нет тайм-кодов слов"],
        [bool(L["tl"]), "Фон на весь рассказ" if L["tl"] else "Нет фона (картинки или петли не готовы)"],
        [hosts_ok and bool(h.get("greeting")), "Приветствие ведущего есть" if hosts_ok and h.get("greeting") else "Без приветствия"],
        [hosts_ok and bool(h.get("farewell")), "Прощание ведущего есть" if hosts_ok and h.get("farewell") else "Без прощания"],
    ]
    return {"ready": True, "total": L["total"], "intro": L["intro"], "hold": L["hold"], "gdur": L["gdur"], "fdur": L["fdur"], "outro": L["outro"],
            "wave": L["wave"], "vend": L["vend"], "camera": L["ps"].get("camera") or "parallax",
            "bg": L["bg"], "video": L["vo"], "box": {"x": bx, "y": by, "side": side},
            "subMargin": sub_margins(L["vo"], bool(L["host"]))[0],
            "items": [{"start": t["start"], "end": t["end"], "image": rel(t["image"]) if t.get("image") else None,
                       "video": rel(t["video"]) if t.get("video") else None} for t in L["tl"]],
            "cues": L["cues"], "words": L["words"], "sections": [{"title": s["title"], "start": s["offset"]} for s in L["sections"]],
            "voice": rel(voice) if voice.exists() else None,
            "host": {"id": h["id"], "name": h.get("name"), "portrait": hrel(h.get("portrait")), "greeting": hrel(h.get("greeting")),
                     "loop": hrel(h.get("loop")), "farewell": hrel(h.get("farewell"))} if h else None,
            "checks": checks}


@router.post("/{pid}/music")
def pick_music(pid: str, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Выбрать свой файл музыки (копируется в проект)."""
    from ._dialogs import ask
    _get(con, pid)
    out = ask("Музыка для ролика", [("Аудио", "*.mp3 *.wav *.m4a *.ogg *.flac")])
    if not out:
        return {"music": None}
    src = Path(out)
    if src.suffix.lower() not in {".mp3", ".wav", ".m4a", ".ogg", ".flac"} or not src.is_file():
        raise HTTPException(400, "это не аудиофайл")
    d = script.project_dir(con, pid) / "bg"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"music{src.suffix.lower()}"
    shutil.copyfile(src, dst)
    return {"music": f"bg/{dst.name}", "name": src.name}
