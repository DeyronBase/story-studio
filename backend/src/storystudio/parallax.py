"""Параллакс 2.5D — фигуры вырезаются и двигаются отдельно от фона, как у 3D-фото.

Фигуры (люди, предметы в фокусе) вырезает модель BiRefNet — мягкая маска с аккуратными краями (matting.py); фон за
ними дорисовывает LaMa. Глубина (Depth Anything) решает только, кто ближе и насколько сильнее сдвигается. Внутри
фигуры глубина плавная: там, где вырезка проходит по одежде без скачка глубины (рука соседа, рукав), фигура и фон
двигаются одинаково — шва нет; на настоящей границе фигуры открывается дорисованный фон. Цвет мягкого края очищается
от старого фона — без тёмных ободков. Прежний способ (передний план по порогу глубины) резал стены вместе с людьми,
пропускал руки и размазывал фон (замечание пользователя 2026-12-12).
Кадры считаются в numpy/OpenCV и сразу идут в FFmpeg.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

from . import depth as depthmod
from . import matting
from .procs import NO_WINDOW

VERSION = 5  # меняется при каждом изменении алгоритма — готовые клипы сцен пересчитываются

# движения камеры: наезд (углубление), отъезд, проезд вправо, проезд влево, подъём, опускание
MOVES = ("push", "pull", "right", "left", "rise", "down")

# Движение под сцену. Раньше бралось из описания камеры в плане, а Claude почти всегда пишет «наезд» — ролики выходили
# однообразными (пользователь 2026-12-14: «нет отдаления, сверху вниз, снизу вверх, справа налево»). Теперь по кругу
# чередуются все шесть движений, соседние сцены не повторяются; явное направление в плане («сверху вниз», «отъезд»,
# «справа налево») главнее — кроме простого «наезда», он не перебивает чередование.
ORDER = ("push", "right", "pull", "rise", "left", "down")
_WORDS = [(("подъём", "поднима", "вверх", "снизу"), "rise"), (("опуска", "вниз", "сверху"), "down"),
          (("отъезд", "отдал", "открывая", "открывающ", "назад"), "pull"),
          (("справа налево", "влево", "налево"), "left"), (("слева направо", "вправо", "направо", "панорам", "вдоль", "по дуге", "обходит"), "right")]


def moves(scenes: list[dict]) -> list[str]:
    """Движения для сцен ролика по порядку: соседние никогда не совпадают (даже если план дважды подряд просит одно)."""
    out: list[str] = []
    for i, sc in enumerate(scenes):
        m = move_for(sc, i)
        if out and m == out[-1]:
            k = ORDER.index(m)
            m = next(x for x in ORDER[k + 1:] + ORDER[:k] if x != out[-1])
        out.append(m)
    return out


def move_for(scene: dict, i: int) -> str:
    text = f"{scene.get('camera') or ''} ".lower()
    for words, move in _WORDS:
        if any(w in text for w in words):
            return move
    return ORDER[i % len(ORDER)]


def _ease(t: np.ndarray | float) -> np.ndarray | float:
    return t * t * (3 - 2 * t)


def _layers(src: np.ndarray, d: np.ndarray, image: Path | None) -> tuple[np.ndarray, ...] | None:
    """Слои кадра: чистый фон, глубина фона, глубина фигур, маска фигур, цвет фигур. None — фигур нет (или нет моделей)."""
    if image is None or not matting.available():
        return None
    H, W = d.shape
    a, hole, bg = matting.layers(image, src)
    hard = (a > 0.5).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(hard, 8)
    keep = np.zeros_like(hard)
    for k in range(1, n):
        if st[k, cv2.CC_STAT_AREA] > W * H * 0.006:  # мелкие пятна — не фигуры
            keep[lab == k] = 1
    frac = float(keep.mean())
    if frac < 0.02 or frac > 0.75:  # фигур нет или кадр — сплошная фигура (крупный план)
        return None
    a = (a * cv2.dilate(keep, np.ones((3, 3), np.uint8), iterations=max(2, W // 200))).astype(np.float32)
    # глубина фигур плавная внутри них (размытие только по фигуре), за фигурой — глубина окружения
    m = (a > 0.5).astype(np.float32)
    sig = W / 90

    def nblur(v: np.ndarray, w: np.ndarray) -> np.ndarray:
        return cv2.GaussianBlur(v * w, (0, 0), sig) / np.maximum(cv2.GaussianBlur(w, (0, 0), sig), 1e-4)
    d_bg = np.where(hole > 0, nblur(d, 1 - hole.astype(np.float32)), d).astype(np.float32)
    d_fg = np.where(m > 0, nblur(d, m), d_bg).astype(np.float32)
    # цвет фигуры на мягком краю без старого фона: I = aF + (1-a)B → F (иначе при сдвиге тёмный ободок)
    af = a[..., None]
    fg = np.where(af > 0.97, src, np.clip((src.astype(np.float32) - (1 - af) * bg) / np.maximum(af, 0.15), 0, 255)).astype(np.uint8)
    return bg, d_bg, d_fg, a, fg


def frames(img: np.ndarray, dep: np.ndarray, n: int, move: str, out_w: int, out_h: int, strength: float = 1.0,
           image: Path | None = None):
    """Генератор кадров BGR out_w×out_h. strength — сила объёма (1 — обычная).
    Передний план и фон двигаются отдельными слоями (фон за людьми дорисован) — края фигур не растягиваются."""
    base = 1.08  # запас по краям, чтобы сдвиги не открывали пустоту
    W, H = int(out_w * base), int(out_h * base)
    src = cv2.resize(img, (W, H), interpolation=cv2.INTER_CUBIC)
    d = cv2.resize(dep, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    lay = _layers(src, d, image)
    mid = float(np.median(d))
    ys, xs = np.mgrid[0:out_h, 0:out_w].astype(np.float32)
    cx, cy = out_w / 2, out_h / 2
    ox, oy = (W - out_w) / 2, (H - out_h) / 2
    amp = 0.016 * out_w * strength  # наибольший сдвиг ближнего плана, px (было 0,035 — тянуло края)
    dz = 0.03 * strength            # насколько ближний план «наезжает» сильнее дальнего

    def maps(dd: np.ndarray, t: float):
        if move in ("push", "pull"):
            k = t if move == "push" else 1 - t
            s = 1 + 0.045 * k + dz * k * dd
            return cx + (xs - cx) / s + ox, cy + (ys - cy) / s + oy
        sx = {"right": 1, "left": -1}.get(move, 0)
        sy = {"rise": -1, "down": 1}.get(move, 0)
        off = (t - 0.5) * 2
        s = 1.025
        return cx + (xs - cx) / s + ox + sx * off * amp * dd, cy + (ys - cy) / s + oy + sy * off * amp * 0.6 * dd

    ddx, ddy = xs + ox, ys + oy

    def mapxy(dd_full: np.ndarray, t: float):
        mx, my = maps(cv2.remap(dd_full, ddx, ddy, cv2.INTER_LINEAR), t)
        return mx.astype(np.float32), my.astype(np.float32)

    def warp(im: np.ndarray, dd_full: np.ndarray, t: float, interp=cv2.INTER_CUBIC) -> np.ndarray:
        mx, my = mapxy(dd_full, t)
        return cv2.remap(im, mx, my, interp, borderMode=cv2.BORDER_REFLECT)

    if lay is None:  # явного переднего плана нет — одна сплошная сцена, глубина сильно сглажена
        dd_one = cv2.GaussianBlur(d, (0, 0), sigmaX=W / 50) - mid
        for i in range(n):
            yield warp(src, dd_one, float(_ease(i / max(1, n - 1))))
        return
    bg, d_bg, d_fg, alpha, fgc = lay
    d_bg = cv2.GaussianBlur(d_bg, (0, 0), sigmaX=W / 60) - mid   # фон — плавный изгиб, без мелких искажений
    d_fg = cv2.GaussianBlur(d_fg, (0, 0), sigmaX=W / 200) - mid
    for i in range(n):
        t = float(_ease(i / max(1, n - 1)))
        bx, by = mapxy(d_bg, t)
        fx, fy = mapxy(d_fg, t)
        b = cv2.remap(bg, bx, by, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        f = cv2.remap(fgc, fx, fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        a = cv2.remap(alpha, fx, fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        yield cv2.blendLinear(f, b, a, 1.0 - a)


def render(image: Path, out: Path, seconds: float, move: str, fps: int, out_w: int, out_h: int, enc: list[str],
           strength: float = 1.0, stop=None) -> None:
    """Клип сцены с параллаксом: кадры прямо в FFmpeg (видеокарта кодирует, если есть).
    Ошибки FFmpeg пишутся во временный файл (не в канал — тот может переполниться и всё повиснет)."""
    img = depthmod._read(image)
    dep = depthmod.depth_for(image)
    n = max(1, round(seconds * fps))
    with tempfile.TemporaryFile() as errf:
        p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                              "-s", f"{out_w}x{out_h}", "-r", str(fps), "-i", "-", "-pix_fmt", "yuv420p", *enc, "-an", str(out)],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errf, creationflags=NO_WINDOW)
        assert p.stdin

        def ff_error() -> str:
            errf.seek(0)
            return errf.read().decode("utf-8", "replace").strip()[-300:]
        try:
            for k, fr in enumerate(frames(img, dep, n, move, out_w, out_h, strength, image=image)):
                if stop is not None and k % 15 == 0 and stop():  # «Отмена» — не досчитываем сцену
                    raise RuntimeError("остановлено")
                p.stdin.write(fr.tobytes())
            p.stdin.close()
        except BrokenPipeError:  # FFmpeg упал посреди кадров — нужна его настоящая ошибка, а не «канал закрыт»
            p.wait()
            raise RuntimeError(f"FFmpeg (параллакс): {ff_error()}") from None
        except BaseException:
            p.kill()
            p.wait()
            raise
        finally:
            if not p.stdin.closed:
                try:
                    p.stdin.close()
                except OSError:
                    pass
        if p.wait() != 0:
            raise RuntimeError(f"FFmpeg (параллакс): {ff_error()}")
