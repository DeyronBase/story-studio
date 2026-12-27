"""Ресурсы: ведущие, голоса, стили, файлы проектов для картинок на экране."""

from __future__ import annotations

import hmac
import json
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..api import DB, Auth
from ..config import data_dir

router = APIRouter(prefix="/api")
KINDS = {"projects", "hosts", "styles"}
OID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


@router.get("/files/{kind}/{oid}/{rel:path}")
def get_file(kind: str, oid: str, rel: str, t: str, request: Request, thumb: int = 0) -> FileResponse:
    """Файл проекта или ведущего — для <img>/<video>, поэтому токен в параметре t. Только изнутри своей папки."""
    if not hmac.compare_digest(t, request.app.state.token):
        raise HTTPException(401, "нет доступа")
    if kind not in KINDS:
        raise HTTPException(404, "нет такого раздела")
    if not OID_RE.fullmatch(oid):  # «..», «C:» и прочее — не имя папки проекта/ведущего
        raise HTTPException(404, "файла нет")
    root = (data_dir() / kind).resolve()
    base = (root / oid).resolve()
    p = (base / rel).resolve()
    if root not in base.parents or base not in p.parents or not p.is_file():
        raise HTTPException(404, "файла нет")
    w = thumb
    if w and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
        # уменьшенная копия (лента монтажа, списки): 35 картинок по 2752 px на экране тормозят и мигают проигрыватель
        w = max(64, min(1280, w))
        st = p.stat()
        import hashlib  # noqa: PLC0415
        th = data_dir() / "cache" / "thumbs" / f"{hashlib.sha1(f'{p}|{st.st_mtime_ns}|{w}'.encode()).hexdigest()[:20]}.jpg"
        if not th.exists():
            import cv2  # noqa: PLC0415
            import numpy as np  # noqa: PLC0415
            img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise HTTPException(404, "не картинка")
            h = round(img.shape[0] * w / img.shape[1])
            th.parent.mkdir(parents=True, exist_ok=True)
            ok, buf = cv2.imencode(".jpg", cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 86])
            if ok:
                buf.tofile(str(th))
        if th.exists():
            return FileResponse(th, headers={"Cache-Control": "max-age=86400"})
    return FileResponse(p, headers={"Cache-Control": "max-age=3600"})


@router.get("/resources/hosts", dependencies=[Auth])
def hosts() -> list[dict[str, Any]]:
    """Ведущие канала — <папка данных>/hosts/<id>/host.json (создаются в программе: форма → Flow)."""
    from .. import host_job
    out = []
    root = data_dir() / "hosts"
    for f in sorted(root.glob("*/host.json")) if root.exists() else []:
        try:
            h = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        hid = f.parent.name
        rel = lambda x: f"hosts/{hid}/{x}" if x else None  # noqa: E731
        form = h.get("form") or {}
        out.append({"id": hid, "name": h.get("name", hid), "desc": " · ".join(x for x in (form.get("setting"), form.get("outfit")) if x)[:120],
                    "status": h.get("status", "ready"), "note": h.get("note", ""), "variants": [rel(v) for v in h.get("variants", [])],
                    "portrait": rel(h.get("portrait")), "reading": rel(h.get("reading")), "greeting": rel(h.get("greeting")),
                    "loop": rel(h.get("loop")), "farewell": rel(h.get("farewell")), "stale": h.get("stale", []), "form": form,
                    "gen": host_job.gen_of(h),
                    "readingMatch": h.get("reading_match")})
    return out


class HostIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    gender: str = Field(pattern="^(male|female)$")
    age: str = Field(pattern="^(young|adult|middle|senior)$")
    look: str = Field(default="", max_length=600)
    outfit: str = Field(default="", max_length=300)
    setting: str = Field(default="", max_length=300)
    mic: bool = True
    papers: bool = True
    gen: "HostGen | None" = None


def _host_job(con: sqlite3.Connection, request: Request, hid: str, stage: str, title: str) -> None:
    from .. import worker
    worker.enqueue(con, "host", {"hid": hid, "stage": stage}, title=title)
    request.app.state.worker.wake()


@router.post("/hosts", dependencies=[Auth])
def create_host(body: HostIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Новый ведущий: Flow рисует портрет (бесплатно); подошёл — «Подходит», нет — «Другой вариант»."""
    from .. import host_job
    h = host_job.new_host(body.model_dump())
    _host_job(con, request, h["id"], "variants", f"Ведущий «{h['name']}»: варианты")
    return {"id": h["id"]}


class ChooseIn(BaseModel):
    n: int = Field(ge=1, le=4)


@router.post("/hosts/{hid}/choose", dependencies=[Auth])
def choose_host(hid: str, body: ChooseIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Выбран портрет — с него делаются все видео ведущего."""
    from .. import host_job
    try:
        h = host_job.load(hid)
    except OSError:
        raise HTTPException(404, "нет такого ведущего")
    if body.n > len(h["variants"]):
        raise HTTPException(400, "нет такого варианта")
    new = h["variants"][body.n - 1]
    if new != h.get("portrait"):  # портрет сменился — видео помечаются устаревшими
        h["stale"] = [k for k in ("greeting", "loop", "farewell") if h.get(k)]
    h.update(portrait=new, reading=None, status="drawing", note="Flow рисует позу «читает»")
    host_job.save(h)
    _host_job(con, request, hid, "reading", f"Ведущий «{h['name']}»: поза «читает»")  # бесплатно
    return {"ok": True}


class HostGen(BaseModel):
    image: str = Field(pattern="^(nano_banana_3|nano_banana_21|nano_banana_pro|nano_banana_2_lite)$")
    video: str = Field(pattern="^(omni_flash|veo_31_lite)$")  # во Flow из Veo 3.1 сейчас только Lite
    res: str = Field(pattern="^(360p|720p|1080p)$")


HostIn.model_rebuild()


class HostPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    gen: HostGen | None = None


def _host(hid: str) -> dict[str, Any]:
    from .. import host_job
    try:
        return host_job.load(hid)
    except OSError:
        raise HTTPException(404, "нет такого ведущего")


@router.patch("/hosts/{hid}", dependencies=[Auth])
def rename_host(hid: str, body: HostPatch) -> dict[str, Any]:
    from .. import host_job
    h = _host(hid)
    if body.name:
        h["name"] = body.name.strip()
    if body.gen:
        h["gen"] = body.gen.model_dump()
    host_job.save(h)
    return {"ok": True}


def _busy_host(con: sqlite3.Connection, hid: str) -> bool:
    return any(json.loads(r[0] or "{}").get("hid") == hid for r in
               con.execute("SELECT params_json FROM jobs WHERE kind='host' AND status IN ('queued','running')"))


class EditIn(BaseModel):
    instruction: str = Field(min_length=3, max_length=500)


@router.post("/hosts/{hid}/edit", dependencies=[Auth])
def edit_host(hid: str, body: EditIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """«Что изменить» словами: Flow перерисует портрет по образцу; пользователь выберет — прежний или новый."""
    from .. import host_job
    h = _host(hid)
    if not h.get("portrait"):
        raise HTTPException(400, "сначала выберите портрет")
    if _busy_host(con, hid):
        raise HTTPException(409, "с этим ведущим уже идёт работа")
    h.update(status="drawing", note="Flow перерисовывает портрет")
    host_job.save(h)
    from .. import worker
    worker.enqueue(con, "host", {"hid": hid, "stage": "edit", "instruction": body.instruction}, title=f"Ведущий «{h['name']}»: правка")
    request.app.state.worker.wake()
    return {"ok": True}


class StageIn(BaseModel):
    stage: str = Field(pattern="^(reading|portrait_hd|greeting|loop|farewell|all)$")


@router.post("/hosts/{hid}/make", dependencies=[Auth])
def make_host_part(hid: str, body: StageIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Видео ведущего с портрета: приветствие, петля, прощание или все три (тратит кредиты Flow)."""
    from .. import host_job
    h = _host(hid)
    if not h.get("portrait"):
        raise HTTPException(400, "сначала нужен портрет")
    if body.stage not in ("reading",) and not h.get("reading"):
        raise HTTPException(400, "сначала поза «читает»")
    if _busy_host(con, hid):
        raise HTTPException(409, "с этим ведущим уже идёт работа")
    note = {"portrait_hd": "Flow перерисовывает портрет в высоком разрешении", "reading": "Flow рисует позу «читает»", "greeting": "Flow делает видео приветствия", "loop": "Flow делает петлю «читает»",
            "farewell": "Flow делает видео прощания", "all": "Flow делает три видео"}[body.stage]
    h.update(status="drawing", note=note)
    host_job.save(h)
    from .. import worker
    title = {"portrait_hd": "портрет в высоком разрешении", "reading": "поза «читает»", "greeting": "видео приветствия", "loop": "петля «читает»", "farewell": "видео прощания", "all": "три видео"}[body.stage]
    worker.enqueue(con, "host", {"hid": hid, "stage": body.stage}, title=f"Ведущий «{h['name']}»: {title}")
    request.app.state.worker.wake()
    return {"ok": True}


@router.post("/hosts/{hid}/redraw", dependencies=[Auth])
def redraw_host(hid: str, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Другой вариант портрета."""
    from .. import host_job
    try:
        h = host_job.load(hid)
    except OSError:
        raise HTTPException(404, "нет такого ведущего")
    for v in h["variants"]:
        (host_job.host_dir(hid) / v).unlink(missing_ok=True)
    h.update(variants=[], portrait=None, reading=None, status="drawing", note="Flow рисует портрет")
    host_job.save(h)
    _host_job(con, request, hid, "variants", f"Ведущий «{h['name']}»: варианты")
    return {"ok": True}


# ---- голоса Lumean

def ours(t: dict[str, Any]) -> bool:
    """Голос программы: добавлен через Story Studio (имя с PREFIX) или базовый шаблон Lumean языка (имя — код языка)."""
    from ..lumean import PREFIX
    name = (t.get("name") or "").strip()
    return name.startswith(PREFIX.strip()) or (len(name) <= 3 and name.isalpha() and name.isupper())


_info_cache: dict[str, tuple[float, Any]] = {}
INFO_TTL = 600  # ссылка на пример голоса живёт недолго — помним 10 минут


def _voice_infos(lu: Any, ids: list[str]) -> dict[str, Any]:
    """Сведения о голосах из каталога: параллельно (по одному запросу на голос) и с памятью на 10 минут."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    now = time.time()
    need = [i for i in dict.fromkeys(ids) if not (i in _info_cache and now - _info_cache[i][0] < INFO_TTL)]

    def one(vid: str) -> tuple[str, Any]:
        try:
            return vid, lu.voice_info(vid)
        except Exception:  # noqa: BLE001 — нет сведений: голос покажется по имени шаблона
            return vid, None
    if need:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for vid, inf in ex.map(one, need):
                _info_cache[vid] = (now, inf)
    return {i: _info_cache.get(i, (0, None))[1] for i in ids}


@router.get("/voices", dependencies=[Auth])
def my_voices(language: str = "", con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Голоса аккаунта Lumean на языке ролика (по умолчанию — язык канала) и голос по умолчанию."""
    from .. import lumean
    from .system import get_settings
    try:
        lu = lumean.Lumean()
        try:
            code = language if len(language) == 2 or language == "all" else get_settings(con).get("channel_language", "ru")
            # только голоса Story Studio (добавлены через программу) и базовые шаблоны Lumean по языкам («RU», «ES»…);
            # шаблоны других программ в том же аккаунте (например «ASTRA · …») не показываем
            ts = [t for t in lu.templates() if (code == "all" or t["language"] == code) and t["voiceId"] and ours(t)]
            info = _voice_infos(lu, [t["voiceId"] for t in ts])  # имя и пример — из каталога, по ID голоса
        finally:
            lu.close()
    except lumean.LumeanError as e:
        raise HTTPException(400, str(e))
    items = []
    for t in ts:
        i = info.get(t["voiceId"]) or {}
        label = lumean.voice_label(t)
        name = i.get("name") if i.get("name") and (len(label) <= 3 or label.isupper()) else label  # «RU» → настоящее имя голоса
        items.append({"id": t["id"], "name": name, "voiceId": t["voiceId"], "model": t["model"], "preview": i.get("preview", ""),
                      "gender": i.get("gender", ""), "age": i.get("age", ""), "language": t["language"]})
    st = get_settings(con)
    defaults = dict(st.get("voice_defaults") or {})  # один источник; прежний voice_template перенесён туда при запуске
    fav = list(st.get("voice_favorites") or [])
    items.sort(key=lambda v: (v["id"] not in fav,))  # избранные — первыми, остальной порядок как был
    for v in items:
        v["favorite"] = v["id"] in fav
    return {"default": defaults.get(code, "") if code != "all" else "", "defaults": defaults, "favorites": fav,
            "language": code, "items": items}


@router.get("/voices/catalog", dependencies=[Auth])
def voice_catalog(gender: str = "", age: str = "", search: str = "", page: int = 1, language: str = "", narration: bool = False,
                  con: sqlite3.Connection = DB) -> dict[str, Any]:
    from .. import lumean
    from .system import get_settings
    try:
        lu = lumean.Lumean()
        try:
            return lu.catalog(language or get_settings(con).get("channel_language", "ru"), gender, age, search[:80], page, narration)
        finally:
            lu.close()
    except lumean.LumeanError as e:
        raise HTTPException(400, str(e))


@router.get("/voices/lookup/{voice_id}", dependencies=[Auth])
def voice_lookup(voice_id: str) -> dict[str, Any]:
    """Голос по его ID ElevenLabs — и тот, что уже убран из общего каталога (его ещё можно подключить)."""
    from .. import lumean
    vid = voice_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9]{10,40}", vid):
        raise HTTPException(400, "ID голоса — 20 латинских букв и цифр, например Ntd0iVwICtUtA6Fvx27M")
    try:
        lu = lumean.Lumean()
        try:
            i = lu.voice_info(vid)
        finally:
            lu.close()
    except lumean.LumeanError as e:
        raise HTTPException(400, str(e))
    if not i:
        raise HTTPException(404, "голос с таким ID не найден")
    return {"voiceId": vid, "name": i["name"], "preview": i.get("preview", ""), "gender": i.get("gender", ""), "age": i.get("age", ""),
            "description": "", "accent": "", "native": True, "top": False, "usageYear": 0, "added": 0, "useCase": ""}


@router.get("/voices/preview/{voice_id}", dependencies=[Auth])
def voice_preview(voice_id: str) -> dict[str, Any]:
    """Свежая ссылка на пример голоса: подписанные ссылки каталога живут недолго."""
    from .. import lumean
    try:
        lu = lumean.Lumean()
        try:
            i = lu.voice_info(voice_id)
        finally:
            lu.close()
    except lumean.LumeanError as e:
        raise HTTPException(400, str(e))
    if not i or not i.get("preview"):
        raise HTTPException(404, "у голоса нет примера")
    return {"url": i["preview"]}


class VoiceIn(BaseModel):
    voiceId: str = Field(pattern=r"^[A-Za-z0-9]{20}$")
    name: str = Field(min_length=1, max_length=120)
    language: str = Field(default="", pattern=r"^(|[a-z]{2})$")


@router.post("/voices", dependencies=[Auth])
def add_voice(body: VoiceIn, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Добавить голос из каталога в аккаунт Lumean; первый добавленный становится голосом по умолчанию."""
    from .. import db as dbm
    from .. import lumean
    try:
        lu = lumean.Lumean()
        try:
            from .system import get_settings
            t = lu.add_voice(body.voiceId, body.name, body.language or get_settings(con).get("channel_language", "ru"))
        finally:
            lu.close()
    except lumean.LumeanError as e:
        raise HTTPException(400, str(e))
    code = t.get("language") or dbm.get_setting(con, "channel_language", "ru")
    vd = dict(dbm.get_setting(con, "voice_defaults", {}) or {})
    if not vd.get(code):  # первый голос языка — основной для него
        vd[code] = t["id"]
        dbm.set_setting(con, "voice_defaults", vd)
    if code == dbm.get_setting(con, "channel_language", "ru") and not dbm.get_setting(con, "voice_template", ""):
        dbm.set_setting(con, "voice_template", t["id"])
    return {"id": t["id"], "name": lumean.voice_label(t)}


# ---- образцы стилей

@router.get("/resources/styles", dependencies=[Auth])
def styles() -> list[dict[str, Any]]:
    """Стили картинок: встроенные и свои, с образцом (одна и та же сцена в каждом стиле), если уже нарисован."""
    from ..prompts import STYLE_NAMES, STYLES, custom_styles
    from ..style_job import sample_file
    items = [{"id": k, "name": STYLE_NAMES[k][0], "desc": STYLE_NAMES[k][1], "prompt": STYLES[k], "custom": False} for k in STYLES]
    items += [{"id": c["id"], "name": c["name"], "desc": c.get("desc", ""), "prompt": c.get("prompt", ""), "custom": True} for c in custom_styles()]
    for it in items:
        f = sample_file(it["id"])
        it["image"] = f"styles/samples/{f.name}" if f else None
    return items


class StyleIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    desc: str = Field(min_length=5, max_length=400)  # то, что уходит во Flow: как выглядят картинки


def _save_custom(items: list[dict[str, Any]]) -> None:
    d = data_dir() / "styles"
    d.mkdir(parents=True, exist_ok=True)
    (d / "custom.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


@router.post("/styles", dependencies=[Auth])
def add_style(body: StyleIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Свой стиль: описание словами — оно же уходит во Flow; образец рисуется сразу."""
    import secrets as pysecrets
    from ..prompts import custom_styles
    items = custom_styles()
    sid = "s_" + pysecrets.token_hex(3)
    items.append({"id": sid, "name": body.name.strip(), "desc": body.desc.strip(), "prompt": body.desc.strip()})
    _save_custom(items)
    draw_styles(request, con)
    return {"id": sid}


@router.patch("/styles/{sid}", dependencies=[Auth])
def edit_style(sid: str, body: StyleIn, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Изменить свой стиль; если поменялось описание — образец рисуется заново."""
    from ..prompts import custom_styles
    from ..style_job import sample_file
    items = custom_styles()
    c = next((x for x in items if x["id"] == sid), None)
    if not c:
        raise HTTPException(404, "встроенные стили не меняются — создайте свой на их основе")
    changed = c.get("prompt") != body.desc.strip()
    c.update(name=body.name.strip(), desc=body.desc.strip(), prompt=body.desc.strip())
    _save_custom(items)
    if changed:
        f = sample_file(sid)
        if f:
            f.unlink(missing_ok=True)
        draw_styles(request, con)
    return {"ok": True}


@router.post("/styles/{sid}/redraw", dependencies=[Auth])
def redraw_style(sid: str, request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    """Нарисовать образец стиля заново."""
    from ..prompts import all_styles
    from ..style_job import sample_file
    if sid not in all_styles():
        raise HTTPException(404, "нет такого стиля")
    f = sample_file(sid)
    if f:
        f.unlink(missing_ok=True)
    draw_styles(request, con)
    return {"ok": True}


@router.delete("/styles/{sid}", dependencies=[Auth])
def delete_style(sid: str) -> dict[str, Any]:
    from ..prompts import custom_styles
    from ..style_job import sample_file
    items = custom_styles()
    if not any(c["id"] == sid for c in items):
        raise HTTPException(404, "нет такого своего стиля")
    _save_custom([c for c in items if c["id"] != sid])
    f = sample_file(sid)
    if f:
        f.unlink(missing_ok=True)
    return {"ok": True}


@router.post("/resources/styles/draw", dependencies=[Auth])
def draw_styles(request: Request, con: sqlite3.Connection = DB) -> dict[str, Any]:
    from .. import worker
    running = con.execute("SELECT id FROM jobs WHERE kind='styles' AND status IN ('queued','running')").fetchone()
    if running:
        return worker.job_view(con, running[0])
    jid = worker.enqueue(con, "styles", {}, title="Образцы стилей")
    request.app.state.worker.wake()
    return worker.job_view(con, jid)


@router.delete("/hosts/{hid}", dependencies=[Auth])
def delete_host(hid: str) -> dict[str, Any]:
    """Удалить ведущего вместе с его картинками и роликами (папка <папка данных>/hosts/<id>)."""
    import shutil

    from .. import host_job
    d = host_job.host_dir(hid)
    if not (d / "host.json").exists() or d.parent != host_job.host_dir("x").parent:
        raise HTTPException(404, "нет такого ведущего")
    shutil.rmtree(d)
    return {"ok": True}


@router.get("/resources/previews", dependencies=[Auth])
def get_previews() -> dict[str, Any]:
    """Примеры для «Оформления»: движение камеры и режимы фона (делаются один раз, локально)."""
    from .. import previews
    return previews.ensure()
