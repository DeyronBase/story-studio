"""Модели для параллакса 2.5D (глубина, вырезка, дорисовка фона). В установщик не входят — 1,3 ГБ —
и скачиваются сами при первом запуске в <папка данных>/models. Все три — открытые лицензии (MIT / Apache-2.0)."""

from __future__ import annotations

import logging
import threading

import httpx

from .config import data_dir

log = logging.getLogger("storystudio.models")

# путь в папке данных, ссылка, примерный размер (МБ), лицензия
MODELS = [
    ("models/depth-anything-v2-small/model.onnx",
     "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx", 95, "Apache-2.0"),
    ("models/birefnet/model.onnx",
     "https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx", 928, "MIT"),
    ("models/lama/model.onnx",
     "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx", 198, "Apache-2.0"),
]

_lock = threading.Lock()
_state = {"running": False, "error": "", "done_mb": 0, "total_mb": 0}


def missing() -> list[tuple[str, str, int, str]]:
    return [m for m in MODELS if not (data_dir() / m[0]).is_file()]


def status() -> dict:
    with _lock:
        return {**_state, "missing": len(missing())}


def _download(rel: str, url: str) -> None:
    dst = data_dir() / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60, read=120)) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
                with _lock:
                    _state["done_mb"] += len(chunk) / 1e6
    part.replace(dst)  # файл появляется целиком или никак


def _run() -> None:
    try:
        for rel, url, _mb, _lic in missing():
            log.info("скачивается модель %s", rel)
            _download(rel, url)
        with _lock:
            _state["error"] = ""
    except (httpx.HTTPError, OSError) as e:
        log.warning("модель не скачалась: %s", e)
        with _lock:
            _state["error"] = f"{type(e).__name__}: {e}"[:200]
    finally:
        with _lock:
            _state["running"] = False


def ensure() -> bool:
    """Запускает скачивание недостающих моделей в фоне. True — скачивание идёт или уже всё есть."""
    todo = missing()
    with _lock:
        if _state["running"]:
            return True
        if not todo:
            return True
        _state.update(running=True, error="", done_mb=0, total_mb=sum(m[2] for m in todo))
    threading.Thread(target=_run, daemon=True, name="models").start()
    return True
