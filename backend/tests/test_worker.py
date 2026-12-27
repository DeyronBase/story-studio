import os
import subprocess
import sys
import time
from pathlib import Path

from storystudio import db, worker
from storystudio import demo_job  # noqa: F401  (регистрирует задание demo)
from storystudio.config import data_dir


def _con():
    con = db.connect()
    db.migrate(con)
    return con


def _drain(con, limit=200):
    for _ in range(limit):
        if not worker.run_once(con, sleep=lambda s: None):
            return
    raise AssertionError("очередь не опустела")


def test_runs_all_steps_in_order():
    con = _con()
    jid = worker.enqueue(con, "demo", {"n": 4})
    _drain(con)
    v = worker.job_view(con, jid)
    assert v["status"] == "done" and v["done"] == 4
    runs = (data_dir() / "demo" / str(jid) / "runs.log").read_text().split()
    assert runs == ["step_00", "step_01", "step_02", "step_03"]


def test_transient_error_retries(monkeypatch):
    con = _con()
    jid = worker.enqueue(con, "demo", {"n": 3, "fail_once": "step_01"})
    t = [time.time()]
    monkeypatch.setattr(worker.time, "time", lambda: t[0])
    for _ in range(50):
        worker.run_once(con, sleep=lambda s: t.__setitem__(0, t[0] + s + 1))
        t[0] += 1
        if worker.job_view(con, jid)["status"] == "done":
            break
    v = worker.job_view(con, jid)
    assert v["status"] == "done" and v["steps"][1]["attempts"] == 2
    # следующий шаг не начинается, пока предыдущий ждёт повтора
    runs = (data_dir() / "demo" / str(jid) / "runs.log").read_text().split()
    assert runs == ["step_00", "step_01", "step_01", "step_02"]


def test_recover_redoes_missing_output():
    con = _con()
    jid = worker.enqueue(con, "demo", {"n": 3})
    _drain(con)
    out = Path(con.execute("SELECT output_ref FROM steps WHERE job_id=? AND step_key='step_01'", (jid,)).fetchone()[0])
    out.write_text("испорчено", encoding="utf-8")  # файл изменился — хеш не совпадёт
    con.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,))
    assert worker.recover(con) == 1
    _drain(con)
    runs = (data_dir() / "demo" / str(jid) / "runs.log").read_text().split()
    assert runs.count("step_01") == 2 and runs.count("step_00") == 1


def test_retry_and_pause(monkeypatch):
    con = _con()
    jid = worker.enqueue(con, "demo", {"n": 2})
    worker.set_status(con, jid, "paused")
    assert worker.run_once(con) is False  # на паузе — не трогаем
    worker.set_status(con, jid, "queued")
    _drain(con)
    assert worker.job_view(con, jid)["status"] == "done"


def test_survives_process_kill(home):
    """Главная проверка фазы 1: процесс убит посреди работы → после запуска продолжает с того же шага."""
    con = _con()
    jid = worker.enqueue(con, "demo", {"n": 6, "delay": 0.4})
    con.close()
    script = (
        "import time;from storystudio import db,worker,demo_job;"
        "con=db.connect();worker.recover(con)\n"
        "while worker.run_once(con): pass"
    )
    env = {**os.environ, "STORYSTUDIO_HOME": str(home)}
    p = subprocess.Popen([sys.executable, "-c", script], env=env)
    runs_file = data_dir() / "demo" / str(jid) / "runs.log"
    t0 = time.time()
    while time.time() - t0 < 20 and (not runs_file.exists() or len(runs_file.read_text().split()) < 3):
        time.sleep(0.05)
    p.kill()  # жёсткое убийство, как при падении
    p.wait()
    before = runs_file.read_text().split()
    assert 3 <= len(before) < 6

    p2 = subprocess.run([sys.executable, "-c", script], env=env, timeout=60)
    assert p2.returncode == 0
    con = db.connect()
    v = worker.job_view(con, jid)
    assert v["status"] == "done" and v["done"] == 6
    runs = runs_file.read_text().split()
    # каждый шаг завершён ровно один раз, кроме, может быть, того, что был прерван посередине
    finished_before = [s for s in before if (runs_file.parent / f"{s}.txt").exists()]
    for s in [f"step_{i:02d}" for i in range(6)]:
        assert runs.count(s) in (1, 2)
    assert sum(runs.count(s) == 2 for s in runs) <= 2  # повторился максимум один прерванный шаг
    assert len(finished_before) >= 2


def test_jobs_api_with_live_worker(home, fake_keyring):
    from fastapi.testclient import TestClient

    from storystudio.api import create_app

    from .conftest import TOKEN

    app = create_app(TOKEN)  # с настоящим фоновым потоком
    with TestClient(app, headers={"X-Studio-Token": TOKEN}) as c:
        con = db.connect()
        jid = worker.enqueue(con, "demo", {"n": 3})
        app.state.worker.wake()
        t0 = time.time()
        while time.time() - t0 < 15 and c.get("/api/jobs").json()[0]["status"] != "done":
            time.sleep(0.1)
        j = c.get("/api/jobs").json()[0]
        assert j["id"] == jid and j["status"] == "done" and j["done"] == 3
        assert c.post(f"/api/jobs/{jid}/explode").status_code == 400
        assert c.post("/api/jobs/999/retry").status_code == 404
