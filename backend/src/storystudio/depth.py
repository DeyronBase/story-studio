"""Карта глубины картинки — локально, модель Depth Anything V2 Small (Apache-2.0, ONNX, ≈100 МБ).

Модель лежит в <папка данных>/models/depth-anything-v2-small/model.onnx. Карта — 0…1, где 1 — ближе к камере;
кэшируется в <папка данных>/cache/depth, повторно не считается.
"""

from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

from .config import data_dir

MODEL = "models/depth-anything-v2-small/model.onnx"
_sess = None
_lock = threading.Lock()


def model_path() -> Path:
    return data_dir() / MODEL


def available() -> bool:
    return model_path().exists()


def _session():
    global _sess
    with _lock:
        if _sess is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            _sess = ort.InferenceSession(str(model_path()), opts, providers=["CPUExecutionProvider"])
        return _sess


def _read(path: Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)  # путь с кириллицей
    if img is None:
        raise ValueError(f"не читается картинка {path.name}")
    return img


def estimate(img_bgr: np.ndarray, height: int = 518) -> np.ndarray:
    """Глубина 0…1 (1 — близко) в размере исходной картинки."""
    h, w = img_bgr.shape[:2]
    th = height // 14 * 14
    tw = max(14, round(w * th / h / 14) * 14)
    x = cv2.resize(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB), (tw, th), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    out = _session().run(None, {"pixel_values": x.transpose(2, 0, 1)[None]})[0][0]
    lo, hi = np.percentile(out, 2), np.percentile(out, 98)
    d = np.clip((out - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)
    return cv2.resize(d, (w, h), interpolation=cv2.INTER_CUBIC)


def depth_for(path: Path) -> np.ndarray:
    """Карта глубины картинки (из кэша, если уже считалась)."""
    # кэш — в отдельной папке, а не рядом с картинкой (иначе файлы глубины попадают в списки картинок)
    import hashlib
    key = hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:16]
    cache = data_dir() / "cache" / "depth" / f"{path.stem}-{key}.png"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists() and cache.stat().st_mtime >= path.stat().st_mtime:
        d = cv2.imdecode(np.fromfile(str(cache), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if d is not None:
            return d.astype(np.float32) / 65535.0
    d = estimate(_read(path))
    ok, buf = cv2.imencode(".png", (d * 65535).astype(np.uint16))
    if ok:
        buf.tofile(str(cache))
    return d
