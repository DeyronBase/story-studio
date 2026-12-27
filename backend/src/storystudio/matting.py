"""Вырезка фигур и чистый фон за ними — для параллакса 2.5D.

Вырезка: BiRefNet (MIT), ONNX ≈ 970 МБ — мягкая маска людей и предметов с аккуратными краями (волосы, пальцы).
Фон за фигурами: LaMa (big-lama, Apache-2.0), ONNX ≈ 200 МБ — дорисовывает настоящую текстуру, а не размазывает края.
Обе модели — в <папка данных>/models/{birefnet,lama}/model.onnx, считаются на процессоре (работает на любом компьютере).
Результат по каждой картинке кэшируется в <папка данных>/cache/matte — пересборка ролика его не пересчитывает.
Нет хотя бы одной модели — available() ложно, параллакс идёт без вырезки (мягкое движение всего кадра):
размазанный фон, как у прежнего способа, хуже, чем никакой вырезки.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import cv2
import numpy as np

from .config import data_dir

MATTE_MODEL = "models/birefnet/model.onnx"
FILL_MODEL = "models/lama/model.onnx"
_sess: dict[str, object] = {}
_lock = threading.Lock()   # создание сессий
_run = threading.Lock()    # тяжёлые модели — по одной: сцены рендерятся параллельно, а ядра процессора общие


def available() -> bool:
    return (data_dir() / MATTE_MODEL).exists() and (data_dir() / FILL_MODEL).exists()


def _session(rel: str):
    with _lock:
        if rel not in _sess:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.log_severity_level = 3
            _sess[rel] = ort.InferenceSession(str(data_dir() / rel), o, providers=["CPUExecutionProvider"])
        return _sess[rel]


def matte(img: np.ndarray) -> np.ndarray:
    """Мягкая маска 0…1 (1 — фигура) в размере картинки."""
    h, w = img.shape[:2]
    x = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), (1024, 1024), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    s = _session(MATTE_MODEL)
    with _run:
        y = s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
    y = 1 / (1 + np.exp(-y.astype(np.float32)))
    return np.clip(cv2.resize(y, (w, h), interpolation=cv2.INTER_LINEAR), 0, 1)


def fill(img: np.ndarray, hole: np.ndarray) -> np.ndarray:
    """Дорисовать фон в hole (0/1) моделью LaMa. Она видит квадрат вокруг дыры с запасом — так фон чётче,
    чем весь кадр в 512."""
    h, w = img.shape[:2]
    ys, xs = np.nonzero(hole)
    if not len(ys):
        return img
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    side = min(max(h, w), int(max(y1 - y0, x1 - x0) * 1.35) + 64)
    cy, cx = (y0 + y1) // 2, (x0 + x1) // 2
    Y0, X0 = max(0, min(h - side, cy - side // 2)), max(0, min(w - side, cx - side // 2))
    Y1, X1 = min(h, Y0 + side), min(w, X0 + side)
    crop, hc = img[Y0:Y1, X0:X1], hole[Y0:Y1, X0:X1]
    ch, cw = crop.shape[:2]
    x = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB), (512, 512), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    m = (cv2.resize(hc, (512, 512), interpolation=cv2.INTER_NEAREST) > 0).astype(np.float32)
    s = _session(FILL_MODEL)
    with _run:
        r = s.run(None, {"image": x.transpose(2, 0, 1)[None], "mask": m[None, None]})[0][0].transpose(1, 2, 0)
    r = np.clip(r if r.max() > 2 else r * 255, 0, 255).astype(np.uint8)
    r = cv2.resize(cv2.cvtColor(r, cv2.COLOR_RGB2BGR), (cw, ch), interpolation=cv2.INTER_CUBIC)
    out = img.copy()
    out[Y0:Y1, X0:X1] = np.where(hc[..., None] > 0, r, crop)
    return out


def _cache(path: Path, size: tuple[int, int], what: str) -> Path:
    key = hashlib.sha1(f"{path.resolve()}|{path.stat().st_mtime}|{size}".encode("utf-8")).hexdigest()[:16]
    d = data_dir() / "cache" / "matte"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{path.stem}-{key}-{what}.png"


def _load(p: Path, flags: int) -> np.ndarray | None:
    if not p.exists():
        return None
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), flags)


def _save(p: Path, im: np.ndarray) -> None:
    ok, buf = cv2.imencode(".png", im)
    if ok:
        buf.tofile(str(p))


def layers(path: Path, src: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Маска фигур, дыра под ними (0/1) и чистый фон — для картинки path в размере src (из кэша, если уже считались)."""
    h, w = src.shape[:2]
    pa, pb = _cache(path, (w, h), "alpha"), _cache(path, (w, h), "plate")
    a16, plate = _load(pa, cv2.IMREAD_UNCHANGED), _load(pb, cv2.IMREAD_COLOR)
    if a16 is None or plate is None:
        a = matte(src)
        hole = _hole(a, w)
        plate = fill(src, hole) if hole.any() else src
        _save(pa, (a * 65535).astype(np.uint16))
        _save(pb, plate)
        return a, hole, plate
    a = a16.astype(np.float32) / 65535
    return a, _hole(a, w), plate


def _hole(a: np.ndarray, w: int) -> np.ndarray:
    """Где фон дорисовывается: под фигурой и чуть шире (смешанные пиксели края). Шире не надо — предметы рядом
    с человеком (чашки на столе) остаются как есть."""
    m = (a > 0.03).astype(np.uint8)
    return cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)), iterations=max(3, w // 320))
