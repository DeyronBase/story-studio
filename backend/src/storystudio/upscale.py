"""Upscale картинок Flow через Upscayl (Real-ESRGAN, ncnn-vulkan — на видеокарте, локально).

Как в ASTRA (решение пользователя): у программы своя копия Upscayl — движок и модели берутся ОДИН раз из установленного
Upscayl (ничего не скачивается) в <папка данных>/tools/upscayl; в установщик она войдёт целиком. Каждая картинка из Flow
меньше нужного размера увеличивается сразу после скачивания; исходник остаётся рядом в папке _orig. Выключается
в «Настройки → Видео» (для слабых компьютеров); нет Upscayl — картинка остаётся как есть.

Модель по умолчанию — Real-ESRGAN x4plus (лицензия BSD-3, можно вшивать в установщик). UltraSharp/Remacri/UltraMix —
сообщество, лицензии некоммерческие (CC BY-NC-SA): в свою копию НЕ копируются и в установщик не попадают.
ВНИМАНИЕ: лицензию самого движка upscayl-bin (и её условия на распространение) проверить до выпуска установщика.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path

from .config import data_dir
from .procs import NO_WINDOW

log = logging.getLogger("storystudio.upscale")
BINARY = "upscayl-bin.exe" if os.name == "nt" else "upscayl-bin"
# только Real-ESRGAN (BSD-3): Remacri, UltraMix и UltraSharp — некоммерческая лицензия, а канал монетизируется
MODELS = {"realesrgan-x4plus": "Real-ESRGAN x4plus (лучше всего)", "realesrgan-x4fast": "Real-ESRGAN x4 fast (быстрее)"}
DEFAULT_MODEL = "realesrgan-x4plus"
NEED_W = 2400  # картинке на кадре 1920 с запасом под наезд и параллакс нужно ~2200 px; от 2400 — уже хватает
_GPU = threading.BoundedSemaphore(2)  # не больше двух Upscayl одновременно на видеокарте


FREE_MODELS = ("realesrgan",)  # модели с разрешающей лицензией (Real-ESRGAN, BSD-3) — только их копируем к себе


def sources() -> list[Path]:
    """Где искать установленный Upscayl: стандартные места установки (для всех пользователей и для одного)."""
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Upscayl" / "resources"
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Upscayl" / "resources"
    return [pf, local]


def home() -> Path:
    return data_dir() / "tools" / "upscayl"


def bundle() -> Path | None:
    """Своя копия Upscayl: движок и модели Real-ESRGAN из установленного Upscayl (один раз; некоммерческие — нет)."""
    own = home() / "bin" / BINARY
    if own.is_file() and any((home() / "models").glob("*.param")):
        return own
    src = next((s for s in sources() if (s / "bin" / BINARY).is_file()), None)
    if src is None:
        return own if own.is_file() else None
    try:
        shutil.copytree(src / "bin", home() / "bin", dirs_exist_ok=True)
        (home() / "models").mkdir(parents=True, exist_ok=True)
        for f in (src / "models").glob("*.*"):
            if f.is_file() and f.name.lower().startswith(FREE_MODELS):
                shutil.copyfile(f, home() / "models" / f.name)
    except OSError as e:
        log.warning("Upscayl не скопировался: %s", e)
        return None
    return own if own.is_file() else None


def models() -> list[str]:
    d = home() / "models"
    have = {p.stem for p in d.glob("*.param")} if d.exists() else set()
    return [m for m in MODELS if m in have]


def width_of(path: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    try:
        return int(r.stdout.strip().split()[0])
    except (ValueError, IndexError):
        return 0


def upscale(path: Path, model: str = DEFAULT_MODEL, scale: int = 2) -> bool:
    """Увеличить картинку на месте (исходник — в _orig рядом). True — увеличена."""
    binary = bundle()
    if binary is None:
        return False
    if model not in models():
        model = DEFAULT_MODEL if DEFAULT_MODEL in models() else (models() or [""])[0]
        if not model:
            return False
    out = path.with_name(f"{path.stem}.up{path.suffix}")
    kind = "png" if path.suffix.lower() == ".png" else "jpg"
    err = ""
    for _ in range(2):  # неудача — ещё раз (видеокарту делят Chrome Flow и монтаж)
        with _GPU:
            try:
                r = subprocess.run([str(binary), "-i", str(path), "-o", str(out), "-s", str(scale), "-m", str(binary.parent.parent / "models"),
                                    "-n", model, "-f", kind], capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace",
                                   creationflags=NO_WINDOW)
                err = "" if r.returncode == 0 else (r.stderr or "")[-200:]
            except (OSError, subprocess.TimeoutExpired) as e:
                err = str(e)
        if not err and out.is_file() and out.stat().st_size > 0:
            orig = path.parent / "_orig"
            orig.mkdir(exist_ok=True)
            shutil.copyfile(path, orig / path.name)
            out.replace(path)
            return True
    log.warning("Upscayl: %s не увеличена — %s", path.name, err)
    out.unlink(missing_ok=True)
    return False


def after_draw(path: Path, settings: dict) -> bool:
    """Вызывается сразу после того, как картинка Flow легла в проект."""
    if not settings.get("upscale_images", True) or not path.is_file():
        return False
    w = width_of(path)
    if w and w >= NEED_W:
        return False
    scale = 4 if w and w * 2 < NEED_W * 0.85 else 2
    model = str(settings.get("upscale_model") or DEFAULT_MODEL)
    return upscale(path, model if model in MODELS else DEFAULT_MODEL, scale)
