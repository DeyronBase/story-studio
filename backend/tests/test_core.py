import logging

from fastapi.testclient import TestClient

from storystudio import db, logs
from storystudio.config import db_path

from .conftest import TOKEN


def test_health_and_db_created(client, home):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"]
    assert db_path().exists() and str(db_path()).startswith(str(home))


def test_migrations_idempotent_and_wal(home):
    con = db.connect()
    assert db.migrate(con) == len(db.MIGRATIONS)
    assert db.migrate(con) == len(db.MIGRATIONS)  # повторный запуск ничего не ломает
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    names = [r[0] for r in con.execute("SELECT name FROM directions ORDER BY sort")]
    assert names[0] == "Измены и месть обманутых" and len(names) == 9


def test_token_required(client):
    from storystudio.api import create_app

    raw = TestClient(create_app(TOKEN))
    assert raw.get("/api/settings").status_code == 401
    assert raw.get("/api/settings", headers={"X-Studio-Token": "wrong"}).status_code == 401
    assert client.get("/api/settings").status_code == 200


def test_settings_roundtrip_and_validation(client):
    assert client.get("/api/settings").json()["agent"] == "claude"
    r = client.put("/api/settings", json={"agent": "codex", "flow_inflight": 5})
    assert r.status_code == 200 and r.json()["agent"] == "codex" and r.json()["flow_inflight"] == 5
    assert client.put("/api/settings", json={"nope": 1}).status_code == 400
    assert client.put("/api/settings", json={"keep_awake": 1}).status_code == 400
    assert client.put("/api/settings", json={"flow_inflight": True}).status_code == 400


def test_secrets_never_returned(client, fake_keyring):
    assert client.get("/api/secrets").json()["reddit_client_secret"] is False
    assert client.put("/api/secrets/reddit_client_secret", json={"value": "  s3cr3t-value  "}).status_code == 200
    body = client.get("/api/secrets").text
    assert "s3cr3t" not in body and client.get("/api/secrets").json()["reddit_client_secret"] is True
    assert fake_keyring[("StoryStudio", "reddit_client_secret")] == "s3cr3t-value"
    assert client.put("/api/secrets/whatever", json={"value": "x"}).status_code == 404
    assert client.put("/api/secrets/cheap_ai_key", json={"value": "   "}).status_code == 400
    assert client.delete("/api/secrets/reddit_client_secret").json() == {"set": False}
    assert client.delete("/api/secrets/reddit_client_secret").status_code == 200  # повторное удаление не падает


def test_secrets_not_in_db(client, home):
    client.put("/api/secrets/lumean_api_key", json={"value": "lumean-very-secret"})
    raw = db_path().read_bytes() + (db_path().with_suffix(".db-wal").read_bytes() if db_path().with_suffix(".db-wal").exists() else b"")
    assert b"lumean-very-secret" not in raw


def test_log_masking(home, caplog):
    logs.remember_secret("abcd-1234-zzzz")
    assert "abcd" not in logs.mask("key is abcd-1234-zzzz")
    assert "hunter2" not in logs.mask('password="hunter2"')
    assert "XYZ" not in logs.mask("Authorization: Bearer XYZ")
    assert "sk-" in logs.mask("sk-abcdefghijklmnop") and "abcdefghijklmnop" not in logs.mask("sk-abcdefghijklmnop")
    log = logs.setup()
    log.info("client_secret=topsecretvalue")
    try:
        raise RuntimeError("api_key=tracebacksecret abcd-1234-zzzz")
    except RuntimeError:
        log.exception("сбой")
    for h in log.handlers:
        h.flush()
    text = (home / "logs" / "backend.log").read_text(encoding="utf-8")
    assert "topsecretvalue" not in text and "client_secret=•••" in text
    assert "Traceback" in text and "tracebacksecret" not in text and "abcd-1234-zzzz" not in text  # трассировка тоже маскируется
    for h in list(log.handlers):
        h.close()
        log.removeHandler(h)
    logging.getLogger("storystudio").handlers.clear()


def test_directions_crud(client):
    ds = client.get("/api/directions").json()
    assert len(ds) == 9 and ds[0]["subreddits"][0] == "BestofRedditorUpdates"
    r = client.patch("/api/directions/d1", json={"enabled": False, "subreddits": ["r/AITA_x", "AITA_x", "TIFU"], "keywords": [" a  b ", "A B", ""]})
    assert r.status_code == 200
    d = r.json()
    assert d["enabled"] is False and d["subreddits"] == ["AITA_x", "TIFU"] and d["keywords"] == ["a b"]
    assert client.patch("/api/directions/d1", json={"subreddits": ["bad name!"]}).status_code == 400
    assert client.patch("/api/directions/zzz", json={"enabled": True}).status_code == 404
    new = client.post("/api/directions", json={"name": "Свадьбы", "subreddits": ["weddingshaming"]}).json()
    assert new["id"] == "d10" and new["enabled"] is True
    assert client.delete("/api/directions/d10").json() == {"ok": True}
    assert len(client.get("/api/directions").json()) == 9


def test_connections_shape(client, monkeypatch):
    from storystudio import connections

    monkeypatch.setattr(connections, "_version", lambda cmd, pattern=None: None)
    items = {c["id"]: c for c in client.get("/api/connections").json()}
    assert items["claude"]["status"] == "warn" and items["reddit"]["status"] == "ok" and "архив" in items["reddit"]["detail"]
    assert items["ffmpeg"]["status"] == "warn" and "монтаж" in items["ffmpeg"]["detail"]  # FFmpeg обязателен
    client.put("/api/secrets/reddit_client_id", json={"value": "id123"})
    client.put("/api/secrets/reddit_client_secret", json={"value": "sec123"})
    assert {c["id"]: c for c in client.get("/api/connections").json()}["reddit"]["status"] == "ok"


def test_limits_honest(client, home):
    """Свои аккаунты Flow (не ASTRA): кредиты считаются только по включённым, почта наружу не отдаётся."""
    from storystudio import flow
    items = {i["id"]: i for i in client.get("/api/limits").json()}
    assert items["claude"]["value"] == "—" and items["flow"]["sub"] == "нет аккаунтов"
    import json as _j
    import time as _t
    from storystudio import llm
    llm._parse_output(chr(10).join([_j.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": {
        "five_hour": {"utilization": 0.42, "resetsAt": _t.time() + 3600}, "seven_day": {"utilization": 0.1, "resetsAt": _t.time() + 86400}}}}),
        _j.dumps({"type": "result", "subtype": "success", "result": "ok"})]))
    c = {i["id"]: i for i in client.get("/api/limits").json()}["claude"]
    assert c["value"] == "42%" and c["pct"] == 42 and "неделя 10%" in c["sub"]
    flow.save_accounts([{"n": 1, "on": True, "credits": 1000, "check": "ok", "email": "x@y.z"},
                        {"n": 2, "on": True, "credits": 500, "check": "ok"}, {"n": 3, "on": False, "credits": 900}])
    f = {i["id"]: i for i in client.get("/api/limits").json()}["flow"]
    assert f["value"] == "1 500" and f["sub"] == "на 2 аккаунтах" and f["pct"] == 75
    acc = client.get("/api/flow/accounts").json()["accounts"]
    assert len(acc) == 3 and "email" not in str(acc) and "x@y.z" not in str(acc)
    assert client.post("/api/flow/accounts/9/check").status_code == 404


def test_setup_state(client):
    st = client.get("/api/setup").json()
    assert set(st) >= {"claude", "flow", "lumean", "voice", "host", "ready", "dismissed", "language"}
    assert st["voice"] is False and st["ready"] is False and st["language"] == "ru"
