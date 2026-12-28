import json

import pytest

from storystudio import db, llm, script, worker

SCRIPT = """## hook | Вступление

Three days before her wedding, Ivy watched her sister raise a glass.

## setup | Ситуация

The wedding had been planned for fourteen months. Ivy lent Dana twenty thousand dollars.

## resolution | Развязка

Dad paid Ivy back the same night.

## outro | Финал

Would you have read the contract out loud?
"""


@pytest.fixture
def fake_claude(monkeypatch):
    calls = []

    def cli(system, user, model, **kw):
        calls.append((model, system[:40]))
        if "fact-check" in system:
            return llm.Answer("ok\nPROBLEM | numbers | Ivy lent Dana twenty thousand dollars | В оригинале 20 тысяч, проверьте сумму", "claude:" + model)
        if "INSTRUCTION:" in user:
            return llm.Answer(SCRIPT.replace("Three days", "Two days"), "claude:" + model)
        return llm.Answer("```markdown\n" + SCRIPT + "\n```", "claude:" + model)

    monkeypatch.setattr(llm, "claude_cli", cli)
    return calls


def drain(n=30):
    con = db.connect()
    for _ in range(n):
        if not worker.run_once(con, sleep=lambda s: None):
            break


def make_story(client):
    client.put("/api/settings", json={"voice_template": "t-test"})  # без голоса проект не создаётся
    return client.post("/api/stories/import", json={"title": "Sister loan", "text": "My sister borrowed 20k. " * 100}).json()["id"]


def test_parse_and_render():
    secs = script.parse("```\n" + SCRIPT + "```")
    assert [s["kind"] for s in secs] == ["hook", "setup", "resolution", "outro"] and secs[1]["title"] == "Ситуация"
    assert script.parse(script.render(secs))[0]["text"] == secs[0]["text"]
    loose = script.parse("## Hook | Вступление\ntext one\n\n### **setup | Ситуация**\ntext two")
    assert [x["kind"] for x in loose] == ["hook", "setup"] and loose[1]["title"] == "Ситуация"
    with pytest.raises(script.ScriptFormatError):
        script.parse("just some text")


def test_project_flow(client, fake_claude):
    sid = make_story(client)
    p = client.post("/api/projects", json={"reviewScript": True, "storyId": sid, "length": "12"}).json()
    assert p["status"] == "waiting" and p["step"] == 0
    assert client.get(f"/api/stories/{sid}").json()["status"] == "in_production"
    assert client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).status_code == 400  # второй проект по той же истории

    drain()
    p = client.get(f"/api/projects/{p['id']}").json()
    assert p["status"] == "review" and p["note"] == "Сценарий ждёт проверки"
    assert [m for m, _ in fake_claude] == ["opus", "opus", "opus"]  # сценарий, очеловечивание, проверка — всё Opus  # всё делает Opus
    s = client.get(f"/api/projects/{p['id']}/script").json()
    assert s["version"] == 1 and len(s["sections"]) == 4 and s["words"] > 20
    assert s["sections"][1]["flags"] == ["В оригинале 20 тысяч, проверьте сумму"]

    # ручная правка: две подряд — одна версия
    secs = s["sections"]
    secs[0]["text"] = "Edited hook."
    client.put(f"/api/projects/{p['id']}/script", json={"sections": secs})
    secs[0]["text"] = "Edited hook again."
    s2 = client.put(f"/api/projects/{p['id']}/script", json={"sections": secs}).json()
    assert s2["version"] == 2 and s2["sections"][0]["text"] == "Edited hook again." and len(s2["versions"]) == 2

    # правка через Claude
    assert client.post(f"/api/projects/{p['id']}/script/edit", json={"instruction": "Сделай короче"}).status_code == 200
    assert client.post(f"/api/projects/{p['id']}/script/edit", json={"instruction": "Ещё раз"}).status_code == 409  # занято
    drain()
    s3 = client.get(f"/api/projects/{p['id']}/script").json()
    assert s3["version"] == 3 and s3["sections"][0]["text"].startswith("Two days") and s3["versions"][0]["note"].startswith("Сделай короче")

    # возврат к первой версии
    s4 = client.post(f"/api/projects/{p['id']}/script/revert", json={"n": 1}).json()
    assert s4["version"] == 4 and s4["sections"][0]["text"].startswith("Three days") and s4["checks"]

    a = client.post(f"/api/projects/{p['id']}/script/approve").json()
    assert a["step"] == 1 and a["status"] == "waiting"
    assert [x["id"] for x in client.get("/api/projects").json()] == [p["id"]]


def test_failure_shows_and_retry(client, monkeypatch, fake_claude):
    sid = make_story(client)

    def broken(system, user, model, **kw):
        raise llm.LLMError("Claude Code не установлен")

    monkeypatch.setattr(llm, "claude_cli", broken)
    p = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()
    drain()
    v = client.get(f"/api/projects/{p['id']}").json()
    assert v["status"] == "failed" and "не установлен" in v["note"]
    monkeypatch.setattr(llm, "claude_cli", lambda s, u, m, **kw: llm.Answer(SCRIPT if "fact-check" not in s else 'NO PROBLEMS', "claude:" + m))
    client.post(f"/api/projects/{p['id']}/retry")
    drain()
    assert client.get(f"/api/projects/{p['id']}").json()["status"] == "review"


def test_write_step_not_duplicated_after_crash(client, fake_claude):
    """Сбой после того, как агент уже записал v1: повтор шага не пишет сценарий второй раз."""
    sid = make_story(client)
    p = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()
    con = db.connect()
    worker.run_once(con)  # source
    worker.run_once(con)  # write
    con.execute("UPDATE steps SET status='running' WHERE step_key='write'")  # как будто упали до отметки «готово»
    worker.recover(con)
    drain()
    assert sum(1 for _, sys_ in fake_claude if sys_.startswith("You are the head writer")) == 1
    assert client.get(f"/api/projects/{p['id']}/script").json()["version"] == 1


def test_build_checks():
    from storystudio.script_job import build_checks
    secs = script.parse(SCRIPT)
    ans = "Section 1 ok.\n\nPROBLEM | invented | **Dad paid Ivy back the same night** | Отец не платил в ту же ночь\n"

    c = build_checks(ans, secs, 300, (1600, 1900))
    assert [x["ok"] for x in c] == [False, True, True, True, False]
    assert c[0] == {"ok": False, "text": "Отец не платил в ту же ночь", "section": "Развязка"}
    assert c[4]["text"] == "Длина 300 слов, нужно 1600–1900"
    assert build_checks("All good.\nNO PROBLEMS", secs, 1700, (1600, 1900)) == [{"ok": True, "text": t, "section": None} for t in
        ["Нет выдуманных фактов", "Хронология совпадает с историей", "Имена и числа совпадают", "Нет повторов", "Длина в норме"]]
    assert build_checks("no json", secs, 1, (1, 2)) is None


def test_narration_style(client):
    from storystudio import prompts
    from storystudio.script_job import narration_person
    assert "THIRD person" in prompts.write_system("20") and "Move the story to Russia" in prompts.write_system("20")
    assert "Добро пожаловать на канал «Тест»" in prompts.write_user("t", "s", "20", "third", True, "Тест")
    assert "на канал" not in prompts.write_system("20") and "No prayers" in prompts.write_system("20")  # без названия канала — без него
    assert "FIRST person" in prompts.write_system("20", "first") and "Keep the setting" in prompts.write_system("20", "third", False)
    con = db.connect()
    sid = make_story(client)
    con.execute("UPDATE stories SET direction_id='d9' WHERE id=?", (sid,))  # «Мистика»
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    assert narration_person(con, pid) == "first"
    con.execute("UPDATE stories SET direction_id='d2' WHERE id=?", (sid,))
    assert narration_person(con, pid) == "third"


def test_parse_plan():
    from storystudio.plan_job import parse_plan
    secs = script.parse(SCRIPT)
    ans = 'Вот план:\n```json\n' + json.dumps({"characters": [{"name": "Ива", "portrait_prompt": "portrait"}],
        "scenes": [{"section": "Ситуация", "title": "a", "prompt": "p1", "chars": ["Ива"], "shot": "Крупный"},
                   {"section": "нет такой", "title": "b", "prompt": "p2", "shot": "странный"},
                   {"title": "c", "prompt": "p3"}]}, ensure_ascii=False) + '\n```'
    p = parse_plan(ans, secs)
    assert p["characters"][0]["id"] == "c1" and [s["id"] for s in p["scenes"]] == [1, 2, 3]
    assert p["scenes"][1]["section"] == "Ситуация" and p["scenes"][1]["shot"] == "Средний"
    assert "title" not in p
    assert parse_plan(ans.replace('{"characters"', '{"title": " «Сын и счёт матери». ", "characters"'), secs)["title"] == "Сын и счёт матери"
    with pytest.raises(ValueError):
        parse_plan('{"characters": [], "scenes": []}', secs)


def test_flow_generation_settings():
    from storystudio.flow import image_opts, video_opts
    from storystudio.routes.system import DEFAULTS
    # фон — Veo 3.1 Lite (дешевле), ведущий — Omni в 1080p; картинки: сцены — Nano Banana 2.1, ведущий — Nano Banana 3
    bg = video_opts(DEFAULTS)
    assert bg["model"] == "Veo 3.1 - Lite" and bg["resolution"] == "720p" and bg["duration"] == 8 and bg["max_credits"] == 30
    host = video_opts(DEFAULTS, host=True)
    assert host["model"] == "Omni" and host["resolution"] == "720p" and host["download_quality"] == "upscaled" and host["duration"] == 8
    veo = video_opts({**DEFAULTS, "flow_video_model": "veo_31_fast", "flow_aspect": "9:16"})
    assert veo["model"] == "Veo 3.1 - Lite" and veo["resolution"] == "720p" and veo["aspect_ratio"] == "9:16"  # фон — только Veo 3.1 Lite
    assert image_opts(DEFAULTS)["model"] == "Nano Banana 2.1" and image_opts(DEFAULTS, host=True)["model"] == "Nano Banana 3"
    assert image_opts({**DEFAULTS, "flow_image_model": "nano_banana_2"})["model"] == "Nano Banana 2.1"  # старое значение
    assert image_opts({**DEFAULTS, "flow_image_model": "nano_banana_pro"})["model"] == "Nano Banana 3"  # Pro ушла из Flow


def test_files_only_inside_own_folder(client, fake_claude):
    from storystudio.config import data_dir
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    d = data_dir() / "projects" / pid
    (d / "cast").mkdir(parents=True, exist_ok=True)
    (d / "cast" / "c1.png").write_bytes(b"PNG")
    (d / "plan.json").write_text(json.dumps({"characters": [{"id": "c1", "name": "Ива", "role": "героиня", "portrait": "cast/c1.png"}],
                                             "scenes": [{"id": 1, "chars": ["Ива"]}, {"id": 2, "chars": []}]}, ensure_ascii=False), encoding="utf-8")
    tok = client.headers["X-Studio-Token"]
    assert client.get(f"/api/files/projects/{pid}/cast/c1.png", params={"t": tok}).content == b"PNG"
    assert client.get(f"/api/files/projects/{pid}/cast/c1.png", params={"t": "wrong"}).status_code == 401
    assert client.get(f"/api/files/projects/{pid}/..%2F..%2Fstorystudio.db", params={"t": tok}).status_code == 404
    # имя папки — только буквы, цифры, «_» и «-»: ни «..», ни диска «C:»
    (data_dir() / "database" / "x.txt").write_text("secret", encoding="utf-8")
    for bad in ("..%2Fdatabase", "..", "C:", "C%3A", "%2E%2E"):
        r = client.get(f"/api/files/projects/{bad}/x.txt", params={"t": tok})
        assert r.status_code == 404 and b"secret" not in r.content, bad
    assert client.get("/api/files/projects/../database/x.txt", params={"t": tok}).status_code == 404
    assert client.get("/api/resources/hosts").json() == []


def test_plan_edits_and_draw_options(client, fake_claude):
    from storystudio.config import data_dir
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    assert client.post(f"/api/projects/{pid}/draw", json={}).status_code == 400  # плана ещё нет
    d = data_dir() / "projects" / pid
    (d / "plan.json").write_text(json.dumps({"characters": [{"id": "c1", "name": "Ива", "look": "a"}],
                                             "scenes": [{"id": 1, "prompt": "old prompt text", "chars": []}]}), encoding="utf-8")
    p = client.patch(f"/api/projects/{pid}/plan/characters/c1", json={"look": "новая внешность"}).json()
    assert p["characters"][0]["look"] == "новая внешность"
    p = client.patch(f"/api/projects/{pid}/plan/scenes/1", json={"prompt": "a brand new prompt"}).json()
    assert p["scenes"][0]["prompt"] == "a brand new prompt"
    assert client.patch(f"/api/projects/{pid}/plan/scenes/9", json={"prompt": "a brand new prompt"}).status_code == 404
    con = db.connect()
    con.execute("UPDATE jobs SET status='done'")  # сценарий «готов»
    assert client.post(f"/api/projects/{pid}/draw", json={"only": "cast", "cast_ids": ["c1"]}).status_code == 200
    j = con.execute("SELECT title, params_json FROM jobs WHERE kind='draw'").fetchone()
    assert j[0] == "Портреты героев" and json.loads(j[1]) == {"only": "cast", "cast_ids": ["c1"]}


def test_host_create_and_choose(client):
    from storystudio import host_job
    r = client.post("/api/hosts", json={"name": "Ведущий", "gender": "male", "age": "middle", "look": "борода с проседью",
                                         "setting": "тёплая студия"}).json()
    h = host_job.load(r["id"])
    assert h["status"] == "drawing" and h["form"]["mic"] is True
    p = host_job.portrait_prompt(h["form"])
    assert "pop filter" in p and "covers the mouth" in p and "sheets of printed paper" in p and "тёплая студия" in p
    assert client.get("/api/resources/hosts").json()[0]["status"] == "drawing"
    assert client.post(f"/api/hosts/{r['id']}/choose", json={"n": 1}).status_code == 400  # вариантов ещё нет
    d = host_job.host_dir(r["id"])
    (d / "variant-1.png").write_bytes(b"x")
    h["variants"] = ["variant-1.png"]
    host_job.save(h)
    assert client.post(f"/api/hosts/{r['id']}/choose", json={"n": 1}).json() == {"ok": True}
    v = client.get("/api/resources/hosts").json()[0]
    assert v["portrait"] == f"hosts/{r['id']}/variant-1.png" and v["status"] == "drawing"  # сразу рисуется поза «читает»
    assert db.connect().execute("SELECT params_json FROM jobs WHERE kind='host' ORDER BY id DESC LIMIT 1").fetchone()[0].count('"reading"') == 1
    assert client.post(f"/api/hosts/{r['id']}/make", json={"stage": "loop"}).status_code in (400, 409)  # без позы «читает» видео нет
    from storystudio.host_job import match_pct
    assert match_pct(0) == 100 and match_pct(30) == 0
    from storystudio import host_job
    assert all(host_job.VIDEO[k] for k in ("greeting", "loop", "farewell")) and "Never looks up" in host_job.VIDEO["loop"] and "no emotions" in host_job.VIDEO["loop"]
    assert "NOT turn" in host_job.VIDEO["loop"]  # петля без перелистывания страниц
    assert [k for k, _ in host_job.HostJob().plan({"stage": "all"})] == ["greeting", "loop", "farewell"]
    assert client.post("/api/hosts", json={"name": "x", "gender": "robot", "age": "young"}).status_code == 422


def test_custom_styles(client):
    from storystudio import prompts
    st = client.get("/api/resources/styles").json()
    assert [s["id"] for s in st][:6] == list(prompts.STYLES) and st[0]["name"] == "Кинематографический реализм"
    sid = client.post("/api/styles", json={"name": "Акварель", "desc": "мягкая акварель, тёплые размытые краски"}).json()["id"]
    assert prompts.all_styles()[sid] == "мягкая акварель, тёплые размытые краски"
    assert any(s["id"] == sid and s["custom"] for s in client.get("/api/resources/styles").json())
    assert db.connect().execute("SELECT 1 FROM jobs WHERE kind='styles'").fetchone()  # образец ставится сразу
    assert client.delete(f"/api/styles/{sid}").json() == {"ok": True}
    assert client.delete("/api/styles/cine").status_code == 404  # встроенные не удаляются


def test_delete_project_story_and_clear_queue(client, fake_claude):
    from storystudio.config import data_dir
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    drain()
    assert client.delete(f"/api/stories/{sid}").status_code == 409  # сначала проект
    assert client.delete(f"/api/projects/{pid}").json() == {"ok": True}
    assert not (data_dir() / "projects" / pid).exists() and any((data_dir() / "trash").iterdir())
    assert client.get(f"/api/stories/{sid}").json()["status"] == "new"
    assert client.get("/api/projects").json() == []
    assert client.delete(f"/api/stories/{sid}").json() == {"ok": True}
    assert client.get(f"/api/stories/{sid}").status_code == 404
    worker.enqueue(db.connect(), "demo", {"steps": 1})
    con = db.connect()
    con.execute("UPDATE jobs SET status='done'")
    assert client.post("/api/jobs/clear").json()["removed"] >= 1 and client.get("/api/jobs").json() == []


def test_project_needs_voice(client):
    sid = client.post("/api/stories/import", json={"title": "x", "text": "word " * 300}).json()["id"]
    r = client.post("/api/projects", json={"reviewScript": True, "storyId": sid})
    assert r.status_code == 400 and "голос" in r.json()["detail"]


def test_video_1080_is_upscaled_download():
    from storystudio.flow import video_opts
    from storystudio.routes.system import DEFAULTS
    v = video_opts({**DEFAULTS, "flow_host_video_model": "omni_flash", "flow_host_video_res": "1080p"}, host=True)
    assert v["resolution"] == "720p" and v["download_quality"] == "upscaled"
    assert "download_quality" not in video_opts({**DEFAULTS, "flow_video_res": "720p"})


def test_pick_long_story_or_compilation(client, fake_claude):
    from storystudio.config import data_dir
    from storystudio.pick import pick
    client.put("/api/settings", json={"voice_template": "t-test"})
    imp = lambda t, n: client.post("/api/stories/import", json={"title": t, "text": "word " * n}).json()["id"]  # noqa: E731
    long_ = imp("Long one", 3000)   # ≈ 21 мин — хватает одной на 20 минут
    a, b = imp("Short A", 1200), imp("Short B", 1100)  # ≈ 8 мин каждая
    con = db.connect()
    r = pick(con, "20")
    assert [s["id"] for s in r["stories"]] == [long_] and r["enough"]
    r = pick(con, "12")
    assert r["enough"] and 1 <= len(r["stories"]) <= 2
    # сборник из двух коротких; длинная занята проектом
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": long_, "length": "20"}).json()["id"]
    r = pick(con, "20")
    assert {s["id"] for s in r["stories"]} == {a, b} and long_ not in {s["id"] for s in r["stories"]}
    p2 = client.post("/api/projects", json={"reviewScript": True, "storyIds": [a, b], "length": "20"}).json()
    assert p2["title"].startswith("Сборник:")
    st = json.loads(con.execute("SELECT settings_json FROM projects WHERE id=?", (p2["id"],)).fetchone()[0])
    assert st["stories"] == [a, b] and st["target"][1] <= 2800 and st["target"][1] >= 2000
    assert client.post("/api/projects", json={"reviewScript": True, "storyIds": [a], "length": "12"}).status_code == 400  # уже использована
    drain()
    src = (data_dir() / "projects" / p2["id"] / "source.md").read_text(encoding="utf-8")
    assert "=== STORY 1 of 2: Short A ===" in src and "=== STORY 2 of 2: Short B ===" in src
    assert client.delete(f"/api/projects/{pid}").json() == {"ok": True}
    assert long_ in {s["id"] for s in pick(con, "20")["stories"]}  # проект удалён — история снова свободна


def test_deleted_story_never_returns(client):
    from storystudio import db as dbm
    sid = client.post("/api/stories/import", json={"title": "x", "text": "word " * 900}).json()["id"]
    client.delete(f"/api/stories/{sid}")
    assert dbm.get_setting(db.connect(), "removed_posts")


def test_voice_job_orders_each_section_once(client, fake_claude, monkeypatch):
    from storystudio import voice_job
    created = []

    class FakeLu:
        def __init__(self, *a, **k): pass
        def close(self): pass
        def find_order(self, name): return None
        def create_order(self, tpl, text, name):
            created.append(name)
            return f"o{len(created)}"
        def get_order(self, oid):
            return {"status": "completed", "result": {"files": [f"x/{oid}.mp3"], "service_files": ["x/service/result.json", "x/service/subtitles.srt"]}}
        def retry_failed(self, oid): pass
        def download(self, path): return b"ID3" if path.endswith(".mp3") else b"{}"
    monkeypatch.setattr(voice_job.lumean, "Lumean", FakeLu)
    monkeypatch.setattr(voice_job.time, "sleep", lambda s: None)
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    drain()
    n = len(client.get(f"/api/projects/{pid}/script").json()["sections"])
    assert client.post(f"/api/projects/{pid}/voice").status_code == 200
    drain()
    v = client.get(f"/api/projects/{pid}/voice").json()
    assert v["ready"] == n == len(created) and all(s["file"] and s["timings"] for s in v["sections"])
    # правка одной части — переозвучивается только она
    sc = client.get(f"/api/projects/{pid}/script").json()
    sc["sections"][0]["text"] += " Новая фраза."
    client.put(f"/api/projects/{pid}/script", json={"sections": [{k: s[k] for k in ("kind", "title", "text")} for s in sc["sections"]]})
    v = client.get(f"/api/projects/{pid}/voice").json()
    assert v["sections"][0]["stale"] and v["ready"] == n - 1
    client.post(f"/api/projects/{pid}/voice")
    drain()
    assert len(created) == n + 1 and client.get(f"/api/projects/{pid}/voice").json()["ready"] == n


def test_auto_chain_without_review(client, fake_claude):
    from storystudio.plan_job import auto_style
    sid = make_story(client)
    pid = client.post("/api/projects", json={"storyId": sid, "reviewScript": False, "style": "auto"}).json()["id"]
    drain()
    kinds = [r[0] for r in db.connect().execute("SELECT kind FROM jobs WHERE project_id=? ORDER BY id", (pid,))]
    assert kinds[:2] == ["script", "voice"]  # после сценария без проверки — сразу озвучка, потом сцены под неё
    assert auto_style(db.connect(), pid) in {"cine", "drama", "noir"}


def test_flow_ledger_no_reorder_after_restart(client, monkeypatch):
    monkeypatch.setattr("storystudio.flow.check", lambda n: {})  # без настоящего Chrome
    from storystudio import draw_job

    class Ctx:
        def cancelled(self): return False

    class FakeFlow:
        n = 1
        def __init__(self): self.generated, self.jobs, self.crash = 0, {}, True
        def call(self, m, body=None, timeout=0):
            if m == "status":
                return {"jobs": [{"id": i, "status": s} for i, s in self.jobs.items()]}
            if m == "generate":
                out = []
                for _ in body["scenes"]:
                    self.generated += 1
                    jid = f"j{self.generated}"
                    self.jobs[jid] = "running"
                    out.append({"id": jid})
                return {"jobs": out}
            if m == "wait":
                if self.crash:  # программа закрылась посреди ожидания
                    raise KeyboardInterrupt
                return {"finished": True, "jobs": [{"id": i, "status": "done", "files": [None]} for i in body["job_ids"]]}
            return {}
    f = FakeFlow()
    items = [{"prompt": "a"}, {"prompt": "b"}]
    try:
        draw_job._draw(f, "p1", items, Ctx())
    except KeyboardInterrupt:
        pass
    assert f.generated == 2
    f.crash = False  # после перезапуска — те же картинки: ждём прежние заказы, а не заказываем заново
    draw_job._draw(f, "p1", items, Ctx())
    assert f.generated == 2
    f.jobs = {}  # flow-mcp их не помнит (его закрыли) — тогда честно заказываем снова
    draw_job._draw(f, "p1", items, Ctx())
    assert f.generated == 4


def test_render_timeline_cuts_on_sentence_ends():
    from storystudio.render_job import MIN_SCENE, build_srt, timeline
    secs = [{"title": "A", "offset": 0.0, "seconds": 60.0, "cue_ends": [5.2, 11.0, 19.7, 28.4, 33.0, 41.9, 50.5, 57.0]},
            {"title": "B", "offset": 60.0, "seconds": 30.0, "cue_ends": [66.0, 74.8, 83.1]},
            {"title": "C", "offset": 90.0, "seconds": 10.0, "cue_ends": [95.0]}]
    scenes = [{"section": "A", "image": "a1"}, {"section": "A", "image": "a2"}, {"section": "A", "image": "a3"},
              {"section": "B", "image": "b1"}, {"section": "B", "image": "b2"}]  # у C картинок нет
    tl = timeline(secs, scenes, start=10.5)
    assert tl[0]["start"] == 10.5 and tl[-1]["end"] == 100.0
    assert all(a["end"] == b["start"] for a, b in zip(tl, tl[1:]))  # без щелей
    ends = {e for s in secs for e in s["cue_ends"]} | {60.0, 90.0}
    assert all(t["end"] in ends or t is tl[-1] for t in tl)  # склейки — только на концах предложений и частей
    assert all(t["end"] - t["start"] >= MIN_SCENE for t in tl)
    assert [t["image"] for t in tl] == ["a1", "a2", "a3", "b1", "b2"]
    assert "00:00:01,500 --> 00:00:02,000" in build_srt([{"start": 1.5, "end": 2.0, "text": "Привет"}])


def test_plan_paths_are_servable(client, fake_claude):
    from storystudio.config import data_dir
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    d = data_dir() / "projects" / pid
    d.mkdir(parents=True, exist_ok=True)
    (d / "plan.json").write_text(json.dumps({"characters": [{"id": "c1", "name": "Ива", "portrait": "cast/c1.png"}],
                                             "scenes": [{"id": 1, "image": "scenes/001.png"}, {"id": 2, "image": None}]}), encoding="utf-8")
    p = client.get(f"/api/projects/{pid}/plan").json()
    assert p["characters"][0]["portrait"] == f"projects/{pid}/cast/c1.png"
    assert p["scenes"][0]["image"] == f"projects/{pid}/scenes/001.png" and p["scenes"][1]["image"] is None


def test_bg_loops_pick_and_seamless(tmp_path):
    import subprocess
    from storystudio import prompts
    from storystudio.bgloop_job import NO_PEOPLE, PROMPT, XF, pick, seamless
    bgs = [{"id": i, "section": f"S{i}", "prompt": "house at night"} for i in range(1, 6)]
    got = pick(bgs, 3)
    assert len(got) == 3 and got[0]["id"] < got[1]["id"] < got[2]["id"]  # равномерно по ролику
    assert pick(bgs, 0) == [] and len(pick(bgs, 20)) == 5
    # фон — место и настроение, не герои
    assert "NO people" in prompts.BACKGROUNDS_RULE and "No people" in NO_PEOPLE and "no people" in PROMPT
    assert '"backgrounds"' in prompts.plan_user("текст", 600, "cine")
    src, dst = tmp_path / "src.mp4", tmp_path / "loop.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=4", "-pix_fmt", "yuv420p", str(src)], check=True)
    seamless(src, dst)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(dst)],
                               capture_output=True, text=True).stdout)
    assert abs(dur - (4 - XF)) < 0.15

    def frame(path, where):
        args = ["-sseof", "-0.04"] if where == "last" else []
        return subprocess.run(["ffmpeg", "-loglevel", "error", *args, "-i", str(path), "-frames:v", "1", "-vf", "scale=64:36,format=gray",
                               "-f", "rawvideo", "-"], capture_output=True).stdout
    a, b = frame(dst, "last"), frame(dst, "first")
    assert sum(abs(x - y) for x, y in zip(a, b)) / len(a) < 12  # конец петли переходит в её начало без скачка


def test_project_own_video_background(client, fake_claude, tmp_path):
    import subprocess
    sid = make_story(client)
    r = client.post("/api/projects", json={"reviewScript": True, "storyId": sid, "background": "video", "bgFile": str(tmp_path / "nope.mp4")})
    assert r.status_code == 400
    v = tmp_path / "bg.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2", "-pix_fmt", "yuv420p", str(v)], check=True)
    p = client.post("/api/projects", json={"reviewScript": True, "storyId": sid, "background": "video", "bgFile": str(v), "camera": "zoom"}).json()
    s = p["settings"]
    assert s["background"] == "video" and s["bgFile"] == "bg/own.mp4" and s["camera"] == "zoom"


def test_failed_scene_is_reordered_then_rewritten(client, fake_claude, monkeypatch):
    from storystudio import draw_job
    from storystudio.config import data_dir
    calls = []

    class Ctx:
        con = None; project_id = None; step_key = "scenes"; params = {}
        def cancelled(self): return False
        def aborted(self): return False

    def fake_draw(f, folder, items, ctx, on_done=None):
        calls.append([it["prompt"] for it in items])
        b = draw_job.Batch()
        for it in items:  # «плохой» текст не рисуется, переписанный — рисуется
            if "BAD" in it["prompt"]:
                b.append(None)
            else:
                p = data_dir() / f"img{len(calls)}.png"
                p.write_bytes(b"PNG")
                b.append(str(p))
        b.errors = ["Flow showed no new tile" if x is None else "" for x in b]
        return b
    monkeypatch.setattr(draw_job, "_draw", fake_draw)
    monkeypatch.setattr(draw_job, "_account", lambda con: (type("F", (), {"n": 1})(), {}))
    monkeypatch.setattr(draw_job, "rewrite_prompt", lambda con, prompt, err: prompt.replace("BAD", "good"))
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    d = data_dir() / "projects" / pid
    d.mkdir(parents=True, exist_ok=True)
    (d / "plan.json").write_text(json.dumps({"characters": [], "scenes": [
        {"id": 1, "chars": [], "prompt": "fine scene"}, {"id": 2, "chars": [], "prompt": "BAD scene"}]}), encoding="utf-8")
    ctx = Ctx()
    ctx.con, ctx.project_id = db.connect(), pid
    draw_job.DrawJob().run(ctx)
    assert calls == [["fine scene", "BAD scene"], ["BAD scene"], ["good scene"]]  # заказ, повтор, переписанный
    plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
    assert all(s["status"] == "done" for s in plan["scenes"]) and plan["scenes"][1]["prompt_orig"] == "BAD scene"


def test_triage_sets_russian_title_and_direction(client, fake_claude, monkeypatch):
    from storystudio import llm, triage
    sid = make_story(client)

    def fake_ask(task, system, user, settings, **kw):
        assert task == "triage" and llm.TASKS["triage"] == "light"
        return llm.Answer(text=json.dumps([{"id": sid, "title_ru": "Тайна семьи", "summary_ru": "Кратко.", "direction": "d2", "score": 77}]),
                          engine="claude:haiku")
    monkeypatch.setattr(triage.llm, "ask", fake_ask)
    assert triage.triage(db.connect(), [sid], {}) == 1
    v = client.get(f"/api/stories/{sid}").json()
    assert v["titleRu"] == "Тайна семьи" and v["directionId"] == "d2" and v["score"] == 77 and v["quickScore"] is True


def test_loop_parts_cut_on_section_edges():
    from storystudio.render_job import loop_parts
    secs = [{"offset": 0.0}, {"offset": 50.0}, {"offset": 95.0}, {"offset": 160.0}, {"offset": 210.0}]
    parts = loop_parts(secs, ["a", "b", "c"], 10.0, 300.0)
    assert [p["video"] for p in parts] == ["a", "b", "c"]
    assert parts[0]["start"] == 10.0 and parts[-1]["end"] == 300.0
    assert all(p["end"] in (95.0, 160.0, 210.0, 300.0) for p in parts)  # границы — на стыках частей озвучки
    assert all(a["end"] == b["start"] for a, b in zip(parts, parts[1:]))



def test_background_video_is_always_veo_lite():
    from storystudio.flow import video_opts
    from storystudio.routes.system import DEFAULTS
    for model in ("omni_flash", "veo_31_fast", "veo_31_quality", "veo_31_lite"):
        bg = video_opts({**DEFAULTS, "flow_video_model": model})
        assert bg["model"] == "Veo 3.1 - Lite", model  # фон — только Veo 3.1 Lite
    assert video_opts({**DEFAULTS, "flow_host_video_model": "omni_flash"}, host=True)["model"] == "Omni"  # ведущий — Omni


def test_parallax_move_follows_scene_camera():
    from storystudio.parallax import move_for
    assert move_for({"camera": "Медленный наезд от двери кухни к столу", "shot": "Общий"}, 0) == "push"
    assert move_for({"camera": "Медленный отъезд назад, открывающий зал"}, 0) == "pull"
    assert move_for({"camera": "Медленная панорама слева направо"}, 0) == "right"
    assert move_for({"camera": "Камера медленно опускается сверху"}, 0) == "down"
    # без явного направления — по кругу все шесть движений, соседние сцены не повторяются
    moves = [move_for({"camera": "Медленный наезд", "shot": "Крупный"}, i) for i in range(12)]
    assert set(moves) == {"push", "pull", "right", "left", "rise", "down"} and all(a != b for a, b in zip(moves, moves[1:]))
    from storystudio.parallax import moves as plan_moves
    pano = plan_moves([{"camera": "Медленная панорама"}] * 5)  # план просит одно и то же — подряд не повторяется
    assert all(a != b for a, b in zip(pano, pano[1:]))


def test_pack_covers_are_drawn_by_flow():
    from storystudio import pack_job as pj
    d = pj.parse('ответ: {"titles": ["Т"], "covers": [{"kind": "split", "prompt": "text \\"СВЕКРОВЬ\\""}]}')
    assert d["titles"] == ["Т"] and d["covers"][0]["kind"] == "split"
    p = pj._prompt("сценарий", "- Вера", False)
    assert "ENTIRELY by an image model" in p and "Russian text" in p  # текст на обложке рисует Flow, не программа
    assert not hasattr(pj, "compose")


def test_upscale_skips_big_and_disabled(tmp_path):
    import subprocess
    from storystudio import upscale
    big = tmp_path / "big.png"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=2560x1440", "-frames:v", "1", str(big)], check=True)
    assert upscale.after_draw(big, {}) is False  # уже достаточно большая
    small = tmp_path / "small.png"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=640x360", "-frames:v", "1", str(small)], check=True)
    assert upscale.after_draw(small, {"upscale_images": False}) is False  # выключено в настройках


def test_export_folder_has_everything(client, fake_claude, tmp_path):
    from storystudio import export
    from storystudio.config import data_dir
    db.set_setting(db.connect(), "export_dir", str(tmp_path / "out"))
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    d = data_dir() / "projects" / pid
    (d / "video").mkdir(parents=True, exist_ok=True)
    (d / "video" / "final.mp4").write_bytes(b"MP4")
    (d / "pack").mkdir(exist_ok=True)
    (d / "pack" / "cover1.jpg").write_bytes(b"JPG")
    (d / "pack" / "pack.json").write_text(json.dumps({"titles": ["Название"], "description": "Описание", "timecodes": [["0:00", "Вступление"]],
                                                      "tags": ["истории из жизни"], "covers_files": ["pack/cover1.jpg"]}, ensure_ascii=False), encoding="utf-8")
    out = export.export(db.connect(), pid)
    names = sorted(p.name for p in out.iterdir())
    assert names == ["видео.mp4", "обложка 1.jpg", "описание.txt"]
    t = (out / "описание.txt").read_text(encoding="utf-8")
    assert "НАЗВАНИЕ" in t and "0:00 Вступление" in t and "ТЕГИ" in t and "истории из жизни" in t
    assert client.get(f"/api/projects/{pid}/export").json()["files"] == names


def test_video_options_box_and_karaoke():
    from storystudio.render_job import build_ass, host_box
    x, y, side = host_box({"corner": "br", "size": "m"})
    assert side == 346 and x + side == 1920 - 48 and y + side == 1080 - 43  # правый нижний угол, 32% высоты
    x, y, side = host_box({"corner": "tl", "size": "s"})
    assert (x, y) == (48, 43) and side == 258
    cues = [{"start": 1.0, "end": 2.0, "text": "Привет мир"}]
    words = [{"start": 1.0, "end": 1.4, "word": "Привет"}, {"start": 1.5, "end": 2.0, "word": "мир"}]
    k = build_ass(cues, words, karaoke=True)
    assert "{\\kf40}Привет" in k and "{\\k10}" in k and "{\\kf50}мир" in k  # слово заливается ровно когда звучит
    assert "Привет мир" in build_ass(cues, words, karaoke=False)
    # ведущий внизу слева — строка сужается симметрично и не заходит под него; ведущий сверху — поля обычные
    from storystudio.render_job import sub_margins
    ml, mr = sub_margins({"corner": "bl", "size": "m"}, True)
    assert ml == mr and ml >= 48 + 346
    assert sub_margins({"corner": "tl", "size": "m"}, True) == (120, 120)
    st = build_ass(cues, words, karaoke=False, vo={"subFont": "Impact", "subSize": 64, "subColor": "#FF0000", "subBox": True})
    assert "Style: Main,Impact,64,&H000000FF," in st and ",3," in st  # цвет в ASS — BGR; подложка = BorderStyle 3
    # пока ведущий на весь экран (вступление) — строка во всю ширину, потом — в обход угла (поля стиля)
    two = [{"start": 1.0, "end": 2.0, "text": "во вступлении"}, {"start": 20.0, "end": 21.0, "text": "в сцене"}]
    ev = [x for x in build_ass(two, [], False, {"corner": "br"}, True, full=[(0.0, 15.0)]).splitlines() if x.startswith("Dialogue")]
    assert ",Main,,120,120,0,," in ev[0] and ",Main,,0,0,0,," in ev[1]


def test_video_settings_saved(client, fake_claude):
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    r = client.patch(f"/api/projects/{pid}/video", json={"intro": "30", "corner": "tl", "shape": "round", "size": "l", "subs": "karaoke", "transitions": False})
    v = r.json()["video"]
    assert v["intro"] == "30" and v["corner"] == "tl" and v["shape"] == "round" and v["subs"] == "karaoke" and v["transitions"] is False
    assert client.patch(f"/api/projects/{pid}/video", json={"corner": "xx"}).status_code == 422


def test_project_language(client, fake_claude):
    langs = client.get("/api/languages").json()
    ids = [x["id"] for x in langs]
    assert {"ru", "uk", "en", "es", "pt", "de", "fr", "it", "pl", "tr"} <= set(ids)
    sid = make_story(client)
    # голос языка канала (русский) испанскому проекту не подходит — нужен свой
    r = client.post("/api/projects", json={"reviewScript": True, "storyId": sid, "language": "es"})
    assert r.status_code == 400 and "голос" in r.json()["detail"]
    client.put("/api/settings", json={"voice_defaults": {"es": "tpl-es"}})
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid, "language": "es"}).json()["id"]
    p = client.get(f"/api/projects/{pid}").json()
    assert p["settings"]["language"] == "es"
    # неизвестный язык — язык канала по умолчанию
    sid2 = make_story(client)
    pid2 = client.post("/api/projects", json={"reviewScript": True, "storyId": sid2, "language": "xx"}).json()["id"]
    assert client.get(f"/api/projects/{pid2}").json()["settings"]["language"] == "ru"


def test_pack_prompt_language():
    from storystudio.pack_job import _prompt, system
    t = _prompt("SCRIPT", "CAST", False, code="pt", chapters=["Ситуация", "Финал"])
    assert "VIDEO LANGUAGE: Brazilian Portuguese" in t and '"chapters"' in t and "in Brazilian Portuguese CAPS" in t
    assert "perfectly spelled Russian" not in t and "titles in Russian" not in t
    assert "Brazilian Portuguese" in system("pt")
    ru = _prompt("SCRIPT", "CAST", False)
    assert '"chapters"' not in ru and "VIDEO LANGUAGE: Russian" in ru


def test_greeting_end():
    from storystudio.render_job import INTRO_MAX, greeting_end
    hook = "Всем привет! Сегодня — история о Вере.\n\nСубботний вечер, Самара."
    ws = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in
          enumerate(["Всем", "привет!", "Сегодня", "—", "история", "о", "Вере.", "Субботний", "вечер,", "Самара."])]
    cues = [{"start": 0, "end": 3.4, "text": "Всем привет! Сегодня — история о Вере."}, {"start": 3.5, "end": 4.9, "text": "Субботний вечер, Самара."}]
    assert abs(greeting_end(hook, ws, cues) - (3.4 + 0.15)) < 0.01  # ровно после «Вере.», до начала истории
    long_ws = [{"word": "слово", "start": i, "end": i + 0.9} for i in range(30)]
    long_cues = [{"start": i * 4, "end": i * 4 + 3.9, "text": "x"} for i in range(8)]
    assert greeting_end("слово " * 30, long_ws, long_cues) <= INTRO_MAX + 0.2  # длинное приветствие — не дольше потолка


def test_only_story_studio_voices():
    from storystudio.routes.resources import ours
    assert ours({"name": "StoryStudio · Ivan Nazarov · ru · lxY8Pn"})
    assert ours({"name": "RU"}) and ours({"name": "ES "})
    assert not ours({"name": "ASTRA · Alex - Upbeat, Energetic"}) and not ours({"name": "poem"})


def test_farewell_start():
    from storystudio.render_job import farewell_start
    secs = ["Начало истории.", "Мораль истории.\n\nСпасибо, что дослушали. Пишите в комментариях. До встречи!"]
    text = ["Начало", "истории.", "Мораль", "истории.", "Спасибо,", "что", "дослушали.", "Пишите", "в", "комментариях.", "До", "встречи!"]
    ws = [{"word": w, "start": i * 1.0, "end": i * 1.0 + 0.8} for i, w in enumerate(text)]
    cues = [{"start": 4.0, "end": 11.8, "text": "..."}]
    assert abs(farewell_start(secs, "Спасибо, что дослушали эту историю до конца", ws, cues, 11.8) - 3.9) < 0.01  # с «Спасибо»
    # без благодарности — последний абзац
    assert abs(farewell_start(["А.", "Б.\n\nВ г."], "Thank you", [{"word": x, "start": i, "end": i + 0.5} for i, x in enumerate(["А.", "Б.", "В", "г."])], [], 3.5) - 1.9) < 0.01


def test_host_timing_rules():
    from storystudio.prompts import farewell_rule, greeting_rule
    quick = greeting_rule("", "ru", {"greeting": {"head_down": 1.1}})
    slow = greeting_rule("", "ru", {"greeting": {"head_down": 9.0}})
    assert "8–12 seconds" in quick and "11–15 seconds" in slow  # приветствие — под видео конкретного ведущего
    assert "seconds read aloud" in farewell_rule("ru", {"farewell": {"head_up": 1.3}})
    assert "8–12 seconds" in greeting_rule("", "ru")  # ведущий без измерений — средние значения


def test_hostclips_default(tmp_path):
    from storystudio.hostclips import timing
    t = timing(tmp_path, {"portrait": None})  # нет кадров — средние значения, без ошибки
    assert t["farewell"]["head_up"] == 1.5 and t["greeting"]["dur"] == 8.0


def test_chain_parallel(client, monkeypatch):
    from storystudio import chain, db, worker
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    con = db.connect()
    con.execute("DELETE FROM jobs WHERE project_id=?", (pid,))  # задание сценария не нужно
    chain.start_after_script(con, pid)
    kinds = sorted(r[0] for r in con.execute("SELECT kind FROM jobs WHERE project_id=?", (pid,)))
    assert kinds == ["plan", "voice"]  # озвучка и персонажи со сценами — сразу, одновременно
    # полосы: озвучка, Flow и Claude — разные; внутри полосы по одному
    assert worker.lane_of("voice") != worker.lane_of("draw") != worker.lane_of("plan")
    assert worker.lane_of("pack") == worker.lane_of("draw") == "flow"
    # упаковка — только когда озвучка и картинки готовы и больше ничего не идёт
    monkeypatch.setattr(chain, "voice_done", lambda c, p: True)
    monkeypatch.setattr(chain, "images_done", lambda c, p: True)
    assert not chain.maybe_finish(con, pid)  # ещё идут voice и plan
    con.execute("UPDATE jobs SET status='done' WHERE project_id=? AND kind='plan'", (pid,))
    vid = con.execute("SELECT id FROM jobs WHERE project_id=? AND kind='voice'", (pid,)).fetchone()[0]
    assert chain.maybe_finish(con, pid, exclude=vid)  # проверку вызывает сама озвучка — себя не ждёт
    assert not chain.maybe_finish(con, pid, exclude=vid)  # второй раз — уже стоит
    assert con.execute("SELECT COUNT(*) FROM jobs WHERE project_id=? AND kind='pack'", (pid,)).fetchone()[0] == 1


def test_chain_covers_after_portraits(client):
    from storystudio import chain, db
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    con = db.connect()
    con.execute("DELETE FROM jobs WHERE project_id=?", (pid,))
    chain.after_plan(con, pid)
    rows = con.execute("SELECT kind, params_json FROM jobs WHERE project_id=? ORDER BY queue_pos", (pid,)).fetchall()
    order = [(r[0], json.loads(r[1]).get("only")) for r in rows]
    assert order == [("draw", "cast"), ("pack", None), ("draw", "scenes")]  # портреты → обложки → сцены


def test_localized_timecodes_wait_for_voice(monkeypatch):
    from storystudio import pack_job, worker
    d = {"chapter_src": ["Ситуация", "Финал"], "chapter_titles": ["La situación", "El final"]}
    monkeypatch.setattr(pack_job, "timecodes", lambda con, pid: (_ for _ in ()).throw(worker.Permanent("нет озвучки")))
    assert pack_job.localized_timecodes(None, "p", d) == []  # озвучки ещё нет — тайм-коды допишутся потом
    monkeypatch.setattr(pack_job, "timecodes", lambda con, pid: [("0:00", "Ситуация"), ("7:40", "Финал")])
    assert pack_job.localized_timecodes(None, "p", d) == [("0:00", "La situación"), ("7:40", "El final")]


def test_textclean():
    from storystudio.textclean import clean, strip_stress
    assert clean("Вера — врач.") == "Вера - врач."
    assert clean("— Привет, — сказала она.\n— Ну?") == "- Привет, - сказала она.\n- Ну?"
    assert clean("Абзац.\n\n— Реплика") == "Абзац.\n\n- Реплика"  # абзацы не склеиваются
    assert clean("один\u200bдва\u00a0три\ufeff") == "одиндва три"  # невидимые метки и экзотические пробелы
    assert clean("за\u0301мок") == "за\u0301мок" and strip_stress("за\u0301мок") == "замок"  # ударение остаётся для голоса


def test_review_fixes_api(client, fake_claude, monkeypatch):
    """Пустой сценарий, удаление проекта во время шага, сборник защищает истории, воронка поиска убирается, minWords=0."""
    sid = make_story(client)
    pid = client.post("/api/projects", json={"reviewScript": True, "storyId": sid}).json()["id"]
    drain()
    r = client.put(f"/api/projects/{pid}/script", json={"sections": [{"kind": "hook", "title": "x", "text": "   "}]})
    assert r.status_code == 400 and "пуст" in r.json()["detail"]
    assert client.get(f"/api/projects/{pid}").json()["duration"] is None  # озвучки ещё нет
    # задание отменено, но шаг ещё выполняется — удалять нельзя
    con = db.connect()
    jid = worker.enqueue(con, "demo", {"steps": 1}, project_id=pid)
    con.execute("UPDATE jobs SET status='cancelled' WHERE id=?", (jid,))
    con.execute("UPDATE steps SET status='running' WHERE job_id=?", (jid,))
    assert client.delete(f"/api/projects/{pid}").status_code == 409
    con.execute("UPDATE steps SET status='done' WHERE job_id=?", (jid,))
    # сборник: вторая история тоже занята проектом
    a = client.post("/api/stories/import", json={"title": "A", "text": "word " * 900}).json()["id"]
    b = client.post("/api/stories/import", json={"title": "B", "text": "word " * 900}).json()["id"]
    p2 = client.post("/api/projects", json={"reviewScript": True, "storyIds": [a, b]}).json()["id"]
    assert client.delete(f"/api/stories/{b}").status_code == 409
    assert client.post("/api/projects", json={"reviewScript": True, "storyId": b}).status_code == 400
    con.execute("UPDATE jobs SET status='cancelled' WHERE project_id=?", (p2,))
    assert client.delete(f"/api/projects/{p2}").json() == {"ok": True}
    assert client.delete(f"/api/stories/{b}").json() == {"ok": True}
    # воронка поиска убирается вместе с заданием
    sj = worker.enqueue(con, "demo", {"steps": 1})
    db.set_setting(con, f"scan_funnel:{sj}:d1", {"получено": 1})
    db.set_setting(con, f"scan_funnel:{sj}0:d1", {"получено": 1})  # чужое задание с похожим номером
    con.execute("UPDATE jobs SET status='done' WHERE id=?", (sj,))
    client.post("/api/jobs/clear")
    assert db.get_setting(con, f"scan_funnel:{sj}:d1") is None and db.get_setting(con, f"scan_funnel:{sj}0:d1") is not None
    d = client.post("/api/directions", json={"name": "Ноль", "minWords": 0, "minUpvotes": 0}).json()
    assert d["minWords"] == 0 and d["minUpvotes"] == 0


def test_voice_default_single_source_and_repair(client, monkeypatch):
    from storystudio.api import _repair
    from storystudio.routes import system
    con = db.connect()
    # прежний голос по-старому → переносится в voice_defaults один раз
    db.set_setting(con, "voice_migrated", False)
    db.set_setting(con, "voice_template", "old-tpl")
    system.migrate_voice_default(con)
    assert client.get("/api/settings").json()["voice_defaults"] == {"ru": "old-tpl"} and client.get("/api/setup").json()["voice"] is True
    # голоса других языков не стирают голос языка канала; выбор по-старому попадает в voice_defaults
    s = client.put("/api/settings", json={"voice_defaults": {"es": "tpl-es"}}).json()
    assert s["voice_defaults"] == {"es": "tpl-es", "ru": "old-tpl"}
    s = client.put("/api/settings", json={"voice_template": "new-tpl"}).json()
    assert s["voice_defaults"]["ru"] == "new-tpl" and s["voice_template"] == "new-tpl"
    assert client.put("/api/settings", json={"fallback_agent": False}).status_code == 200  # снятая настройка — молча мимо
    # готовый ролик: история «использована»
    sid = client.post("/api/stories/import", json={"title": "x", "text": "word " * 300}).json()["id"]
    con.execute("UPDATE stories SET status='in_production' WHERE id=?", (sid,))
    con.execute("INSERT INTO projects (id,story_id,title,dir,settings_json,status,current_stage,created_at,updated_at,step,hue) "
                "VALUES ('p_x', NULL, 't', 'd', ?, 'done', '', 0, 0, 0, 0)", (json.dumps({"stories": [sid]}),))
    _repair(con)
    _repair(con)
    assert client.get(f"/api/stories/{sid}").json()["status"] == "produced"
    monkeypatch.setenv("STORYSTUDIO_HOME", str(db.db_path().parent.parent))
    r = client.post("/api/storage/choose")
    assert r.status_code == 400 and "STORYSTUDIO_HOME" in r.json()["detail"]


def test_story_unshortlist(client):
    sid = client.post("/api/stories/import", json={"title": "x", "text": "word " * 300}).json()["id"]
    assert client.patch(f"/api/stories/{sid}", json={"status": "shortlist"}).json()["status"] == "shortlist"
    assert client.patch(f"/api/stories/{sid}", json={"status": "new"}).json()["status"] == "new"


def test_split_ready_script():
    text = "\n\n".join(f"Абзац {i}. " + " ".join(["слово"] * 60) for i in range(12))
    secs = script.split_ready(text)
    assert 2 <= len(secs) <= 8 and secs[0]["kind"] == "hook" and secs[-1]["kind"] == "resolution"
    assert "\n\n".join(s["text"] for s in secs) == text.strip()  # слово в слово, ничего не потеряно
    assert script.split_ready("## hook | Начало\nРаз.\n\n## outro | Конец\nДва.")[1]["title"] == "Конец"
    assert len(script.split_ready("Одно короткое предложение.")) == 1


def test_ready_script_project_skips_claude(client, fake_claude):
    client.put("/api/settings", json={"voice_template": "t-test"})
    text = "\n\n".join(f"Мой абзац номер {i}. " + " ".join(["текст"] * 80) for i in range(10))
    st = client.post("/api/stories/import", json={"title": "Мой сценарий", "text": text, "kind": "script"}).json()
    assert st["source"] == "script" and st["titleRu"] == "Мой сценарий"
    p = client.post("/api/projects", json={"reviewScript": True, "storyId": st["id"]}).json()
    drain()
    assert fake_claude == []  # ни сценария, ни очеловечивания, ни проверки
    s = client.get(f"/api/projects/{p['id']}/script").json()
    assert "\n\n".join(x["text"] for x in s["sections"]) == text and s["checks"][0]["ok"]
    assert client.get(f"/api/projects/{p['id']}").json()["status"] == "review"
