"""Общее для внешних программ (FFmpeg, ffprobe, Upscayl…): запуск без чёрного окна консоли, длина медиафайла."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

NO_WINDOW = 0x0800_0000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


def probe_duration(path: Path | str, timeout: float = 30) -> float:
    """Длина аудио/видео в секундах по ffprobe; 0.0 — не прочиталась."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
        return float(r.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0
