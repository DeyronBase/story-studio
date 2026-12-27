"""Очередь и цепочка проекта: восстановление, пауза, отмена, гонка полос, журнал Flow, сеть Lumean/Flow."""

import json
import time

import httpx
import pytest

from storystudio import chain, db, script, worker
from storystudio import demo_job, draw_job, pack_job  # noqa: F401  (регистрируют задания)
from storystudio.config import data_dir


def _con():
    con = db.connect()
    db.migrate(con)
    return con


def _drain(con):
    for _ in range(100):
        if not worker.run_once(con, sleep=lambda s: None):
            return


def _project(con, settings=None):
    pid = f"p{time.time_ns()}"
    d = data_dir() / "projects" / pid
    d.mkdir(parents=True, exist_ok=True)
    con.execute("INSERT INTO projects (id,title,dir,settings_json,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                (pid, "t", str(d), json.dumps(settings or {}), "running", 0, 0))
    return pid, d


def test_recover_skips_finished_jobs_and_repairs_their_steps():
    con = _con()
    jid = worker.enqueue(con, "demo", {"n": 2})
    _drain(con)
    out = con.execute("SELECT output_ref FROM steps WHERE job_id=? ORDER BY ord", (jid,)).fetchone()[0]
    open(out, "w", encoding="utf-8").write("общий файл изменился дальше — это нормально")
    con.execute("UPDATE steps SET status='pending' WHERE job_id=? AND ord=1", (jid,))  # испорчено прежней проверкой
    assert worker.recover(con) == 0
    v = worker.job_view(con, jid)
    assert v["status"] == "done" and v["done"] == 2  # не «0 из 1»


class _Stop:
    """Шаг, который видит паузу или отмену и останавливается."""
    def plan(self, params):
        return [("one", "native")]

    def run(self, ctx):
        worker.set_status(ctx.con, ctx.job_id, ctx.params["to"])
        if ctx.cancelled():
            raise worker.Paused() if ctx.paused() else worker.Transient("остановлено")
        return None


def test_pause_does_not_spend_attempts():
    con = _con()
    worker.register("stop_test", _Stop())
    jid = worker.enqueue(con, "stop_test", {"to": "paused"})
    for _ in range(5):  # пауза много раз — попытки не тратятся, шаг не падает
        con.execute("UPDATE jobs SET status='queued' WHERE id=?", (jid,))
        worker.run_once(con, sleep=lambda s: None)
    st = con.execute("SELECT status, attempts FROM steps WHERE job_id=?", (jid,)).fetchone()
    assert tuple(st) == ("pending", 0)
    assert con.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0] == "paused"


def test_cancelled_job_stays_cancelled_and_unknown_kind_fails():
    con = _con()

    class Boom:
        def plan(self, params): return [("one", "native")]
        def run(self, ctx):
            worker.set_status(ctx.con, ctx.job_id, "cancelled")
            raise RuntimeError("упало после отмены")
    worker.register("boom_test", Boom())
    jid = worker.enqueue(con, "boom_test")
    worker.run_once(con)
    assert con.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0] == "cancelled"
    # вид задания, которого больше нет, — задание падает, очередь не зацикливается
    jid = worker.enqueue(con, "demo", {"n": 1})
    con.execute("UPDATE jobs SET kind='gone' WHERE id=?", (jid,))
    worker.run_once(con)
    assert con.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0] == "failed"


def test_active_ignores_job_with_all_steps_done():
    con = _con()
    pid, _ = _project(con)
    a = worker.enqueue(con, "demo", {"n": 1}, project_id=pid)
    con.execute("UPDATE jobs SET kind='voice' WHERE id=?", (a,))
    assert chain.active(con, pid, ("voice",))
    con.execute("UPDATE steps SET status='done' WHERE job_id=?", (a,))
    con.execute("UPDATE jobs SET status='running' WHERE id=?", (a,))  # последний шаг готов, статус ещё «running»
    assert not chain.active(con, pid, ("voice",))


def test_project_step_only_grows():
    from storystudio.script_job import set_project
    con = _con()
    pid, _ = _project(con)
    set_project(con, pid, "done", "Ролик готов", step=5)
    set_project(con, pid, "review", "Озвучка готова", step=3)
    assert con.execute("SELECT step, status FROM projects WHERE id=?", (pid,)).fetchone()[0] == 5


def test_background_video_counts_as_images_and_after_plan_once():
    con = _con()
    pid, d = _project(con, {"background": "video"})
    script.write_json(d / "plan.json", {"characters": [], "scenes": [{"id": 1, "image": None}]})
    assert chain.images_done(con, pid)
    (d / "plan.json").write_text("{битый", encoding="utf-8")
    pid2, d2 = _project(con)
    (d2 / "plan.json").write_text("{битый", encoding="utf-8")
    assert not chain.images_done(con, pid2)  # битый файл — «не готово», а не падение
    chain.after_plan(con, pid2)
    chain.after_plan(con, pid2)  # повтор задания плана — второй раз ничего не ставится
    assert con.execute("SELECT COUNT(*) FROM jobs WHERE project_id=?", (pid2,)).fetchone()[0] == 3


def test_stages_cast_shows_failed_portraits():
    from storystudio import stages
    con = _con()
    pid, d = _project(con)
    script.write_json(d / "plan.json", {"characters": [{"id": "c1", "name": "Ива", "portrait": None}],
                                         "scenes": [{"id": 1, "image": None}]})
    cast = worker.enqueue(con, "demo", {"only": "cast"}, project_id=pid)
    scenes = worker.enqueue(con, "demo", {"only": "scenes"}, project_id=pid)
    pack = worker.enqueue(con, "demo", {}, project_id=pid)
    con.execute("UPDATE jobs SET kind='draw' WHERE id IN (?,?)", (cast, scenes))
    con.execute("UPDATE jobs SET kind='pack', status='running' WHERE id=?", (pack,))
    con.execute("UPDATE jobs SET status='failed' WHERE id=?", (cast,))
    st = {s["id"]: s["state"] for s in stages.stages(con, pid)}
    assert st["cast"] == "error" and st["scenes"] == "queue"
    assert st["video"] == "todo"  # обложки рисуются после портретов — «Видео» от этого не «идёт»


def test_draw_pause_keeps_flow_orders():
    from storystudio import flow

    class FakeFlow:
        n = 1
        def __init__(self): self.calls = []
        def call(self, m, body=None, timeout=0):
            self.calls.append(m)
            if m == "generate":
                return {"jobs": [{"id": "j1"}]}
            return {"jobs": [{"id": "j1", "status": "running"}]}

    class Ctx:
        def __init__(self, status): self.status = status
        def cancelled(self): return True
        def paused(self): return self.status == "paused"

    f = FakeFlow()
    with pytest.raises(worker.Paused):
        draw_job._draw(f, "p1", [{"prompt": "a"}], Ctx("paused"))
    assert "cancel" not in f.calls and len(flow.ledger_get()) == 1  # заказ живёт, журнал помнит
    with pytest.raises(worker.Transient):
        draw_job._draw(f, "p1", [{"prompt": "a"}], Ctx("cancelled"))
    assert f.calls.count("generate") == 1 and "cancel" in f.calls and flow.ledger_get() == {}


def test_flow_generate_timeout_is_permanent(monkeypatch):
    from storystudio import flow
    f = flow.Flow(1)
    monkeypatch.setattr(f, "ours", lambda: True)
    monkeypatch.setattr(f, "token", lambda: "t")

    def post(*a, **k):
        raise httpx.ReadTimeout("долго")
    monkeypatch.setattr(flow.httpx, "post", post)
    with pytest.raises(worker.Permanent):  # заказ мог уйти — сам не повторяем
        f.call("generate", {})
    with pytest.raises(RuntimeError):
        f.call("wait", {})

    def refused(*a, **k):
        raise httpx.ConnectError("нет")
    monkeypatch.setattr(flow.httpx, "post", refused)
    with pytest.raises(RuntimeError):  # запрос не ушёл — обычная временная ошибка
        f.call("generate", {})


def test_lumean_network_error_is_lumean_error():
    from storystudio import lumean

    def down(req):
        raise httpx.ReadTimeout("долго")
    lu = lumean.Lumean("k", transport=httpx.MockTransport(down))
    with pytest.raises(lumean.LumeanError):
        lu.get_order("1")
    ok = lumean.Lumean("k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"success": True, "data": {}})))
    with pytest.raises(lumean.LumeanError):  # ответ без номера заказа
        ok.create_order("t", "текст", "имя")


def test_write_json_replaces_whole_file(tmp_path):
    p = tmp_path / "a" / "x.json"
    script.write_json(p, {"a": "б"})
    script.write_json(p, {"a": "в"})
    assert json.loads(p.read_text(encoding="utf-8")) == {"a": "в"} and [x.name for x in p.parent.iterdir()] == ["x.json"]
