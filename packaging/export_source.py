"""Архив открытого кода: python packaging/export_source.py → build/StoryStudio-source.zip

Берётся только то, что нужно для сборки и работы: app, backend, packaging, flow-mcp (исходники) и иконка.
Без истории Git (в ней имя и почта автора коммитов), без прототипа, заметок исследования, данных пользователя,
node_modules и собранных файлов. В конце архив проверяется на личные данные — найдено что-то, архив не создаётся.
"""

from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "StoryStudio-source.zip"
TRACKED = ["app", "backend", "packaging", "design", "README.md", "LICENSE", ".gitignore", ".gitattributes"]
FLOW = ROOT / "tools" / "flow-mcp"
FLOW_FILES = ["studio_server.mjs", "package.json", "package-lock.json", "tsconfig.json", "version.json", "LICENSE", "README.md", "studio/index.html",
              "GETTING-STARTED.md", "OVERVIEW.md"]

FLOW_NOTICE = """# flow-mcp (сторонний проект)

Источник: https://github.com/GTAI-1/flow-mcp (автор — GTAI-1), лицензия ISC (см. package.json).
Взят с правками для Story Studio; правки помечены в коде комментариями `ASTRA (…)` и `Story Studio (…)`. Запуск из программы —
`studio_server.mjs` (порт, папки и профиль Chrome задаёт сервер Story Studio, см. backend/src/storystudio/flow.py).

Предупреждение автора: автоматическое использование Google Flow может нарушать правила Google — на свой риск.

ISC License

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby
granted, provided that the above copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN
AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
"""

# личное, чего в архиве быть не должно: почта, пути этого компьютера, ключи
BAD = [re.compile(p, re.I) for p in (
    r"[\w.+-]+@(gmail|yandex|mail|outlook|hotmail|icloud)\.\w+",
    r"[A-Z]:[\\/](PROGRAMS|Users[\\/](?!<))",
    r"sk-ant-\w{10,}", r"AIza[0-9A-Za-z_-]{30,}", r"ghp_\w{30,}", r"sk-[A-Za-z0-9]{30,}",
)]
EXTRA_WORDS = sys.argv[1:]  # свои слова для проверки (имя, ник) — передаются при запуске, в файл не пишутся


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *TRACKED], cwd=ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def check(name: str, data: bytes) -> list[str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return []
    hits = [f"{name}: {m.group(0)}" for rx in BAD for m in rx.finditer(text)]
    hits += [f"{name}: {w}" for w in EXTRA_WORDS if w.lower() in text.lower()]
    return hits


def main() -> None:
    files: dict[str, bytes] = {p: (ROOT / p).read_bytes() for p in tracked()}
    for f in FLOW_FILES:
        if (FLOW / f).is_file():
            files[f"tools/flow-mcp/{f}"] = (FLOW / f).read_bytes()
    for p in sorted((FLOW / "src").glob("*.ts")):
        files[f"tools/flow-mcp/src/{p.name}"] = p.read_bytes()
    for p in sorted((FLOW / "test").glob("*.mjs")):
        files[f"tools/flow-mcp/test/{p.name}"] = p.read_bytes()
    files["tools/flow-mcp/NOTICE.md"] = FLOW_NOTICE.encode("utf-8")

    hits = [h for name, data in files.items() for h in check(name, data)]
    if hits:
        print("В архив попали личные данные — архив не создан:\n  " + "\n  ".join(hits[:50]))
        sys.exit(1)
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files.items()):
            z.writestr(f"StoryStudio/{name}", data)
    print(f"{OUT} — файлов {len(files)}, {OUT.stat().st_size / 1e6:.1f} МБ")


if __name__ == "__main__":
    main()
