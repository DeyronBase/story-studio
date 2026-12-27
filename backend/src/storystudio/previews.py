"""Короткие примеры для выбора в «Оформлении» (по наведению мыши): движение камеры и режимы фона.

Делаются один раз из образцов стилей (бесплатно, локально) в <папка данных>/styles/previews; 640×360, 4–6 с.
Пример видео-петли фона — настоящая петля из любого проекта, если она уже есть.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .config import data_dir
from .procs import NO_WINDOW

W, H, FPS = 640, 360, 30
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart"]


def _dir() -> Path:
    d = data_dir() / "styles" / "previews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _samples() -> list[Path]:
    d = data_dir() / "styles" / "samples"
    order = ["cine", "drama", "noir", "romance", "doc", "illu"]
    files = sorted(d.glob("*.*")) if d.exists() else []
    return sorted([f for f in files if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")],
                  key=lambda f: order.index(f.stem) if f.stem in order else 99)


def _ff(args: list[str]) -> bool:
    """FFmpeg; последний аргумент — файл результата. Не вышло — недоделанный файл удаляется (иначе он сочтётся готовым)."""
    ok = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True,
                        creationflags=NO_WINDOW).returncode == 0
    if not ok:
        Path(args[-1]).unlink(missing_ok=True)
    return ok


def _zoom(img: Path, out: Path, seconds: float = 4, inward: bool = True) -> bool:
    fr = int(seconds * FPS)
    z = f"1+0.12*on/{fr}" if inward else f"1.12-0.12*on/{fr}"
    return _ff(["-i", str(img), "-vf", f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
                f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={fr}:s={W}x{H}:fps={FPS}", "-frames:v", str(fr), *ENC, str(out)])


def _parallax(img: Path, out: Path, move: str, seconds: float = 4) -> bool:
    try:
        from . import parallax
        parallax.render(img, out, seconds, move, FPS, W, H, ENC[:6], strength=1.3)
        return out.exists()
    except Exception:  # noqa: BLE001 — нет модели глубины — пример наезда
        out.unlink(missing_ok=True)
        return _zoom(img, out, seconds)


def _slideshow(imgs: list[Path], out: Path, para: bool) -> None:
    d = out.parent
    parts = []
    for i, img in enumerate(imgs):
        q = d / f"_part{i}.mp4"
        ok = _parallax(img, q, ["push", "left", "right"][i % 3], 2.4) if para else _zoom(img, q, 2.4, inward=i % 2 == 0)
        if ok:
            parts.append(q)
    if len(parts) >= 2:
        ins = [a for q in parts for a in ("-i", str(q))]
        chain, prev, off = [], "[0:v]", 0.0
        for i in range(1, len(parts)):
            off += 2.4 - 0.5
            o = f"[x{i}]" if i < len(parts) - 1 else "[v]"
            chain.append(f"{prev}[{i}:v]xfade=transition=fade:duration=0.5:offset={off:.2f}{o}")
            prev = o
        _ff([*ins, "-filter_complex", ";".join(chain), "-map", "[v]", *ENC, str(out)])
    for q in parts:
        q.unlink(missing_ok=True)


def thumb(video: Path) -> str | None:
    """Кадр из своего видеофайла — для карточки в «Оформлении»."""
    import hashlib
    key = hashlib.sha1(str(video).encode("utf-8")).hexdigest()[:12]
    p = _dir() / f"own-{key}.jpg"
    if not p.exists():
        _ff(["-ss", "1", "-i", str(video), "-frames:v", "1", "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", str(p)])
    return f"styles/previews/{p.name}" if p.exists() else None


def ensure() -> dict[str, str | None]:
    """Пути примеров (для /api/files/styles/previews/...); недостающие делаются сейчас."""
    d = _dir()
    imgs = _samples()
    out: dict[str, str | None] = {}

    def rel(name: str) -> str:
        return f"styles/previews/{name}"

    # примеры с параллаксом сделаны прежним алгоритмом — удаляются и делаются заново
    from . import parallax
    stamp = d / "parallax.version"
    if not stamp.exists() or stamp.read_text(encoding="utf-8").strip() != str(parallax.VERSION):
        for name in ("camera_parallax.mp4", "bg_images.mp4"):
            (d / name).unlink(missing_ok=True)
        stamp.write_text(str(parallax.VERSION), encoding="utf-8")
    if imgs:
        jobs = {
            "camera_parallax.mp4": lambda p: _parallax(imgs[0], p, "right"),
            "camera_zoom.mp4": lambda p: _zoom(imgs[0], p),
        }
        for name, make in jobs.items():
            p = d / name
            if p.exists() or make(p):
                out[name.split(".")[0]] = rel(name)
        # «картинки сцен»: три картинки сменяют друг друга с растворением — с параллаксом и с наездом
        for name, para in (("bg_images", True), ("bg_images_zoom", False)):
            p = d / f"{name}.mp4"
            if not p.exists():
                _slideshow(imgs[:3], p, para)
            if p.exists():
                out[name] = rel(f"{name}.mp4")
    # видео-петля — настоящая из проекта, если уже заказывалась
    p = d / "bg_loop.mp4"
    if not p.exists():
        src = next(iter(sorted((data_dir() / "projects").glob("*/bg/loop-bg*.mp4"))), None) if (data_dir() / "projects").exists() else None
        if src:
            _ff(["-i", str(src), "-t", "6", "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", *ENC, str(p)])
    out["bg_loop"] = rel("bg_loop.mp4") if p.exists() else None
    out["bg_mixed"] = out.get("bg_images")
    out["bg_mixed_zoom"] = out.get("bg_images_zoom")
    out["poster"] = f"styles/samples/{imgs[0].name}" if imgs else None
    return out


def clear() -> None:
    shutil.rmtree(_dir(), ignore_errors=True)
