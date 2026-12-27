"""Монтаж ролика через FFmpeg: озвучка Lumean + картинки сцен + ведущий + субтитры (+ музыка).

Раскладка (решения пользователя 2026-12-10/11, настройки — как в утверждённом макете шага «Видео»):
  вступление ведущего на весь экран: нет («0») или приветствие (любое другое значение, в т. ч. старые «15»/«30») —
  ровно пока диктор приветствует (портрет → «читает»), не дольше INTRO_MAX;
  дальше — сцены по частям озвучки (параллакс или наезд), ведущий-петля в углу: угол tl/tr/bl/br, круг или скруглённый,
  размер S/M/L; в конце, если есть прощание, кадр ведущего раскрывается на весь экран.
Склейки сцен — только на концах предложений (cues Lumean). Субтитры: крупные / караоке (слово подсвечивается по
тайм-кодам Lumean) / без них; .srt — отдельным файлом. Переходы между сценами — растворение (можно выключить).
Музыка — свой файл под голосом, тихо.
Расчёт раскладки — layout(): им же пользуется черновой просмотр в программе (то, что видно, то и соберётся).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from . import parallax, script, worker
from .procs import NO_WINDOW, probe_duration
from .script_job import project_settings, set_project
from .textclean import strip_stress

log = logging.getLogger("storystudio.render")
FPS = 30
W, H = 1920, 1080
MIN_SCENE = 4.0       # короче сцена не бывает — склейки не скачут
XFADE = 0.5           # растворение между сценами
SHRINK = 1.2          # ведущий сжимается в угол / раскрывается на весь экран
SIZES = {"s": 24, "m": 32, "l": 42}  # высота ведущего в углу, % высоты кадра (как в макете)

# настройки шага «Видео» (как в макете) — значения по умолчанию
VIDEO_DEFAULTS: dict[str, Any] = {"intro": "greet", "corner": "br", "shape": "circle", "size": "m", "subs": "big",
                                  "music": "", "musicVolume": 12, "transitions": True, "srt": True,
                                  # субтитры: шрифт, размер (px при 1080p), цвета, обводка, подложка, место
                                  "subFont": "Arial", "subSize": 56, "subColor": "#FFFFFF", "subHighlight": "#FFD84A",
                                  "subOutline": "#000000", "subOutlineW": 4, "subBox": False, "subPos": "bottom"}
SUB_FONTS = ["Arial", "Segoe UI", "Impact", "Bahnschrift", "Georgia", "Verdana", "Tahoma", "Trebuchet MS", "Calibri"]


def _ass_color(hexc: str, alpha: int = 0) -> str:
    h = (hexc or "#FFFFFF").lstrip("#")
    h = h if len(h) == 6 else "FFFFFF"
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def sub_margins(vo: dict[str, Any], host: bool) -> tuple[int, int]:
    """Поля субтитров (слева/справа = поровну, текст остаётся по центру): если ведущий в углу на той же высоте,
    что и субтитры, строка сужается и не заходит под него."""
    base = 120
    if not host:
        return base, base
    bx, by, side = host_box(vo)
    pos = vo.get("subPos", "bottom")
    host_bottom = vo.get("corner", "br").startswith("b")
    if (pos == "bottom" and host_bottom) or (pos == "top" and not host_bottom):
        m = side + round(W * 0.025) + 36
        return m, m
    return base, base


def video_opts(ps: dict[str, Any]) -> dict[str, Any]:
    return {**VIDEO_DEFAULTS, **(ps.get("video") or {})}


INTRO_MAX = 15.0  # вступление на весь экран — не дольше (пользователь: 10–12 с хватает, 15 — потолок)


def _norm(x: str) -> str:
    """Слово/текст для сравнения с таймингами озвучки: только буквы и цифры, без регистра (знак ударения тоже уходит)."""
    return re.sub(r"[^\w]", "", x.lower())


def greeting_end(hook_text: str, words: list[dict[str, Any]], cues: list[dict[str, Any]]) -> float:
    """Когда диктор договорил приветствие: конец первого абзаца вступления по таймингам слов озвучки.
    hook_text — текст, который реально прочитал голос (вычитка: числа прописью…), иначе буквы разъедутся с таймингами.
    Длиннее INTRO_MAX — конец последней фразы, которая успевает до потолка."""
    para = hook_text.strip().split("\n\n")[0] if hook_text.strip() else ""
    target, acc, end = len(_norm(para)), 0, 0.0
    for w in words:
        acc += len(_norm(w["word"]))
        end = float(w["end"])
        if target and acc >= target:
            break
    if not target or not words:
        end = next((c["end"] for c in cues if c["end"] >= 8.0), INTRO_MAX)
    if end > INTRO_MAX:
        fits = [c["end"] for c in cues if c["end"] <= INTRO_MAX]
        end = fits[-1] if fits else INTRO_MAX
    return round(end + 0.15, 3)  # маленькая пауза после последнего слова


FAREWELL_MAX = 25.0  # прощание на весь экран — не дольше


def _last_phrase(words: list[dict[str, Any]], text: str, n: int = 3) -> float | None:
    """Начало последнего места в озвучке, где подряд звучат первые n слов text; None — не нашлось."""
    key = [k for k in (_norm(x) for x in text.split()[:n]) if k]
    if not key:
        return None
    ws = [_norm(w["word"]) for w in words]
    for i in range(len(ws) - len(key), -1, -1):
        if ws[i:i + len(key)] == key:
            return float(words[i]["start"])
    return None


def farewell_start(sections_text: list[str], thanks: str, words: list[dict[str, Any]], cues: list[dict[str, Any]],
                   vend: float) -> float:
    """Когда диктор начинает прощаться: начало абзаца с благодарностью («Спасибо, что дослушали…») в последней части
    сценария, иначе — последнего абзаца. sections_text — текст, который прочитал голос. Начало абзаца ищется по его
    первым словам в таймингах озвучки (последнее совпадение); не нашлось — по счёту букв. Дольше FAREWELL_MAX — с начала
    фразы, которая успевает."""
    if not sections_text or not words:
        return vend
    paras = [x for x in sections_text[-1].strip().split("\n\n") if x.strip()]
    if not paras:
        return vend
    key = _norm(" ".join(thanks.split()[:2]))
    idx = next((i for i, x in enumerate(paras) if key and _norm(x).startswith(key)), len(paras) - 1)
    start = _last_phrase(words, paras[idx])
    if start is None:
        before = "".join(_norm(x) for x in sections_text[:-1]) + "".join(_norm(x) for x in paras[:idx])
        target, acc, start = len(before), 0, vend
        for w in words:
            if acc >= target:
                start = float(w["start"])
                break
            acc += len(_norm(w["word"]))
    if vend - start > FAREWELL_MAX:
        later = [c["start"] for c in cues if c["start"] >= vend - FAREWELL_MAX]
        start = later[0] if later else vend - FAREWELL_MAX
    return round(max(0.0, start - 0.1), 3)


def clip_key(t: dict[str, Any], dur: float, camera: str, move: str, encoder: str = "") -> str:
    """Отпечаток клипа сцены: картинка/видео (и их время изменения), длина, камера, движение, версия параллакса и
    кодировщик (клипы видеокарты и процессора склеиваются без перекодирования — параметры потока должны совпадать)."""
    srcf = Path(t.get("video") or t["image"])
    return json.dumps({"src": str(srcf), "mt": srcf.stat().st_mtime if srcf.exists() else 0, "dur": round(dur, 3),
                       "cam": "video" if t.get("video") else camera,
                       "move": "" if t.get("video") else move,
                       "v": parallax.VERSION, "fmt": [W, H, FPS], "enc": encoder}, sort_keys=True)


def host_box(vo: dict[str, Any]) -> tuple[int, int, int]:
    """Место ведущего в углу: (x, y, сторона квадрата) в кадре 1920×1080."""
    side = round(H * SIZES.get(vo.get("size", "m"), 32) / 100) // 2 * 2
    mx, my = round(W * 0.025), round(H * 0.04)
    corner = vo.get("corner", "br")
    x = mx if corner.endswith("l") else W - mx - side
    y = my if corner.startswith("t") else H - my - side
    return x, y, side


_ctx: worker.StepCtx | None = None  # текущее задание монтажа — чтобы «Отмена» сразу останавливала FFmpeg
_cancel = threading.Event()         # «Отмена»: поднимает главный поток монтажа, проверяют все потоки сцен
_main: threading.Thread | None = None


def _stopped() -> bool:
    if _cancel.is_set():
        return True
    if _ctx is not None and threading.current_thread() is _main and _ctx.cancelled():  # база — только из главного потока
        _cancel.set()
        return True
    return False


class _EncoderFailed(worker.Transient):
    """FFmpeg упал, кодируя видеокартой: монтаж один раз повторяется на процессоре."""


def _run(args: list[str], what: str, cwd: Path | None = None) -> None:
    p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], cwd=cwd, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    err = b""
    while True:
        try:
            _, err = p.communicate(timeout=2)
            break
        except subprocess.TimeoutExpired:
            if _stopped():
                p.kill()
                p.communicate()
                raise worker.Transient("остановлено") from None
    if p.returncode != 0:
        msg = f"FFmpeg ({what}): {err.decode('utf-8', 'replace').strip()[-400:]}"
        raise (_EncoderFailed if _GPU_CODECS & set(args) else worker.Transient)(msg)


_durations: dict[tuple[str, float], float] = {}


def _probe(path: Path) -> float:
    """Длина файла в секундах; запоминается, пока файл не изменился (ffprobe на Windows ≈0,3 с на вызов)."""
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return 0.0
    if key in _durations:
        return _durations[key]
    v = probe_duration(path)
    _durations[key] = v
    return v


# кодировщики видеокарт: NVIDIA, Intel, AMD — какой есть; иначе процессор (x264)
GPU_ENCODERS = {
    "nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "0"],
    "qsv": ["-c:v", "h264_qsv", "-preset", "faster", "-global_quality", "22"],
    "amf": ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"],
}
CPU_ENCODER = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
_GPU_CODECS = {a[1] for a in GPU_ENCODERS.values()}
_enc_cache: dict[str, str | None] = {}
_enc_lock = threading.Lock()  # проверку делает один поток; остальные ждут её результата, а не видят «нет видеокарты»


def gpu_encoder() -> str | None:
    """Какой кодировщик видеокарты работает на этом компьютере (проверка коротким кодированием с теми же настройками,
    что у монтажа), None — никакой."""
    with _enc_lock:
        if "gpu" not in _enc_cache:
            found = None
            for name, args in GPU_ENCODERS.items():
                try:
                    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "nullsrc=s=256x256:d=0.1",
                                        "-pix_fmt", "yuv420p", *args, "-f", "null", "-"],
                                       capture_output=True, timeout=30, creationflags=NO_WINDOW)
                except (OSError, subprocess.SubprocessError):
                    continue
                if r.returncode == 0:
                    found = name
                    break
            _enc_cache["gpu"] = found
        return _enc_cache["gpu"]


def encoder_name(enc: list[str]) -> str:
    return enc[enc.index("-c:v") + 1] if "-c:v" in enc else ""


def _encoder(device: str = "auto") -> list[str]:
    """Рендер (Настройки → Рендер): auto — видеокарта, если есть; gpu — видеокарта; cpu — процессор."""
    g = gpu_encoder() if device in ("auto", "gpu") else None
    return GPU_ENCODERS[g] if g else CPU_ENCODER


def free_ram_gb() -> float:
    """Свободная память, ГБ (Windows — GlobalMemoryStatusEx; иначе — оценка 8)."""
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullAvailPhys / 1024 ** 3
    except Exception:  # noqa: BLE001
        return 8.0


SCENE_RAM_GB = 1.0  # одна сцена параллакса в работе: кадр, глубина, слои и карты сдвига в 1080p


def scene_workers(setting: int, gpu: bool) -> int:
    """Сколько сцен рендерить одновременно. Настройка > 0 — как задано; иначе программа подстраивается под компьютер:
    по ядрам процессора (параллакс считается на процессоре) и свободной памяти; видеокарта держит до 4 потоков
    кодирования, без неё x264 сам занимает ядра — сцен меньше."""
    if setting and setting > 0:
        return max(1, min(8, int(setting)))
    cores = os.cpu_count() or 4
    by_cores = cores // 3 if gpu else cores // 4
    by_ram = int(max(0.0, free_ram_gb() - 2.0) / SCENE_RAM_GB)  # 2 ГБ — запас системе и остальной программе
    return max(1, min(4, by_cores, by_ram))


def render_profile(con) -> dict[str, Any]:
    """Как будет рендериться на этом компьютере — для «Настроек» и монтажа."""
    dev = str(db_get(con, "render_device", "auto"))
    g = gpu_encoder() if dev in ("auto", "gpu") else None
    names = {"nvenc": "NVIDIA NVENC", "qsv": "Intel Quick Sync", "amf": "AMD AMF"}
    return {"device": dev, "encoder": names.get(g or "", "процессор (x264)"), "gpu": bool(g), "gpuAvailable": bool(gpu_encoder()),
            "cores": os.cpu_count() or 0, "freeRamGb": round(free_ram_gb(), 1),
            "workers": scene_workers(int(db_get(con, "render_threads", 0) or 0), bool(g))}


def db_get(con, key: str, default: Any) -> Any:
    from . import db as dbm
    return dbm.get_setting(con, key, default)


# ---- раскладка по времени (чистые функции — проверяются тестами)

def timeline(sections: list[dict[str, Any]], scenes: list[dict[str, Any]], start: float) -> list[dict[str, Any]]:
    """sections: [{title, offset, seconds, cue_ends: [глобальное время концов предложений]}] в порядке ролика;
    scenes: сцены плана с картинкой ({section, image}). Возвращает [{image, start, end}] без пропусков от start до конца озвучки."""
    out: list[dict[str, Any]] = []
    total = sections[-1]["offset"] + sections[-1]["seconds"] if sections else 0.0
    for sec in sections:
        s0, s1 = sec["offset"], sec["offset"] + sec["seconds"]
        if s1 <= start:
            continue
        s0 = max(s0, start)
        imgs = [sc["image"] for sc in scenes if sc.get("section") == sec["title"] and sc.get("image")]
        if not imgs:  # у части нет картинок — продолжается предыдущая
            if out:
                out[-1]["end"] = s1
            continue
        n = max(1, min(len(imgs), int((s1 - s0) // MIN_SCENE)))
        imgs = imgs[:n]
        cuts, prev = [], s0
        ends = [e for e in sec["cue_ends"] if s0 < e < s1]
        for k in range(1, n):
            ideal = s0 + (s1 - s0) * k / n
            cand = [e for e in ends if e >= prev + MIN_SCENE and e <= s1 - MIN_SCENE * (n - k)]
            cut = min(cand, key=lambda e: abs(e - ideal)) if cand else ideal
            cuts.append(cut)
            prev = cut
        bounds = [s0, *cuts, s1]
        for img, a, b in zip(imgs, bounds, bounds[1:], strict=False):
            out.append({"image": img, "start": round(a, 3), "end": round(b, 3), "section": sec["title"]})
    if out:
        out[0]["start"] = start
        out[-1]["end"] = total
        for a, b in zip(out, out[1:], strict=False):  # без щелей
            a["end"] = b["start"]
    return out


def loop_parts(sections: list[dict[str, Any]], vids: list[str], start: float, end: float) -> list[dict[str, Any]]:
    """Режим «только видео-петли»: рассказ делится на len(vids) частей, границы — на стыках частей озвучки, ближайших
    к равным долям (смена фона не посреди фразы)."""
    n = len(vids)
    bounds = sorted({s["offset"] for s in sections if start < s["offset"] < end})
    cuts, prev = [], start
    for k in range(1, n):
        ideal = start + (end - start) * k / n
        cand = [b for b in bounds if b > prev + MIN_SCENE and b < end - MIN_SCENE]
        cut = min(cand, key=lambda b: abs(b - ideal)) if cand else ideal
        cuts.append(cut)
        prev = cut
    edges = [start, *cuts, end]
    return [{"image": "", "video": v, "start": a, "end": b} for v, a, b in zip(vids, edges, edges[1:], strict=False) if b > a]


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def build_srt(cues: list[dict[str, Any]]) -> str:
    return "\n".join(f"{i}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n{c['text'].strip()}\n" for i, c in enumerate(cues, 1))


def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_text(text: str) -> str:
    """Текст для строки Dialogue: «{», «}» — буквально (иначе libass примет их за теги), обратная косая черта — похожий
    знак «＼» (иначе «\\N», «\\h» в тексте станут переносом и пробелом)."""
    return text.replace("\\", "\uff3c").replace("{", "\\{").replace("}", "\\}")


def build_ass(cues: list[dict[str, Any]], words: list[dict[str, Any]], karaoke: bool, vo: dict[str, Any] | None = None,
              host: bool = False, full: list[tuple[float, float]] | None = None) -> str:
    """Субтитры ASS по настройкам: шрифт, размер, цвет, обводка, подложка, место; караоке — слово заливается цветом
    подсветки ровно когда его произносят. Поля не дают строке зайти под ведущего в углу."""
    vo = {**VIDEO_DEFAULTS, **(vo or {})}
    font = vo["subFont"] if vo["subFont"] in SUB_FONTS else "Arial"
    size = max(30, min(96, int(vo["subSize"])))
    ow = max(0, min(10, int(vo["subOutlineW"])))
    box = bool(vo["subBox"])
    # караоке: \\kf заливает SecondaryColour → PrimaryColour, поэтому Primary = подсветка, Secondary = основной цвет
    prim = _ass_color(vo["subHighlight"] if karaoke else vo["subColor"])
    sec = _ass_color(vo["subColor"])
    outl = _ass_color(vo["subOutline"], 0x40 if box else 0)
    back = _ass_color(vo["subOutline"], 0x50 if box else 0x64)
    align = {"bottom": 2, "middle": 5, "top": 8}.get(vo["subPos"], 2)
    ml, mr = sub_margins(vo, host)
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Main,{font},{size},{prim},{sec},{outl},{back},"
            f"-1,0,0,0,100,100,0,0,{3 if box else 1},{max(8, ow * 3) if box else ow},{0 if box else 2},{align},{ml},{mr},70,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = []
    for c in cues:
        text = ass_text(c["text"].strip().replace("\n", " "))
        if karaoke:
            ws = [w for w in words if w["start"] >= c["start"] - 0.05 and w["end"] <= c["end"] + 0.05]
            if ws:
                parts, t = [], c["start"]
                for w in ws:
                    if w["start"] > t:
                        parts.append(f"{{\\k{int(round((w['start'] - t) * 100))}}}")
                    parts.append(f"{{\\kf{max(1, int(round((w['end'] - w['start']) * 100)))}}}{ass_text(w['word'])} ")
                    t = w["end"]
                text = "".join(parts).strip()
        mid = (c["start"] + c["end"]) / 2
        wide = any(a <= mid < b for a, b in full or [])  # ведущий на весь экран — строке не нужно обходить угол
        m = "120,120" if wide else "0,0"
        lines.append(f"Dialogue: 0,{_ass_time(c['start'])},{_ass_time(c['end'])},Main,,{m},0,,{text}")
    return head + "\n".join(lines) + "\n"


# ---- данные проекта

# Озвучка заказывается частями — на стыках был слышен «шов» (пользователь 2026-12-14): часть начиналась сразу с громкого
# слова, встык с концом предыдущей. Теперь у каждой части мягкий вход и затухание, между частями — короткая пауза-вдох,
# громкость частей подтянута к общей. Паузы учтены во времени частей (субтитры, сцены, ведущий, тайм-коды — от _voice).
VOICE_GAP = 0.35      # с — пауза между частями
FADE_IN, FADE_OUT = 0.06, 0.15
_loudness: dict[tuple[str, float], float] = {}


def _lufs(path: Path) -> float | None:
    """Громкость части (LUFS), запоминается, пока файл не изменился."""
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return None
    if key not in _loudness:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=300)
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr or "")
        if not m:
            return None
        _loudness[key] = float(m[-1])
    return _loudness[key]


def voice_filter(files: list[Path], total: float | None = None) -> tuple[list[str], str]:
    """Входы и фильтр FFmpeg: части озвучки с мягкими стыками, паузой между ними и ровной громкостью."""
    levels = [_lufs(f) for f in files]
    known = sorted(x for x in levels if x is not None)
    target = known[len(known) // 2] if known else None
    args: list[str] = []
    chain = []
    for i, f in enumerate(files):
        args += ["-i", str(f)]
        dur = _probe(f)
        gain = max(-6.0, min(6.0, target - levels[i])) if target is not None and levels[i] is not None else 0.0
        parts = ["aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=mono", f"volume={gain:.2f}dB", f"afade=t=in:d={FADE_IN}"]
        if dur > FADE_OUT * 2:
            parts.append(f"afade=t=out:st={dur - FADE_OUT:.3f}:d={FADE_OUT}")
        if i < len(files) - 1:
            parts.append(f"apad=pad_dur={VOICE_GAP}")
        chain.append(f"[{i}:a]{','.join(parts)}[v{i}]")
    tail = f",apad=whole_dur={total:.3f}" if total else ""
    flt = ";".join(chain) + ";" + "".join(f"[v{i}]" for i in range(len(files))) + f"concat=n={len(files)}:v=0:a=1{tail}[voice]"
    return args, flt


def _voice(con, pid: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Path], list[dict[str, Any]]]:
    from .voice_job import manifest, voice_dir
    got = script.load(con, pid)
    if not got:
        raise worker.Permanent("нет сценария")
    m, d = manifest(con, pid)["sections"], voice_dir(con, pid)
    sections, cues, files, words, offset = [], [], [], [], 0.0
    for s in got[1]:
        v = m.get(s["id"])
        if not (v and (d / v["file"]).exists()):
            raise worker.Permanent(f"часть «{s['title']}» не озвучена — сначала шаг «Озвучка»")
        f = d / v["file"]
        secs = _probe(f) or float(v.get("seconds") or 0)
        tim = {}
        if v.get("timings") and (d / v["timings"]).exists():
            tim = json.loads((d / v["timings"]).read_text(encoding="utf-8"))
        # знаки ударения ставит вычитка для голоса — в субтитрах их не показываем
        sec_cues = [{"start": offset + c["start"], "end": offset + c["end"], "text": strip_stress(c["text"])} for c in tim.get("cues") or []]
        words += [{"start": offset + w["start"], "end": offset + w["end"], "word": strip_stress(w["word"])} for w in tim.get("words") or []]
        cues += sec_cues
        sections.append({"title": s["title"], "offset": offset, "seconds": secs, "cue_ends": [c["end"] for c in sec_cues]})
        files.append(f)
        offset += secs + VOICE_GAP  # пауза между частями (после последней не нужна — она не входит в длину)
    if sections:
        offset -= VOICE_GAP
    return sections, cues, files, words


def _spoken(con, pid: str) -> list[str]:
    """Текст каждой части, который реально прочитал голос: вычитка под озвучку (voice/speech.json, по хэшу части из
    описи озвучки) — числа и сокращения прописью; нет вычитки — текст сценария. Тайминги слов Lumean — по нему."""
    from .voice_job import manifest, voice_dir
    got = script.load(con, pid)
    if not got:
        return []
    m = manifest(con, pid)["sections"]
    try:
        speech = json.loads((voice_dir(con, pid) / "speech.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        speech = {}
    return [str(speech.get((m.get(s["id"]) or {}).get("hash") or "") or s["text"]) for s in got[1]]


def _host(con, pid: str, params: dict[str, Any]) -> dict[str, Any] | None:
    from . import host_job
    hid = params.get("host") or project_settings(con, pid).get("avatar")
    if not hid or hid == "none":
        return None
    try:
        h = host_job.load(hid)
    except OSError:
        return None
    d = host_job.host_dir(hid)
    ok = h.get("portrait") and h.get("loop") and (d / h["portrait"]).exists() and (d / h["loop"]).exists()
    return {"dir": d, **h} if ok else None


def layout(con, pid: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Раскладка ролика по времени: вступление, сцены/петли, прощание, ведущий, субтитры. Общая для монтажа и просмотра."""
    params = params or {}
    base = script.project_dir(con, pid)
    sections, cues, files, words = _voice(con, pid)
    total = sections[-1]["offset"] + sections[-1]["seconds"]
    plan = json.loads((base / "plan.json").read_text(encoding="utf-8")) if (base / "plan.json").exists() else {}
    ps = project_settings(con, pid)
    vo = {**video_opts(ps), **(params.get("video") or {})}
    bg = str(ps.get("background") or "images")
    own = base / str(ps.get("bgFile") or "")
    scenes = [sc for sc in plan.get("scenes", []) if sc.get("image") and (base / sc["image"]).exists()]
    missing = [sc for sc in plan.get("scenes", []) if not (sc.get("image") and (base / sc["image"]).exists())]
    dropped: list[dict[str, Any]] = []
    loops: dict[str, Path] = {}
    bg_loops: list[tuple[str, Path]] = []
    lf = base / "bg" / "loops.json"
    if bg in ("mixed", "loops") and lf.exists():
        by_id = {sc["id"]: sc for sc in scenes}
        order = {b.get("id", i + 1): i for i, b in enumerate(plan.get("backgrounds", []))}
        for x in sorted(json.loads(lf.read_text(encoding="utf-8")), key=lambda x: order.get(x.get("bg"), 99)):
            f = base / "bg" / x["file"]
            if not f.exists():
                continue
            if "bg" in x:
                bg_loops.append((x.get("section", ""), f))
            elif x.get("scene") in by_id:
                loops[str(base / by_id[x["scene"]]["image"])] = f
    host = _host(con, pid, params)  # у ведущего всегда есть портрет и петля (иначе None)
    spoken: list[str] | None = None
    # вступление на весь экран — ровно пока диктор приветствует (первый абзац сценария), потом сразу в угол;
    # потолок INTRO_MAX: длиннее — переход на ближайшей границе фразы. intro: «0» — без вступления, иначе приветствие
    want = str(vo.get("intro") or "0") != "0"
    intro = gdur = 0.0
    if host and want and host.get("greeting") and (host["dir"] / host["greeting"]).exists():
        spoken = _spoken(con, pid)
        intro = greeting_end(spoken[0] if spoken else "", words, cues)
        gdur = min(_probe(host["dir"] / host["greeting"]), intro)  # видео приветствия обрезается по концу слов
    # финал: ведущий раскрывается на весь экран, когда диктор начинает прощаться, и читает прощание; на последних
    # словах поднимает голову, а после них улыбается и машет — ролик продлевается на эти секунды (тишина)
    vend = total
    fdur = 0.0
    outro = wave = total
    fw = host["dir"] / host["farewell"] if host and host.get("farewell") else None
    if fw and fw.exists():
        from .prompts import lang
        from .script_job import project_lang
        texts = spoken if spoken is not None else _spoken(con, pid)
        fs = farewell_start(texts, lang(project_lang(con, pid)[0])["thanks"], words, cues, vend)
        if fs > intro + 30:
            from . import host_job, hostclips
            ft = hostclips.timing(host["dir"], {k: v for k, v in host.items() if k != "dir"},
                                  save=lambda h: host_job.save(h))["farewell"]  # тайминги ЭТОГО ведущего, по его кадрам
            fdur = min(_probe(fw), float(ft["end"]))   # после взмаха — секунда улыбки, дальше видео не нужно
            outro = fs
            wave = max(fs, vend - float(ft["head_up"]))  # голова поднимается на последних словах
            total = max(vend, wave + fdur)
    if bg == "video":
        tl = [{"image": "", "video": str(own), "start": intro, "end": outro}] if own.is_file() else []
    elif bg == "loops":
        pos = {str(base / sc["image"]): i for i, sc in enumerate(scenes)}
        vids = [f for _, f in bg_loops] or [loops[k] for k in sorted(loops, key=lambda x: pos.get(x, 0))]
        tl = loop_parts(sections, [str(v) for v in vids], intro, outro) if vids else []
    else:
        titles = {s["title"] for s in sections}
        dropped = [sc for sc in scenes if sc.get("section") not in titles]  # часть переименовали — сцена ни к чему не привязана
        tl = timeline(sections, [{"section": sc.get("section"), "image": str(base / sc["image"])} for sc in scenes], intro)
        for t in tl:
            if t["image"] in loops:
                t["video"] = str(loops[t["image"]])
        free = [t for t in tl if not t.get("video")]
        for sec, f in bg_loops:  # фон-петля встаёт на место первой сцены своей части истории
            slot = next((t for t in free if t.get("section") == sec), None) or (free[len(free) // 2] if free else None)
            if slot:
                slot["video"] = str(f)
                free.remove(slot)
    if fdur and bg != "video" and tl:
        tl = [t for t in tl if t["start"] < outro - MIN_SCENE] or tl[:1]
        tl[-1]["end"] = outro
    by_image = {str(base / sc["image"]): sc for sc in scenes}
    moves = parallax.moves([by_image.get(t["image"], {}) for t in tl])  # движение камеры каждой сцены, соседние разные
    return {"moves": moves, "base": base, "plan": plan, "ps": ps, "vo": vo, "bg": bg, "own": own, "sections": sections, "cues": cues, "words": words,
            "files": files, "total": total, "vend": vend, "wave": wave, "host": host, "intro": intro,
            "hold": 0.0,  # стоп-кадра портрета больше нет; поле читает черновой просмотр (routes/projects → VideoStep)
            "gdur": gdur, "fdur": fdur, "fw": fw,
            "outro": outro, "tl": tl, "scenes": scenes, "missing": missing, "by_image": by_image, "bg_loops": bg_loops,
            "dropped": dropped}


def _fill_vf() -> str:
    """Кадр 1920×1080 целиком (лишнее обрезается), 30 кадров/с."""
    return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}"


def _concat_line(path: str) -> str:
    """Строка списка склейки FFmpeg (concat): апостроф в пути экранируется как '\\''."""
    return "file '" + path.replace("'", "'\\''") + "'\n"


def _cleanup(work: Path, scenes: int) -> None:
    """После готового ролика — убрать промежуточные файлы. Остаются: клипы сцен s*.mp4/.key (быстрая пересборка;
    лишние — с номером ≥ числа сцен — удаляются), voice.m4a и voice.txt (их читает черновой просмотр), маски и субтитры."""
    import shutil
    for name in ("video.mp4", "scenes.mp4", "mix.m4a", "parts.txt", "scenes.txt",
                 "00-greeting.mp4", "01-reading.mp4", "98-farewell-reading.mp4", "99-farewell.mp4"):
        (work / name).unlink(missing_ok=True)
    for d in work.glob("morph-*"):
        shutil.rmtree(d, ignore_errors=True)
    for f in work.glob("s*.*"):
        m = re.fullmatch(r"s(\d{3,})\.(mp4|key)", f.name)
        if m and int(m.group(1)) >= scenes:
            f.unlink(missing_ok=True)


def _mark_produced(con, pid: str) -> None:
    """Истории проекта (у сборника — все из settings_json → stories) — «сделаны»: больше не предлагаются."""
    row = con.execute("SELECT story_id, settings_json FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        return
    try:
        ids = (json.loads(row[1] or "{}") or {}).get("stories") or [row[0]]
    except ValueError:
        ids = [row[0]]
    now = int(time.time())
    for sid in ids:
        if sid:
            con.execute("UPDATE stories SET status='produced', updated_at=? WHERE id=?", (now, sid))


class RenderJob:
    def plan(self, params: dict[str, Any]) -> list[tuple[str, str]]:
        return [("render", "native")]

    def run(self, ctx: worker.StepCtx) -> str | None:
        global _ctx
        _ctx = ctx
        con, pid = ctx.con, ctx.project_id
        assert pid
        prof = render_profile(con)
        enc = _encoder(prof["device"])
        try:
            return self._render(ctx, prof, enc)
        except _EncoderFailed as e:  # драйвер видеокарты подвёл посреди монтажа — один раз заново на процессоре
            log.warning("кодировщик видеокарты не справился, монтаж заново на процессоре: %s", e)
            with _enc_lock:
                _enc_cache["gpu"] = None  # до перезапуска программы — процессор
            return self._render(ctx, {**prof, "workers": scene_workers(int(db_get(con, "render_threads", 0) or 0), False)}, CPU_ENCODER)

    def _render(self, ctx: worker.StepCtx, prof: dict[str, Any], enc: list[str]) -> str:
        con, pid = ctx.con, ctx.project_id
        assert pid
        L = layout(con, pid, ctx.params)
        base, vo, bg, tl, host = L["base"], L["vo"], L["bg"], L["tl"], L["host"]
        total, intro, outro, fdur = L["total"], L["intro"], L["outro"], L["fdur"]
        if bg == "video" and not L["own"].is_file():
            raise worker.Permanent("свой видеофайл фона не найден")
        if not L["scenes"] and bg != "video":
            raise worker.Permanent("нет картинок сцен — сначала шаг «Сцены»")
        if L["missing"] and bg != "video":  # монтаж — только когда готовы все картинки
            raise worker.Permanent(f"не все картинки сцен готовы ({len(L['missing'])} нет) — сначала шаг «Сцены»")
        if bg == "loops" and not tl:
            raise worker.Permanent("видео-петли фона ещё не готовы")
        if L["dropped"]:
            log.warning("сцены не попали в ролик — нет такой части сценария: %s",
                        "; ".join(f"{sc.get('id')} «{sc.get('section')}»" for sc in L["dropped"]))
        if bg not in ("video", "loops") and not tl:
            raise worker.Permanent("сцены не совпадают с частями сценария")
        out_dir = base / "video"
        work = out_dir / "work"
        work.mkdir(parents=True, exist_ok=True)
        global _main
        _main = threading.current_thread()
        _cancel.clear()
        from . import depth
        camera = str(ctx.params.get("camera") or L["ps"].get("camera") or "parallax")
        if camera == "parallax" and not depth.available():
            camera = "zoom"
        xf = XFADE if vo.get("transitions", True) else 0.0
        vfmt = ["-r", str(FPS), "-pix_fmt", "yuv420p", *enc, "-an"]
        parts: list[Path] = []

        def fullscreen(src: Path, out: Path, dur: float, what: str, at: float | None = None) -> None:
            """Ведущий на весь экран: начало видео длиной dur; at — петля по кругу с этого места (время ролика)."""
            pre = ["-stream_loop", "-1", "-ss", f"{at % (_probe(src) or 1.0):.3f}"] if at is not None else []
            _run([*pre, "-i", str(src), "-t", f"{dur:.3f}", "-vf", _fill_vf(), "-frames:v", str(max(1, round(dur * FPS))),
                  *vfmt, str(out)], what)
            parts.append(out)

        # 1. вступление ведущего на весь экран
        if intro:
            set_project(con, pid, "running", "Монтаж: вступление ведущего", step=4)
            fullscreen(host["dir"] / host["greeting"], work / "00-greeting.mp4", L["gdur"], "приветствие")
            fill = intro - L["gdur"]
            if fill > 0.05:  # ведущий продолжает читать на весь экран, затем уезжает в угол
                fullscreen(host["dir"] / host["loop"], work / "01-reading.mp4", fill, "ведущий читает", at=L["gdur"])

        # 2. сцены: склейки на концах предложений, параллакс/наезд, растворение между сценами
        # сцены — несколько одновременно (Настройки → Рендер; по умолчанию программа подстраивается под компьютер)
        def make_clip(i: int, t: dict[str, Any]) -> Path:
            if _cancel.is_set():
                raise worker.Transient("остановлено")
            dur = t["end"] - t["start"] + (xf if i < len(tl) - 1 else 0)  # запас на растворение в следующую
            fr = max(1, round(dur * FPS))
            p = work / f"s{i:03d}.mp4"
            # готовый клип сцены берётся повторно, если не изменились картинка, длина, движение и алгоритм —
            # пересборка после смены угла, субтитров или музыки идёт минуты, а не полчаса
            key = clip_key(t, dur, camera, L["moves"][i], encoder_name(enc))
            kf = p.with_suffix(".key")
            if p.exists() and kf.exists() and kf.read_text(encoding="utf-8") == key:
                return p
            kf.unlink(missing_ok=True)
            if t.get("video"):  # видео-петля (своя или от Flow) крутится всю длину сцены
                _run(["-stream_loop", "-1", "-i", t["video"], "-t", f"{dur:.3f}", "-vf", _fill_vf(),
                      "-frames:v", str(fr), *vfmt, str(p)], f"видео сцены {i + 1}")
                kf.write_text(key, encoding="utf-8")
                return p
            fallback = False
            if camera == "parallax":
                try:
                    parallax.render(Path(t["image"]), p, dur, L["moves"][i], FPS, W, H, enc,
                                    stop=_cancel.is_set)
                    kf.write_text(key, encoding="utf-8")
                    return p
                except worker.Transient:
                    raise
                except Exception as e:  # noqa: BLE001 — не вышло объёмно — будет обычный наезд
                    if _cancel.is_set():
                        raise worker.Transient("остановлено") from None
                    log.warning("параллакс сцены %s: %s", i + 1, e)
                    fallback = True
            z = f"1+0.10*on/{fr}" if i % 2 == 0 else f"1.10-0.10*on/{fr}"
            pan = ["iw/2-(iw/zoom/2)", "iw/2-(iw/zoom/2)+(iw/zoom/2)*0.04*on/" + str(fr), "iw/2-(iw/zoom/2)-(iw/zoom/2)*0.04*on/" + str(fr)][i % 3]
            _run(["-i", t["image"], "-vf",
                  f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
                  f"zoompan=z='{z}':x='{pan}':y='ih/2-(ih/zoom/2)':d={fr}:s={W}x{H}:fps={FPS},setsar=1",
                  "-frames:v", str(fr), *vfmt, str(p)], f"сцена {i + 1}")
            if not fallback:  # наезд вместо неудавшегося параллакса не запоминается — в следующий раз параллакс снова
                kf.write_text(key, encoding="utf-8")
            return p

        from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor
        from concurrent.futures import wait as fwait
        nw = prof["workers"]
        clips: list[Path | None] = [None] * len(tl)
        done = 0
        set_project(con, pid, "running", f"Монтаж: сцены 0 из {len(tl)} · по {nw} одновременно", step=4)
        with ThreadPoolExecutor(max_workers=nw) as ex:
            futs = {ex.submit(make_clip, i, t): i for i, t in enumerate(tl)}
            pending = set(futs)
            try:
                while pending:
                    fin, pending = fwait(pending, timeout=2, return_when=FIRST_COMPLETED)
                    if _stopped():  # «Отмена» — главный поток видит её в базе и останавливает все сцены
                        raise worker.Transient("остановлено")
                    for f in fin:
                        clips[futs[f]] = f.result()
                        done += 1
                    if fin:
                        set_project(con, pid, "running", f"Монтаж: сцены {done} из {len(tl)} · по {nw} одновременно", step=4)
            except BaseException:
                _cancel.set()
                for f in pending:
                    f.cancel()
                raise
        clips = [c for c in clips if c is not None]  # type: ignore[misc]
        set_project(con, pid, "running", "Монтаж: переходы между сценами", step=4)
        scenes_mp4 = work / "scenes.mp4"
        if len(clips) == 1:
            scenes_mp4 = clips[0]
        elif xf:
            chain, prev, off = [], "[0:v]", 0.0
            for i in range(1, len(clips)):
                off += tl[i - 1]["end"] - tl[i - 1]["start"]
                out = f"[x{i}]" if i < len(clips) - 1 else "[xv]"
                chain.append(f"{prev}[{i}:v]xfade=transition=fade:duration={xf}:offset={off:.3f}{out}")
                prev = out
            args = [a for c in clips for a in ("-i", str(c))]
            _run([*args, "-filter_complex", ";".join(chain), "-map", "[xv]", *vfmt, str(scenes_mp4)], "переходы")
        else:  # без переходов — просто подряд
            (work / "scenes.txt").write_text("".join(_concat_line(c.name) for c in clips), encoding="utf-8")
            _run(["-f", "concat", "-safe", "0", "-i", str(work / "scenes.txt"), "-c", "copy", str(scenes_mp4)], "склейка сцен")
        parts.append(scenes_mp4)
        if fdur:
            read = L["wave"] - outro
            if read > 0.05:  # ведущий на весь экран читает прощание (петля — те же кадры, что в углу: время ролика по модулю длины петли)
                fullscreen(host["dir"] / host["loop"], work / "98-farewell-reading.mp4", read, "ведущий прощается", at=outro)
            fullscreen(L["fw"], work / "99-farewell.mp4", fdur, "прощание")

        # 3. склейка видеоряда, звук (+музыка), ведущий в углу, субтитры
        set_project(con, pid, "running", "Монтаж: сборка ролика", step=4)
        lst = work / "parts.txt"
        lst.write_text("".join(_concat_line(p.name) for p in parts), encoding="utf-8")
        video = work / "video.mp4"
        _run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)], "склейка")
        audio = work / "voice.m4a"
        # озвучка с мягкими стыками частей + тишина до конца ролика (ведущий машет после последних слов)
        vin, vflt = voice_filter(L["files"], total)
        _run([*vin, "-filter_complex", vflt, "-map", "[voice]", "-c:a", "aac", "-b:a", "192k", str(audio)], "звук")
        music = base / str(vo.get("music") or "")
        if vo.get("music") and music.is_file():  # музыка тихо под голосом, на всю длину
            mixed = work / "mix.m4a"
            vol = max(0.02, min(0.5, float(vo.get("musicVolume") or 12) / 100))
            _run(["-i", str(audio), "-stream_loop", "-1", "-i", str(music), "-filter_complex",
                  f"[1:a]volume={vol:.2f}[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                  "-map", "[a]", "-c:a", "aac", "-b:a", "192k", str(mixed)], "музыка")
            audio = mixed
        (out_dir / "subtitles.srt").write_text(build_srt(L["cues"]), encoding="utf-8")
        subs = vo.get("subs", "big")
        if subs != "none":
            (work / "subs.ass").write_text(build_ass(L["cues"], L["words"], subs == "karaoke", vo, bool(host),
                                                    full=[(0.0, intro), (outro, total + 1)] if host else None), encoding="utf-8")

        inputs = ["-i", str(video), "-i", str(audio)]
        filt, last = "", "[0:v]"
        if host:
            bx, by, side = host_box(vo)
            rounded = vo.get("shape") == "round"
            rad = max(12, side // 8)
            loop = str(host["dir"] / host["loop"])
            # маска и обводка — неподвижные: считаются ОДИН раз в PNG, а не на каждом кадре
            mask, ring = work / "mask.png", work / "ring.png"
            r = side / 2
            shape_a = (f"255*clip({rad}-hypot(max(abs(X-{r - 0.5})-({r}-{rad}),0),max(abs(Y-{r - 0.5})-({r}-{rad}),0)),0,1)" if rounded
                       else f"255*clip({r - 0.5}-hypot(X-{r - 0.5},Y-{r - 0.5}),0,1)")
            R = side + 8
            ring_a = (f"210*clip(1.6-abs(hypot(max(abs(X-{R / 2 - 0.5})-({side / 2}-{rad}),0),max(abs(Y-{R / 2 - 0.5})-({side / 2}-{rad}),0))-{rad + 1.5}),0,1)"
                      if rounded else f"210*clip(1.6-abs(hypot(X-{R / 2 - 0.5},Y-{R / 2 - 0.5})-{r + 1.5}),0,1)")
            _run(["-f", "lavfi", "-i", f"color=c=black:s={side}x{side}", "-frames:v", "1", "-vf", f"format=gray,geq=lum='{shape_a}'", str(mask)], "маска")
            _run(["-f", "lavfi", "-i", f"color=c=white:s={R}x{R}", "-frames:v", "1", "-vf",
                  f"format=rgba,geq=r=255:g=255:b=255:a='{ring_a}'", str(ring)], "обводка")
            # входы 4 и 5 — готовые кадры перехода «весь экран ↔ угол» (как в макете), рисует hostmorph
            from . import hostmorph
            llen = _probe(Path(loop))
            seq = []
            for name, start, shrink, need in (("in", intro, True, bool(intro)), ("out", outro - SHRINK, False, bool(fdur))):
                if need:
                    set_project(con, pid, "running", "Монтаж: переход ведущего в угол" if shrink else "Монтаж: ведущий раскрывается", step=4)
                    seq.append(hostmorph.render(Path(loop), work / f"morph-{name}", start, SHRINK, shrink, (bx, by, side), rounded,
                                                FPS, W, H, llen))
                else:
                    seq.append("")
            inputs += ["-stream_loop", "-1", "-i", loop, "-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(ring)]
            for sq, st in zip(seq, (intro, outro - SHRINK), strict=True):
                # сдвиг по времени прямо на входе (tpad для последовательности картинок не срабатывает — проверено)
                inputs += (["-itsoffset", f"{st:.3f}", "-framerate", str(FPS), "-i", sq] if sq
                           else ["-f", "lavfi", "-i", "color=c=black@0:s=16x16:d=0.1"])
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(mask)]
            a0 = intro + (SHRINK if intro else 0)
            a1 = outro - (SHRINK if fdur else 0)
            on = f"between(t,{a0:.3f},{a1:.3f})"
            filt = (f"[2:v]crop=ih:ih,scale={side}:{side},fps={FPS},format=rgba[h];[6:v]format=gray[mk];[h][mk]alphamerge[c];"
                    f"[0:v][3:v]overlay=x={bx - 4}:y={by - 4}:shortest=1:enable='{on}'[v0];"
                    f"[v0][c]overlay=x={bx}:y={by}:enable='{on}'[v1];")
            last = "[v1]"
            # переходы: готовая анимация рамки поверх сцен в своё время
            for idx, start, out in ((4, intro, "[v2]"), (5, outro - SHRINK, "[v3]")):
                if not seq[idx - 4]:
                    continue
                filt += (f"[{idx}:v]format=rgba[m{idx}];"
                         f"{last}[m{idx}]overlay=0:0:eof_action=pass:enable='between(t,{start:.3f},{start + SHRINK:.3f})'{out};")
                last = out
        filt += f"{last}{'ass=subs.ass' if subs != 'none' else 'null'}[v]"
        final = out_dir / "final.mp4"
        tmp = out_dir / "final.tmp.mp4"
        _run([*inputs, "-filter_complex", filt, "-map", "[v]", "-map", "1:a", "-t", f"{total:.3f}", "-r", str(FPS),
              "-pix_fmt", "yuv420p", *enc, "-c:a", "copy", "-movflags", "+faststart", str(tmp)], "сборка", cwd=work)
        tmp.replace(final)
        info = {"file": "video/final.mp4", "srt": "video/subtitles.srt", "seconds": round(_probe(final), 2), "scenes": len(tl),
                "host": bool(host), "camera": camera, "background": bg, "loops": sum(1 for t in tl if t.get("video")),
                "farewell": bool(fdur), "video": vo, "made_at": int(time.time())}
        (out_dir / "render.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        try:  # папка готового результата: ролик, обложки, описание
            from . import export
            export.export(con, pid)
        except OSError as e:
            log.warning("папка результата: %s", e)
        _cleanup(work, len(tl))
        _mark_produced(con, pid)
        set_project(con, pid, "done", "Ролик готов", step=5)  # все шаги пройдены — проект в «Готовых»
        return str(final)


worker.register("render", RenderJob())
