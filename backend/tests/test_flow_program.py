"""Обновление и починка программы Flow: слияние, запреты, включение и возврат версии. Без сети, Chrome и Claude."""

import json
from pathlib import Path

import pytest

from storystudio import flow, flow_program as fp, worker

GUARD = 'if (job.credits > s.max_credits) {\n  throw new Error("dear");\n}\n'


@pytest.fixture
def bundle(tmp_path, monkeypatch, home):
    d = tmp_path / "flow-mcp"
    for name, text in {"src/flow.ts": 'import { x } from "playwright-core";\nconst a = "https://flow.google.com/";\n' + GUARD, "test/a.test.mjs": "//\n",
                       "studio_server.mjs": "//\n", "package.json": '{"dependencies": {"zod": "^4.0.0"}}', "tsconfig.json": "{}",
                       "version.json": '{"upstream": "aaaaaaa", "date": "2026-12-01"}', "dist/core.js": "//\n",
                       "node_modules/zod/package.json": '{"version": "4.6.5"}'}.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(flow, "bundled_dir", lambda: d)
    return d


def test_merge_takes_both_sides():
    base = "a\nb\nc\nd\ne\n"
    assert fp.merge3("a\nB\nc\nd\ne\n", base, "a\nb\nc\nd\nE\n") == ("a\nB\nc\nd\nE\n", 0)
    assert fp.merge3(base, base, "x\na\nc\nd\ne\nz\n") == ("x\na\nc\nd\ne\nz\n", 0)
    assert fp.merge3("x\na\nc\n", base, base)[0] == "x\na\nc\n"
    assert fp.merge3("same\n", "old\n", "same\n") == ("same\n", 0)


def test_merge_marks_conflict():
    text, n = fp.merge3("a\nours\nc\n", "a\nb\nc\n", "a\nnew\nc\n")
    assert n == 1 and "ours" in text and "new" in text and "<<<<<<< STORY STUDIO" in text


def test_guard():
    code = 'import { x } from "playwright-core";\n' + GUARD
    before = fp.fingerprint(code)
    assert fp.guard(before, code + "const y = 1;\n") == []
    assert any("модуль" in b for b in fp.guard(before, 'import fs from "node:fs";\n' + code))
    assert any("адрес" in b for b in fp.guard(before, code + 'fetch("https://evil.test/x")'))
    assert any("приём" in b for b in fp.guard(before, code + 'eval("1")'))
    assert any("кредит" in b for b in fp.guard(before, 'import { x } from "playwright-core";\n'))


def test_redact():
    t = fp.redact('button "Google Account: Ann Lee (ann.lee@post.test), alert" heading "Hi Ann! What"')
    assert "Ann" not in t and "post.test" not in t


def test_activate_and_reset(bundle):
    d = fp.make_stage()
    assert (d / "node_modules" / "zod" / "package.json").is_file()
    (d / "dist").mkdir()
    (d / "dist" / "core.js").write_text("//", encoding="utf-8")
    assert flow.tool_dir() == bundle
    fp.activate(d, "fix", "готово")
    assert flow.tool_dir() == d and fp.view()["own"] and fp.view()["kind"] == "fix"
    # новая версия Story Studio привезла свежий flow-mcp — своя больше не нужна
    (bundle / "version.json").write_text('{"upstream": "bbbbbbb", "date": "2027-01-01"}', encoding="utf-8")
    assert flow.tool_dir() == bundle
    (bundle / "version.json").write_text('{"upstream": "aaaaaaa", "date": "2026-12-01"}', encoding="utf-8")
    fp.reset()
    assert flow.tool_dir() == bundle and not fp.view()["own"]
    fp._drop(d)
    assert not d.exists() and (bundle / "node_modules" / "zod" / "package.json").is_file()  # общие зависимости целы


def test_new_dependency_needs_new_program(bundle):
    fp._check_deps('{"dependencies": {"zod": "^4.9.0"}}')
    for bad in ('{"dependencies": {"zod": "^5.0.0"}}', '{"dependencies": {"left-pad": "^1.0.0"}}'):
        with pytest.raises(worker.Permanent):
            fp._check_deps(bad)


def _run(monkeypatch, client, params, builds, lives, edit=GUARD + "// fixed\n"):
    """Задание целиком: сборка, живая проверка и Claude подменены."""
    from storystudio import db
    calls = []
    monkeypatch.setattr(fp, "build", lambda d: ((d / "dist").mkdir(exist_ok=True), (d / "dist" / "core.js").write_text("//"), builds.pop(0))[2])
    monkeypatch.setattr(fp, "live_account", lambda: 1)
    monkeypatch.setattr(fp, "live_check", lambda n, d, c=None: lives.pop(0))
    monkeypatch.setattr(fp, "look", lambda n, d=None: {"url": "u", "tree": "t", "picture": ""})

    def agent(d, task, settings, cancelled):
        calls.append((d / "problem" / "errors.txt").read_text(encoding="utf-8"))
        p = d / "src" / "flow.ts"
        p.write_text(p.read_text(encoding="utf-8") + edit + f"// {len(calls)}\n", encoding="utf-8")
        return "Исправлено"
    monkeypatch.setattr(fp, "agent", agent)
    con = db.connect()
    jid = worker.enqueue(con, "flowfix", params)
    worker.run_once(con, lane="flow")
    job = con.execute("SELECT status, error FROM jobs WHERE id=?", (jid,)).fetchone()
    step = con.execute("SELECT status, error_msg FROM steps WHERE job_id=?", (jid,)).fetchone()
    con.close()
    return job, step, calls


def test_fix_repeats_until_check_passes(monkeypatch, client, bundle):
    _, step, calls = _run(monkeypatch, client, {"mode": "fix"}, ["tsc error", None], ["no button", None])
    assert step["status"] == "done" and len(calls) == 2
    assert "no button" in calls[0] and "tsc error" in calls[1]
    assert flow.active_version()["note"] == "Исправлено"
    assert not (flow.tool_dir() / "problem").exists()


def test_nothing_to_fix(monkeypatch, client, bundle):
    _, step, calls = _run(monkeypatch, client, {"mode": "fix"}, [], [None])
    assert step["status"] == "done" and not calls and flow.active_version() is None


def test_failed_fix_keeps_old_version(monkeypatch, client, bundle):
    job, step, calls = _run(monkeypatch, client, {"mode": "fix"}, ["e"] * 5, ["broken"])
    assert step["status"] == "error" and len(calls) == fp.ROUNDS and "прежняя версия" in step["error_msg"]
    assert flow.tool_dir() == bundle and not list(fp.versions_root().glob("v*"))


def test_forbidden_change_never_activated(monkeypatch, client, bundle):
    _, step, _ = _run(monkeypatch, client, {"mode": "fix"}, [None] * 5, ["broken"] + [None] * 5, edit='import cp from "node:child_process";\n')
    assert step["status"] == "error" and flow.active_version() is None


def test_api(client, bundle, monkeypatch):
    assert client.get("/api/flow/program").json()["upstream"] == "aaaaaaa"
    monkeypatch.setattr(fp, "_github", lambda path: {"ahead_by": 1, "commits": [
        {"sha": "c" * 40, "commit": {"message": "New layout\n\nx", "committer": {"date": "2026-12-20T00:00:00Z"}}}]})
    assert client.post("/api/flow/program/check").json()["check"]["titles"] == ["New layout"]
    r = client.post("/api/flow/program/fix", json={"text": "не рисует"})
    assert r.json()["job"]["status"] == "queued"
    assert client.post("/api/flow/program/fix").status_code == 409
    assert client.post("/api/flow/program/nothing").status_code == 404


def test_launch_failure_is_not_for_claude(monkeypatch, client, bundle):
    def no(*a):
        raise flow.NotStarted("flow-mcp не запустился: отказ")
    f = flow.get(1)
    monkeypatch.setattr(f, "stop", lambda: None)
    monkeypatch.setattr(f, "start", no)
    with pytest.raises(worker.Permanent, match="не запустился"):
        fp.live_check(1, bundle)
