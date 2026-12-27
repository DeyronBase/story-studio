"""Тайминги видео ведущего — измеряются у КАЖДОГО ведущего по его же кадрам, не константы.

У ведущего есть два эталона: портрет (голова поднята, смотрит в камеру) и поза «читает» (голова опущена к листам).
Каждый кадр приветствия и прощания сравнивается с обоими: так видно, когда голова опускается или поднимается,
а кадры, не похожие ни на один эталон, — это жест рукой (взмах на прощание).

Результат лежит в host.json → "timing" и пересчитывается, если поменялись файлы видео или эталонов:
  greeting: {dur, head_down}           — когда ведущий опустил голову и начал читать
  farewell: {dur, head_up, wave_start, wave_end, end} — подъём головы, взмах рукой, где видео можно закончить
Монтаж ставит видео по этим точкам, а сценарист пишет приветствие такой длины, чтобы ведущий успел договорить.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from .procs import NO_WINDOW

FPS = 10
DEFAULT = {"greeting": {"dur": 8.0, "head_down": 6.0},
           "farewell": {"dur": 8.0, "head_up": 1.5, "wave_start": 3.0, "wave_end": 5.0, "end": 6.2}}


def _frames(p: Path, fps: int | None = None, w: int = 64, h: int = 36) -> np.ndarray:
    vf = (f"fps={fps}," if fps else "") + f"scale={w}:{h},format=gray"
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(p), "-vf", vf, "-f", "rawvideo", "-"],
                         capture_output=True, creationflags=NO_WINDOW, timeout=120).stdout
    n = len(raw) // (w * h)
    return np.frombuffer(raw[: n * w * h], np.uint8).reshape(n, h, w).astype(np.float32)


def _scores(video: Path, up_ref: np.ndarray, down_ref: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    f = _frames(video, FPS)
    dp = np.abs(f - up_ref).mean((1, 2))
    dr = np.abs(f - down_ref).mean((1, 2))
    up = dr / (dp + dr + 1e-6)      # ближе к портрету — голова поднята
    other = np.minimum(dp, dr)      # не похоже ни на один эталон — жест (рука)
    sm = lambda x: np.convolve(np.pad(x, 1, mode="edge"), np.ones(3) / 3, "valid")  # noqa: E731 — сгладить дрожание, края не занижать
    return sm(up), sm(other)


def _cross(x: np.ndarray, level: float, rising: bool) -> int | None:
    for i in range(1, len(x)):
        if (x[i - 1] < level <= x[i]) if rising else (x[i - 1] > level >= x[i]):
            return i
    return None


def measure(d: Path, h: dict[str, Any]) -> dict[str, Any]:
    """Тайминги приветствия и прощания ведущего по его кадрам."""
    out: dict[str, Any] = {}
    if not (h.get("portrait") and h.get("reading") and (d / h["portrait"]).exists() and (d / h["reading"]).exists()):
        return out
    up_ref, down_ref = _frames(d / h["portrait"])[0], _frames(d / h["reading"])[0]
    g = h.get("greeting")
    if g and (d / g).exists():
        up, _ = _scores(d / g, up_ref, down_ref)
        mid = (up.max() + up.min()) / 2
        i = _cross(up, mid, rising=False)
        out["greeting"] = {"dur": round(len(up) / FPS, 2), "head_down": round((i if i is not None else len(up)) / FPS, 2)}
    f = h.get("farewell")
    if f and (d / f).exists():
        up, other = _scores(d / f, up_ref, down_ref)
        dur = len(up) / FPS
        base, peak = float(np.median(other)), float(other.max())
        gesture = np.where(other > base + 0.5 * (peak - base))[0] if peak - base > 2.0 else np.array([], int)
        pre = up[: int(gesture[0])] if len(gesture) and gesture[0] > 3 else up  # подъём головы — до взмаха
        i = _cross(pre, pre.min() + 0.5 * (pre.max() - pre.min()), rising=True)
        i = i + 2 if i is not None else None  # +0,2 с: голова дошла до верха
        t = {"dur": round(dur, 2), "head_up": round((i if i is not None else 15) / FPS, 2)}
        if len(gesture):  # есть жест
            t["wave_start"], t["wave_end"] = round(float(gesture[0]) / FPS, 2), round(float(gesture[-1]) / FPS, 2)
        else:
            t["wave_start"], t["wave_end"] = t["head_up"], min(dur, t["head_up"] + 2.0)
        t["end"] = round(float(min(dur, t["wave_end"] + 1.0)), 2)  # после взмаха — секунда улыбки, без долгой паузы
        out["farewell"] = t
    return out


def timing(d: Path, h: dict[str, Any], save=None) -> dict[str, Any]:
    """Тайминги ведущего: из host.json, если файлы не менялись, иначе измерить заново (и сохранить через save)."""
    key = "|".join(str(h.get(k) or "") for k in ("portrait", "reading", "greeting", "farewell"))
    t = h.get("timing") or {}
    if t.get("key") != key:
        try:
            t = {**measure(d, h), "key": key}
        except Exception:  # noqa: BLE001 — не измерилось: средние значения
            t = {"key": key}
        h["timing"] = t
        if save:
            save(h)
    return {k: {**DEFAULT[k], **(t.get(k) or {})} for k in DEFAULT}
