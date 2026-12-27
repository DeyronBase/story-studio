"""Все русские тексты интерфейса и сообщений сервера → app/src/i18n/source.json (что переводить).

python app/scripts/i18n_extract.py
Шаблоны `…${x}…` и f"…{x}…" становятся «…{0}…». Готовые переводы лежат в app/src/i18n/{uk,en}.json;
скрипт печатает, каких строк там ещё нет.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CYR = re.compile(r"[А-Яа-яЁё]")
OUT = ROOT / "app" / "src" / "i18n"

TS_STR = re.compile(r"""'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`""")
JSX_TEXT = re.compile(r"(?<=[>}])([^<>{}]*[А-Яа-яЁё][^<>{}]*)(?=[<{])")
PY_STR = re.compile(r"""(?<![\w])([rbfRBF]{0,2})("([^"\\\n]|\\.)*"|'([^'\\\n]|\\.)*')""")
SKIP_PY = {"prompts.py", "textclean.py", "hostIdeas.py"}


def tmpl(s: str, expr: re.Pattern[str]) -> str:
    n = iter(range(100))
    return expr.sub(lambda m: "{%d}" % next(n), s)


def from_ts(text: str) -> set[str]:
    out = set()
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(?m)^\s*//.*$|(?<=[;,{}()\s])//[^\n'\"`]*$", "", text)
    for m in TS_STR.finditer(text):
        s = m.group(1) or m.group(2) or m.group(3) or ""
        if m.group(3) is not None:
            s = tmpl(s, re.compile(r"\$\{(?:[^{}]|\{[^{}]*\})*\}"))
        if CYR.search(s):
            out.add(s)
    for m in JSX_TEXT.finditer(text):
        s = re.sub(r"\s+", " ", m.group(1)).strip()
        if re.search(r"[;=`$\[\]'\"]|&&|\?\?", s):  # кусок кода, а не текст
            continue
        if CYR.search(s):
            out.add(s)
    return out


def from_py(text: str) -> set[str]:
    out = set()
    text = re.sub(r'(?s)""".*?"""', "", text)
    text = re.sub(r"(?m)#.*$", "", text)
    for m in PY_STR.finditer(text):
        pre, body = m.group(1).lower(), m.group(2)[1:-1]
        if "f" in pre:
            body = tmpl(body, re.compile(r"\{[^{}]*\}"))
        if CYR.search(body) and "\\n" not in body:
            out.add(body)
    return out


# что сканер не видит: слова внутри вложенных шаблонов и названия стилей из prompts.py (сам он не сканируется)
EXTRA = ["часть", "части", "частей", "с", "кр.", "ГБ", "МБ", "мин"]


def main() -> None:
    src: set[str] = set(EXTRA)
    pr = (ROOT / "backend" / "src" / "storystudio" / "prompts.py").read_text(encoding="utf-8")
    block = pr[pr.index("STYLE_NAMES = {"):pr.index("}", pr.index("STYLE_NAMES = {"))]
    for a, b in re.findall(r'\("([^"]+)", "([^"]+)"\)', block):
        src |= {a, b}
    for p in (ROOT / "app" / "src").rglob("*.ts*"):
        if "i18n" not in p.parts:
            src |= from_ts(p.read_text(encoding="utf-8"))
    for p in (ROOT / "backend" / "src" / "storystudio").rglob("*.py"):
        if p.name not in SKIP_PY:
            src |= from_py(p.read_text(encoding="utf-8"))
    items = sorted(s for s in src if 1 < len(s) < 400)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "source.json").write_text(json.dumps(items, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"строк: {len(items)}")
    for lang in ("uk", "en"):
        f = OUT / f"{lang}.json"
        have = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        miss = [s for s in items if s not in have]
        print(f"{lang}: нет перевода у {len(miss)}")


if __name__ == "__main__":
    main()
