"""SQLite (WAL) с миграциями по PRAGMA user_version. Секреты сюда не пишутся никогда."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import db_path

_DIRECTIONS = [
    ("d1", "Измены и месть обманутых", "#f472b6", 1, ["BestofRedditorUpdates", "survivinginfidelity", "AITAH", "TrueOffMyChest"], ["cheating", "affair", "mistress", "caught", "divorce"], 1000, 800, 0),
    ("d2", "Семейные тайны", "#a78bfa", 1, ["BestofRedditorUpdates", "TrueOffMyChest", "AITAH"], ["DNA", "adopted", "paternity", "secret", "half-sister"], 1000, 800, 0),
    ("d3", "Карма: унижали — получили", "#f87171", 1, ["ProRevenge", "NuclearRevenge", "entitledparents", "AITAH"], ["rich", "poor", "snob", "karma", "looked down"], 800, 1000, 0),
    ("d4", "Истории с работы", "#60a5fa", 0, ["MaliciousCompliance", "antiwork", "talesfromtechsupport"], ["boss", "manager", "HR", "coworker"], 1000, 1500, 0),
    ("d5", "Соседи", "#34d399", 0, ["ProRevenge", "EntitledPeople"], ["neighbor", "HOA", "fence", "property line"], 1200, 1000, 0),
    ("d6", "Наследство и деньги", "#fbbf24", 1, ["BestofRedditorUpdates", "AmItheAsshole", "legaladvice"], ["will", "inheritance", "estate", "lottery"], 1500, 1000, 1),
    ("d7", "Неожиданная развязка", "#22d3ee", 1, ["BestofRedditorUpdates", "EntitledPeople"], ["plot twist", "turns out", "final update"], 1500, 3000, 1),
    # у этих сообществ рейтинги ниже — пороги свои
    ("d8", "Свекровь и родня", "#e879f9", 1, ["JUSTNOMIL", "JUSTNOFAMILY"], ["MIL", "mother-in-law", "husband", "baby"], 800, 300, 0),
    ("d9", "Мистика", "#94a3b8", 1, ["Thetruthishere", "LetsNotMeet", "Paranormal"], ["woods", "cabin", "forest", "grandma"], 800, 80, 0),
]

MIGRATIONS: list[str] = [
    # 1 — базовая схема: настройки, направления, посты, истории, поиски, события
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
    CREATE TABLE directions (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, color TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
        subreddits_json TEXT NOT NULL DEFAULT '[]', keywords_json TEXT NOT NULL DEFAULT '[]', exclude_json TEXT NOT NULL DEFAULT '[]',
        min_words INTEGER NOT NULL DEFAULT 1000, min_upvotes INTEGER NOT NULL DEFAULT 500, require_updates INTEGER NOT NULL DEFAULT 0,
        sort INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE raw_posts (
        id TEXT PRIMARY KEY, source TEXT NOT NULL, subreddit TEXT, author TEXT, title TEXT NOT NULL, body TEXT NOT NULL,
        url TEXT, created_utc INTEGER, score INTEGER, num_comments INTEGER, fetched_at INTEGER NOT NULL,
        last_verified_at INTEGER, deleted INTEGER NOT NULL DEFAULT 0, words INTEGER NOT NULL, simhash TEXT);
    CREATE INDEX raw_posts_author ON raw_posts(author);
    CREATE TABLE stories (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, direction_id TEXT, status TEXT NOT NULL DEFAULT 'new',
        reject_reason TEXT, favorite INTEGER NOT NULL DEFAULT 0, words_total INTEGER NOT NULL DEFAULT 0,
        updates_count INTEGER NOT NULL DEFAULT 0, rights_status TEXT NOT NULL DEFAULT 'unknown',
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
    CREATE INDEX stories_status ON stories(status);
    CREATE TABLE story_parts (
        story_id TEXT NOT NULL REFERENCES stories(id) ON DELETE CASCADE, post_id TEXT NOT NULL REFERENCES raw_posts(id),
        kind TEXT NOT NULL, ord INTEGER NOT NULL, link_confidence REAL, link_reason TEXT, PRIMARY KEY (story_id, post_id));
    CREATE TABLE story_scores (
        story_id TEXT PRIMARY KEY REFERENCES stories(id) ON DELETE CASCADE, model TEXT NOT NULL, axes_json TEXT NOT NULL,
        overall INTEGER NOT NULL, has_resolution INTEGER NOT NULL, summary TEXT, scored_at INTEGER NOT NULL, rubric_version INTEGER NOT NULL);
    CREATE TABLE scan_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, started_at INTEGER NOT NULL, finished_at INTEGER, params_json TEXT NOT NULL,
        funnel_json TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL, error TEXT);
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, project_id TEXT, level TEXT NOT NULL,
        source TEXT NOT NULL, message TEXT NOT NULL, data_json TEXT);
    """,
    # 2 — проекты, задания и шаги очереди (восстановление после сбоя)
    """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY, story_id TEXT REFERENCES stories(id), title TEXT NOT NULL, dir TEXT NOT NULL,
        settings_json TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL, current_stage TEXT,
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, kind TEXT NOT NULL, status TEXT NOT NULL,
        queue_pos INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, heartbeat_at INTEGER,
        worker_pid INTEGER, created_at INTEGER NOT NULL, error TEXT);
    CREATE TABLE steps (
        id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        ord INTEGER NOT NULL, step_key TEXT NOT NULL, tier TEXT NOT NULL, input_hash TEXT,
        status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
        next_retry_at INTEGER, started_at INTEGER, finished_at INTEGER, output_ref TEXT, output_sha256 TEXT,
        error_code TEXT, error_msg TEXT, UNIQUE (job_id, step_key));
    """,
    # 3 — параметры задания хранятся вместе с ним
    """
    ALTER TABLE jobs ADD COLUMN params_json TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE jobs ADD COLUMN title TEXT;
    """,
    # 4 — шаг проекта (0 сценарий … 5 готово), цвет обложки, версии сценария
    """
    ALTER TABLE projects ADD COLUMN step INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE projects ADD COLUMN hue INTEGER NOT NULL DEFAULT 260;
    CREATE TABLE script_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        n INTEGER NOT NULL, author TEXT NOT NULL, note TEXT NOT NULL, path TEXT NOT NULL, words INTEGER NOT NULL,
        checks_json TEXT, created_at INTEGER NOT NULL, UNIQUE (project_id, n));
    """,
    # 5 — быстрая разметка всех историй (Haiku): русский заголовок и кратко, направление по смыслу, быстрая оценка
    """
    ALTER TABLE stories ADD COLUMN title_ru TEXT;
    ALTER TABLE stories ADD COLUMN summary_ru TEXT;
    ALTER TABLE stories ADD COLUMN quick_score INTEGER;
    """,
]

_lock = threading.Lock()


def connect(path: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or db_path(), timeout=15, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=15000")
    return con


def migrate(con: sqlite3.Connection) -> int:
    """Применить недостающие миграции. Каждая — в своей транзакции. Возвращает итоговую версию."""
    with _lock:
        ver = con.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[ver:], start=ver + 1):
            con.execute("BEGIN")
            try:
                for stmt in [s for s in sql.split(";") if s.strip()]:
                    con.execute(stmt)
                if i == 1:
                    _seed_directions(con)
                con.execute(f"PRAGMA user_version={i}")
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        return con.execute("PRAGMA user_version").fetchone()[0]


def _seed_directions(con: sqlite3.Connection) -> None:
    for n, (id_, name, color, on, subs, kws, mw, mu, upd) in enumerate(_DIRECTIONS):
        con.execute(
            "INSERT INTO directions (id,name,color,enabled,subreddits_json,keywords_json,min_words,min_upvotes,require_updates,sort) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (id_, name, color, on, json.dumps(subs), json.dumps(kws, ensure_ascii=False), mw, mu, upd, n),
        )


@contextmanager
def tx(con: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Транзакция с немедленной блокировкой на запись."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def get_setting(con: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = con.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_setting(con: sqlite3.Connection, key: str, value: Any) -> None:
    con.execute(
        "INSERT INTO settings(key,value_json) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
        (key, json.dumps(value, ensure_ascii=False)),
    )
