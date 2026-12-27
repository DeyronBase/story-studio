"""Переход ведущего «весь экран ↔ угол» — как в утверждённом макете (CSS: left/top/width/height/border-radius).

Рамка ведущего плавно сжимается от всего кадра до квадрата в выбранном углу, скругление растёт до круга (или до
скруглённого квадрата), изображение ВСЕГДА заполняет рамку (как object-fit: cover), к концу проявляется обводка —
та же, что у ведущего в углу. Кадры рисуются здесь (OpenCV), а не выражениями FFmpeg: так переход точный.
Кадры петли берутся по времени ролика (t mod длина петли) — ровно те же, что ведущий в углу до и после перехода.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from .procs import NO_WINDOW


def ease(x: float) -> float:
    """Плавное начало и конец — как cubic-bezier(.65,0,.35,1) в макете."""
    x = min(1.0, max(0.0, x))
    return x * x * x * (x * (6 * x - 15) + 10)


def box_at(p: float, box: tuple[int, int, int], W: int, H: int) -> tuple[float, float, float, float]:
    """Рамка при доле перехода p (0 — весь экран, 1 — в углу): x, y, ширина, высота."""
    bx, by, side = box
    return bx * p, by * p, W + (side - W) * p, H + (side - H) * p


def _frames(loop: Path, t0: float, n: int, fps: int, W: int, H: int, loop_len: float) -> list[np.ndarray]:
    off = t0 % loop_len if loop_len > 0 else 0.0
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-ss", f"{off:.3f}", "-i", str(loop),
                        "-frames:v", str(n), "-vf", f"fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                        "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True, creationflags=NO_WINDOW, timeout=300)
    size = W * H * 3
    out = [np.frombuffer(r.stdout[i:i + size], np.uint8).reshape(H, W, 3) for i in range(0, len(r.stdout) - size + 1, size)]
    if not out:
        raise RuntimeError("не прочитались кадры петли ведущего")
    while len(out) < n:
        out.append(out[-1])
    return out


def _sdf(w: int, h: int, r: float) -> np.ndarray:
    """Расстояние до края скруглённого прямоугольника w×h с радиусом r (отрицательное — внутри)."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    qx = np.abs(xs + 0.5 - w / 2) - (w / 2 - r)
    qy = np.abs(ys + 0.5 - h / 2) - (h / 2 - r)
    outside = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2)
    inside = np.minimum(np.maximum(qx, qy), 0)
    return outside + inside - r


def render(loop: Path, out_dir: Path, start: float, duration: float, shrink: bool, box: tuple[int, int, int],
           rounded: bool, fps: int, W: int, H: int, loop_len: float) -> str:
    """Кадры перехода (RGBA PNG на весь кадр) → шаблон пути для FFmpeg."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("m_*.png"):
        old.unlink()
    n = max(2, round(duration * fps))
    src = _frames(loop, start, n, fps, W, H, loop_len)
    side = box[2]
    r_end = side / 2 if not rounded else max(12, side // 8)
    for k in range(n):
        lin = k / (n - 1)
        p = ease(lin if shrink else 1 - lin)
        x, y, w, h = box_at(p, box, W, H)
        xi, yi, wi, hi = int(round(x)), int(round(y)), max(2, int(round(w))), max(2, int(round(h)))
        # изображение заполняет рамку (cover): из кадра 16:9 вырезается центр нужной пропорции
        a = wi / hi
        if a < W / H:
            cw, ch = H * a, H
        else:
            cw, ch = W, W / a
        x0, y0 = int((W - cw) / 2), int((H - ch) / 2)
        crop = src[k][y0:y0 + int(ch), x0:x0 + int(cw)]
        content = cv2.resize(crop, (wi, hi), interpolation=cv2.INTER_AREA if wi < cw else cv2.INTER_LINEAR)
        r = r_end * p
        pad = 4
        d = _sdf(wi + 2 * pad, hi + 2 * pad, r + 0.0)
        # рамка с полями под обводку
        d_in = d.copy()
        alpha = np.clip(0.5 - d_in[pad:pad + hi, pad:pad + wi], 0, 1)
        ring = np.clip(1.6 - np.abs(d - 1.5), 0, 1) * (210 / 255) * p   # обводка проявляется к углу
        canvas = np.zeros((H, W, 4), np.float32)
        X0, Y0 = xi - pad, yi - pad
        cx0, cy0 = max(0, X0), max(0, Y0)
        cx1, cy1 = min(W, X0 + wi + 2 * pad), min(H, Y0 + hi + 2 * pad)
        # обводка (белая)
        rs = ring[cy0 - Y0:cy1 - Y0, cx0 - X0:cx1 - X0]
        canvas[cy0:cy1, cx0:cx1, :3] = 255
        canvas[cy0:cy1, cx0:cx1, 3] = rs
        # изображение поверх обводки
        ix0, iy0 = max(0, xi), max(0, yi)
        ix1, iy1 = min(W, xi + wi), min(H, yi + hi)
        if ix1 > ix0 and iy1 > iy0:
            c = content[iy0 - yi:iy1 - yi, ix0 - xi:ix1 - xi].astype(np.float32)
            al = alpha[iy0 - yi:iy1 - yi, ix0 - xi:ix1 - xi][..., None]
            base_a = canvas[iy0:iy1, ix0:ix1, 3:4]
            out_a = al + base_a * (1 - al)
            col = (c * al + canvas[iy0:iy1, ix0:ix1, :3] * base_a * (1 - al)) / np.maximum(out_a, 1e-6)
            canvas[iy0:iy1, ix0:ix1, :3] = col
            canvas[iy0:iy1, ix0:ix1, 3:4] = out_a
        img = np.dstack([canvas[..., :3], canvas[..., 3:4] * 255]).astype(np.uint8)
        cv2.imwrite(str(out_dir / f"m_{k:03d}.png"), img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    return str(out_dir / "m_%03d.png")
