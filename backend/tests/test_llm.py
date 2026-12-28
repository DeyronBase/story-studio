import json
import subprocess

import pytest

from storystudio import llm

BASE = {"agent": "claude", "agent_model": "opus", "fast_engine": "agent", "api_reserve": True,
        "cheap_ai_base_url": "https://x.test/v1", "cheap_ai_model": "m"}


def test_routing_main_and_fast(fake_keyring):
    used = []
    cli = lambda s, u, m: (used.append(m), llm.Answer("ok", "claude:" + m))[1]
    assert llm.ask("write_script", "s", "u", BASE, cli).engine == "claude:opus"
    assert llm.ask("score_story", "s", "u", BASE, cli).engine == "claude:opus"  # быстрые задачи — тоже Opus
    assert llm.ask("score_story", "s", "u", {**BASE, "agent_model": "sonnet"}, cli).engine == "claude:sonnet"


def test_reserve_api_when_claude_fails(fake_keyring, monkeypatch):
    def broken(s, u, m):
        raise llm.LLMError("лимит")

    monkeypatch.setattr(llm.ai, "chat", lambda *a, **k: "from api")
    with pytest.raises(llm.LLMError):  # ключа API нет — подменять нечем
        llm.ask("score_story", "s", "u", BASE, broken)
    fake_keyring[("StoryStudio", "cheap_ai_key")] = "k"
    a = llm.ask("score_story", "s", "u", BASE, broken)
    assert a.text == "from api" and a.engine == "api:m"
    with pytest.raises(llm.LLMError):  # запасной выключен
        llm.ask("score_story", "s", "u", {**BASE, "api_reserve": False}, broken)


def test_fast_via_api_first(fake_keyring, monkeypatch):
    fake_keyring[("StoryStudio", "cheap_ai_key")] = "k"
    monkeypatch.setattr(llm.ai, "chat", lambda *a, **k: "api")
    cli = lambda s, u, m: llm.Answer("cli", "claude:" + m)
    assert llm.ask("score_story", "s", "u", {**BASE, "fast_engine": "api"}, cli).engine == "api:m"
    assert llm.ask("write_script", "s", "u", {**BASE, "fast_engine": "api"}, cli).engine == "claude:opus"  # главное — всегда агент


def test_claude_cli_command(monkeypatch):
    monkeypatch.setattr(llm.shutil, "which", lambda x: "C:/bin/claude.exe")
    seen = {}

    def runner(cmd, **kw):
        seen["cmd"], seen["input"] = cmd, kw["input"]
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "hi", "total_cost_usd": 0.001}), "")

    a = llm.claude_cli("sys", "long user text", "sonnet", runner=runner)
    assert a.text == "hi" and a.cost_usd == 0.001
    c = seen["cmd"]
    assert c[c.index("--model") + 1] == "sonnet" and c[c.index("--tools") + 1] == "" and "--no-session-persistence" in c and "--strict-mcp-config" in c
    assert seen["input"] == "long user text" and "long user text" not in c  # текст не в командной строке

    err = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, json.dumps({"subtype": "success", "is_error": True, "result": "usage limit"}), "")
    with pytest.raises(llm.LLMError, match="usage limit"):
        llm.claude_cli("s", "u", "sonnet", runner=err)


def test_claude_cli_schema():
    seen = {}

    def runner(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"subtype": "success", "result": "x", "structured_output": {"checks": []}}), "")

    a = llm.claude_cli("s", "u", "sonnet", runner=runner, schema={"type": "object"})
    assert "--json-schema" in seen["cmd"] and json.loads(a.text) == {"checks": []}


def test_claude_cli_schema_retry():
    replies = [{"subtype": "success", "result": "# text", "total_cost_usd": 0.1},
               {"subtype": "success", "result": "x", "structured_output": {"problems": []}, "total_cost_usd": 0.1}]
    calls = []

    def runner(cmd, **kw):
        calls.append(1)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(replies[len(calls) - 1]), "")

    a = llm.claude_cli("s", "u", "opus", runner=runner, schema={"type": "object"})
    assert len(calls) == 2 and json.loads(a.text) == {"problems": []} and abs(a.cost_usd - 0.2) < 1e-9


def test_multiline_rules_reach_claude_whole(monkeypatch):
    """claude.cmd обрезает аргумент на первом переводе строки — правила передаются файлом."""
    import subprocess
    from pathlib import Path
    from storystudio import llm
    monkeypatch.setattr(llm.shutil, "which", lambda n: "claude.cmd")
    seen = {}

    def runner(cmd, **kw):
        assert not any("\n" in a for a in cmd)
        seen["path"] = Path(cmd[cmd.index("--system-prompt-file") + 1])
        seen["text"] = seen["path"].read_text(encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, '{"result": "ok"}', "")
    llm.claude_cli("первая строка\nвторая строка", "u", "opus", runner=runner)
    assert seen["text"] == "первая строка\nвторая строка" and not seen["path"].exists()
