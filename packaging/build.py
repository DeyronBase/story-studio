"""Сборка установщика Story Studio для Windows: python packaging/build.py

1. Сервер (Python) → build/backend (PyInstaller, одна папка с exe).
2. FFmpeg (ffmpeg.exe, ffprobe.exe) → build/backend/ffmpeg — берётся из PATH этого компьютера.
3. flow-mcp (tools/flow-mcp: сборка, исходники, тесты, зависимости с TypeScript) + node.exe → build/flow-mcp.
   Исходники и TypeScript нужны программе: она обновляет и чинит Flow сама (backend/src/storystudio/flow_program.py).
4. Окно (Tauri) + мастер установки Inno Setup 6.7 (packaging/installer) → build/installer/StoryStudio-Setup-<версия>.exe

Модели параллакса в установщик не входят (1,3 ГБ) — программа скачивает их сама при первом запуске.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"


def run(cmd: list[str], cwd: Path) -> None:
    print("›", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True, shell=sys.platform == "win32")


def backend() -> None:
    work = BUILD / "pyi"
    run(["uv", "run", "--with", "pyinstaller", "pyinstaller", "--noconfirm", "--clean",
         "--distpath", str(work / "dist"), "--workpath", str(work / "work"), str(ROOT / "packaging" / "backend.spec")], ROOT / "backend")
    dst = BUILD / "backend"
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(work / "dist" / "storystudio-backend", dst)


def ffmpeg() -> None:
    exe = shutil.which("ffmpeg")
    if not exe:
        sys.exit("ffmpeg не найден в PATH — установите его (например, сборку gyan.dev) и повторите")
    src = Path(exe).parent
    dst = BUILD / "backend" / "ffmpeg"
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy2(src / name, dst / name)
    for doc in ("LICENSE", "LICENSE.txt", "README.txt"):  # лицензия FFmpeg (GPL) едет вместе с ним
        if (src.parent / doc).is_file():
            shutil.copy2(src.parent / doc, dst / doc)


def flow_mcp() -> None:
    src = ROOT / "tools" / "flow-mcp"
    dst = BUILD / "flow-mcp"
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True)
    run(["npm", "run", "build"], src)
    run(["node", "--test", "test/*.test.mjs"], src)
    for name in ("dist", "src", "test", "studio"):
        shutil.copytree(src / name, dst / name)
    for name in ("studio_server.mjs", "package.json", "package-lock.json", "tsconfig.json", "version.json", "LICENSE", "README.md"):
        shutil.copy2(src / name, dst / name)
    from export_source import FLOW_NOTICE
    (dst / "NOTICE.md").write_text(FLOW_NOTICE, encoding="utf-8")
    run(["npm", "ci", "--no-audit", "--no-fund"], dst)
    node = shutil.which("node")
    if not node:
        sys.exit("Node.js не найден — нужен для сборки flow-mcp")
    shutil.copy2(node, dst / "node.exe")


def iscc() -> str:
    """Компилятор Inno Setup 6.7+: из PATH или из стандартных мест установки."""
    import os
    found = shutil.which("ISCC")
    for c in [found or "", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
              r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe"]:
        if c and Path(c).is_file():
            return c
    sys.exit("не найден Inno Setup 6 (ISCC.exe) — установите его с jrsoftware.org")


def installer() -> None:
    """Окно программы (Tauri, без его собственного установщика) + мастер установки Inno Setup с логотипом."""
    run(["npx", "tauri", "build", "--no-bundle"], ROOT / "app")
    run(["node", str(ROOT / "packaging" / "installer" / "art.mjs")], ROOT)
    version = json.loads((ROOT / "app" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))["version"]
    run([iscc(), f"/DAppVersion={version}", str(ROOT / "packaging" / "installer" / "StoryStudio.iss")], ROOT / "packaging" / "installer")
    out = sorted((BUILD / "installer").glob("*.exe"))
    print("\nУстановщик:", out[-1] if out else "не найден")


if __name__ == "__main__":
    steps = sys.argv[1:] or ["backend", "ffmpeg", "flow_mcp", "installer"]
    for s in steps:
        globals()[s]()
