"""Сценарий: формат, разбор ответа агента, версии на диске.

Формат файла (и ответа агента) — простой Markdown, устойчивее длинного JSON:

    ## hook | Вступление
    Текст части…

    ## intro | Знакомство с героями
    …
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import db

KINDS = ["hook", "intro", "setup", "rising", "twist", "climax", "resolution", "outro"]
HEAD = re.compile(r"^#{1,3}\s*\**\s*([A-Za-z]+)\s*\**\s*\|\s*(.+?)\s*\**\s*$", re.M)


class ScriptFormatError(ValueError):
    pass


def words(text: str) -> int:
    return len(re.findall(r"\b\w[\w'’-]*\b", text))


# служебные пометки агента после текста («---», «**Правки:**» и список) — в озвучку не идут. В рассказе их не бывает:
# формат запрещает разделители и жирный шрифт (реплики с тире «- Привет» разделителем не считаются)
NOTES = re.compile(r"^\s*(?:(?:-\s*){2,}|[*_]{3,}|=+)\s*$|\*\*", re.M)


def strip_notes(text: str) -> str:
    m = NOTES.search(text)
    return (text[:m.start()] if m else text).strip()


def parse(md: str) -> list[dict[str, Any]]:
    md = md.strip()
    md = re.sub(r"^```[a-z]*\n|\n```$", "", md)  # агент иногда оборачивает в ```
    heads = list(HEAD.finditer(md))
    if not heads:
        raise ScriptFormatError("в ответе нет частей вида «## kind | Название»")
    out = []
    for i, h in enumerate(heads):
        kind = h.group(1).lower()
        if kind not in KINDS:
            kind = "rising"
        text = strip_notes(md[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(md)])
        if text:
            out.append({"id": f"s{i + 1}", "kind": kind, "title": h.group(2).strip(), "text": text, "words": words(text)})
    if not out:
        raise ScriptFormatError("все части пустые")
    return out


def split_ready(text: str) -> list[dict[str, Any]]:
    """Свой готовый сценарий — слово в слово. Размеченный «## kind | Название» разбирается как есть;
    простой текст делится по абзацам на части примерно поровну по словам (для сцен и таймкодов)."""
    text = text.strip()
    if HEAD.search(text):
        return parse(text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()] or [text]
    if len(paras) == 1:  # один сплошной абзац — делим по предложениям
        paras = [p for p in re.split(r"(?<=[.!?…])\s+", text) if p]
    total = sum(words(p) for p in paras)
    n = max(1, min(8, len(paras), round(total / 220)))
    groups: list[list[str]] = [[] for _ in range(n)]
    acc = 0
    for p in paras:
        groups[min(n - 1, int(acc * n / max(total, 1)))].append(p)
        acc += words(p)
    groups = [g for g in groups if g]
    kinds = ["hook", *["rising"] * max(0, len(groups) - 2), "resolution"][:len(groups)] if len(groups) > 1 else ["rising"]
    out = []
    for i, g in enumerate(groups):
        t = "\n\n".join(g)
        out.append({"id": f"s{i + 1}", "kind": kinds[i], "title": f"Часть {i + 1}", "text": t, "words": words(t)})
    return out


def render(sections: list[dict[str, Any]]) -> str:
    return "\n\n".join(f"## {s['kind']} | {s['title']}\n\n{s['text'].strip()}" for s in sections) + "\n"


def total_words(sections: list[dict[str, Any]]) -> int:
    return sum(s["words"] for s in sections)


def write_json(path: str | Path, obj: Any) -> None:
    """JSON целиком или никак: пишется во временный файл рядом и подменяет старый — сбой посреди записи файл не портит."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    for i in range(20):  # Windows: файл может быть на миг открыт на чтение (экран) — замена ждёт
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def project_dir(con: sqlite3.Connection, pid: str) -> Path:
    r = con.execute("SELECT dir FROM projects WHERE id=?", (pid,)).fetchone()
    if not r:
        raise KeyError(pid)
    return Path(r[0])


def latest(con: sqlite3.Connection, pid: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM script_versions WHERE project_id=? ORDER BY n DESC LIMIT 1", (pid,)).fetchone()


def save_version(con: sqlite3.Connection, pid: str, sections: list[dict[str, Any]], author: str, note: str,
                 replace_last_user: bool = False) -> int:
    """Новая версия. Ручные правки подряд (в пределах 10 минут) складываются в одну версию.
    Текст чистится (textclean): невидимые символы, экзотические пробелы, длинные тире — в короткие."""
    from .textclean import clean
    sections = [{**s, "text": clean(s.get("text") or ""), "title": clean(s.get("title") or "")} for s in sections]
    folder = project_dir(con, pid) / "script"
    folder.mkdir(parents=True, exist_ok=True)
    last = latest(con, pid)
    now = int(time.time())
    with db.tx(con):
        if replace_last_user and last and last["author"] == "user" and now - last["created_at"] < 600:
            n = last["n"]
            Path(last["path"]).write_text(render(sections), encoding="utf-8")
            con.execute("UPDATE script_versions SET words=?, created_at=?, checks_json=NULL WHERE id=?",
                        (total_words(sections), now, last["id"]))
            return n
        n = (last["n"] if last else 0) + 1
        path = folder / f"v{n}.md"
        path.write_text(render(sections), encoding="utf-8")
        con.execute("INSERT INTO script_versions (project_id,n,author,note,path,words,created_at) VALUES (?,?,?,?,?,?,?)",
                    (pid, n, author, note[:120], str(path), total_words(sections), now))
    return n


def load(con: sqlite3.Connection, pid: str, n: int | None = None) -> tuple[sqlite3.Row, list[dict[str, Any]]] | None:
    r = latest(con, pid) if n is None else con.execute(
        "SELECT * FROM script_versions WHERE project_id=? AND n=?", (pid, n)).fetchone()
    if not r:
        return None
    return r, parse(Path(r["path"]).read_text(encoding="utf-8"))


def set_checks(con: sqlite3.Connection, pid: str, n: int, checks: list[dict[str, Any]]) -> None:
    con.execute("UPDATE script_versions SET checks_json=? WHERE project_id=? AND n=?",
                (json.dumps(checks, ensure_ascii=False), pid, n))


def view(con: sqlite3.Connection, pid: str) -> dict[str, Any] | None:
    got = load(con, pid)
    if not got:
        return None
    row, sections = got
    checks = json.loads(row["checks_json"]) if row["checks_json"] else None
    flags: dict[str, list[str]] = {}
    for c in checks or []:
        if not c.get("ok") and c.get("section"):
            flags.setdefault(c["section"], []).append(c["text"])
    for s in sections:
        s["flags"] = flags.get(s["title"], [])
    versions = [{"n": v["n"], "author": v["author"], "note": v["note"], "words": v["words"], "at": v["created_at"]}
                for v in con.execute("SELECT * FROM script_versions WHERE project_id=? ORDER BY n DESC", (pid,))]
    w = total_words(sections)
    r = con.execute("SELECT settings_json FROM projects WHERE id=?", (pid,)).fetchone()
    code = (json.loads(r[0]) if r and r[0] else {}).get("language", "ru")
    from .prompts import lang
    return {"version": row["n"], "sections": sections, "words": w, "seconds": round(w / lang(code)["wpm"] * 60),
            "checks": checks, "versions": versions}
