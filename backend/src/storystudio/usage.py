"""В каких проектах использована история: как главная (projects.story_id) или в сборнике (settings_json → stories)."""

from __future__ import annotations

import sqlite3


def projects_using(con: sqlite3.Connection, sid: str) -> list[str]:
    """Id проектов с этой историей, новые первыми."""
    like = '%"' + sid.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + '"%'
    return [r[0] for r in con.execute(
        "SELECT id FROM projects WHERE story_id=? OR settings_json LIKE ? ESCAPE '\\' ORDER BY updated_at DESC", (sid, like))]
