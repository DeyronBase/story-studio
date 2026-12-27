import json
from urllib.parse import parse_qs

import httpx
import pytest

from storystudio import ai, db, llm, reddit, scan_job, stories, worker

DAY = 86400
T0 = 1_790_000_000


def post(pid, title, author="op1", sub="AmItheAsshole", body=None, words=1500, score=5000, created=T0, **kw):
    body = body if body is not None else " ".join(["word"] * words)
    return {"kind": "t3", "data": {"id": pid, "title": title, "author": author, "subreddit": sub, "selftext": body,
                                   "permalink": f"/r/{sub}/comments/{pid}/x/", "created_utc": created, "score": score,
                                   "num_comments": 10, "is_self": True, **kw}}


def listing(children, after=None):
    return {"kind": "Listing", "data": {"children": children, "after": after}}


class FakeReddit:
    """Подменённый Reddit: отвечает на те же адреса, что и настоящий, и записывает запросы."""

    def __init__(self, top=None, user=None, search=None, info=None):
        self.top, self.user, self.search_res, self.info_res = top or {}, user or {}, search or [], info
        self.calls: list[httpx.Request] = []
        self.token_calls = 0
        self.fail_429 = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if req.url.host == "www.reddit.com":
            self.token_calls += 1
            assert req.headers["authorization"].startswith("Basic ")
            form = parse_qs(req.content.decode())
            assert form["grant_type"] == ["password"]
            return httpx.Response(200, json={"access_token": "tok-abc", "expires_in": 3600})
        assert req.url.host == "oauth.reddit.com"
        assert req.headers["authorization"] == "bearer tok-abc"
        assert req.headers["user-agent"].startswith("windows:studio.story.app:") and "(by /u/tester)" in req.headers["user-agent"]
        if self.fail_429:
            self.fail_429 -= 1
            return httpx.Response(429)
        path = req.url.path
        h = {"x-ratelimit-remaining": "50", "x-ratelimit-reset": "30"}
        if path.endswith("/top"):
            return httpx.Response(200, json=listing(self.top.get(path.split("/")[2], [])), headers=h)
        if path.endswith("/search"):
            return httpx.Response(200, json=listing(self.search_res), headers=h)
        if path.startswith("/user/"):
            return httpx.Response(200, json=listing(self.user.get(path.split("/")[2], [])), headers=h)
        if path == "/api/info":
            ids = req.url.params["id"].split(",")
            if self.info_res is not None:
                return httpx.Response(200, json=listing([c for c in self.info_res if "t3_" + c["data"]["id"] in ids]), headers=h)
            return httpx.Response(200, json=listing([]), headers=h)
        return httpx.Response(404)


CREDS = reddit.Creds("cid", "csecret", "tester", "pw")


def client(fake):
    return reddit.Reddit(CREDS, transport=httpx.MockTransport(fake), sleep=lambda s: None)


def test_auth_user_agent_and_retry_on_429():
    fake = FakeReddit(top={"AmItheAsshole": [post("a1", "AITA for X")]})
    fake.fail_429 = 2
    r = client(fake)
    got = list(r.top("AmItheAsshole"))
    assert [p["id"] for p in got] == ["a1"] and fake.token_calls == 1
    assert got[0]["words"] == 1500 and got[0]["url"].startswith("https://www.reddit.com/r/")


def test_rate_limiter_60_qpm():
    t = [0.0]
    slept = []
    lim = reddit.RateLimiter(60, clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    for _ in range(5):
        lim.wait()
    assert t[0] == pytest.approx(4.0)  # 5 запросов — не быстрее раза в секунду
    lim.observe(httpx.Headers({"x-ratelimit-remaining": "0", "x-ratelimit-reset": "20"}))
    lim.wait()
    assert t[0] >= 4.0 + 20


def test_deleted_detection():
    p = reddit.post_from_api(post("d1", "x", body="[removed]")["data"])
    assert p["deleted"] and p["body"] == ""
    p = reddit.post_from_api(post("d2", "x", author="[deleted]")["data"])
    assert p["deleted"]


def test_linker():
    o = reddit.post_from_api(post("o1", "AITA for uninviting my sister from my wedding?", created=T0)["data"])
    u1 = reddit.post_from_api(post("u1", "UPDATE: uninviting my sister from my wedding", created=T0 + DAY)["data"])
    u2 = reddit.post_from_api(post("u2", "Final update", body="See /r/AmItheAsshole/comments/o1/x for context " + "w " * 900, created=T0 + 9 * DAY)["data"])
    other = reddit.post_from_api(post("z9", "Update on my car engine problem", created=T0 + 2 * DAY)["data"])
    ups = stories.link_updates(o, [o, u1, u2, other])
    assert [u["id"] for u, _, _ in ups] == ["u1", "u2"]
    assert stories.find_original(u1, [o, u1, u2, other])["id"] == "o1"
    assert stories.find_original(u2, [o, u1, u2])["id"] == "o1"


def test_scan_job_end_to_end(home, fake_keyring, monkeypatch):
    con = db.connect()
    db.migrate(con)
    fake = FakeReddit(
        top={"relationship_advice": [
            post("o1", "My husband hid a second family", author="op1", score=9000),
            post("u1", "UPDATE: my husband hid a second family", author="op1", created=T0 + DAY, score=7000),
            post("s1", "Short one", author="op2", words=100),
            post("rm", "Removed one", author="op3", body="[removed]"),
        ]},
        user={"op1": [post("o1", "My husband hid a second family", author="op1"),
                      post("u1", "UPDATE: my husband hid a second family", author="op1", created=T0 + DAY)]},
    )
    monkeypatch.setattr(scan_job, "make_client", lambda: client(fake))
    monkeypatch.setattr(llm, "claude_cli", lambda sys_, user, model, **kw: llm.Answer(json.dumps({
        "conflict": 90, "emotion": 80, "intrigue": 85, "twists": 70, "resolution": 60, "length": 75, "visual": 65,
        "has_resolution": True, "summary_ru": "Муж скрывал вторую семью."}), "claude:" + model))
    con.execute("UPDATE directions SET enabled=0 WHERE id!='d1'")
    con.execute("UPDATE directions SET subreddits_json='[\"relationship_advice\"]', keywords_json='[]' WHERE id='d1'")
    jid = worker.enqueue(con, "scan", {"directions": ["d1"]})
    for _ in range(20):
        if not worker.run_once(con, sleep=lambda s: None):
            break
    v = worker.job_view(con, jid)
    assert v["status"] == "done", v
    all_ = stories.list_stories(con)
    assert [s["id"] for s in all_] == ["r_o1"]  # обновление склеено, короткий и удалённый отброшены
    s = all_[0]
    assert s["updates"] == 1 and s["words"] == 3000 and s["score"] is not None and s["summary"].startswith("Муж")
    assert [p["kind"] for p in s["parts"]] == ["original", "update"]
    f = scan_job.funnel(con, jid)
    assert f["получено"] == 4 and f["историй"] == 1 and f["с обновлениями"] == 1

    # повторный поиск ничего не дублирует
    jid2 = worker.enqueue(con, "scan", {"directions": ["d1"]})
    for _ in range(20):
        if not worker.run_once(con, sleep=lambda s: None):
            break
    assert len(stories.list_stories(con)) == 1
    assert con.execute("SELECT COUNT(*) FROM story_parts").fetchone()[0] == 2

    # перепроверка: оригинал удалён автором
    fake.info_res = [post("o1", "x", body="[deleted]", author="[deleted]")]
    jid3 = worker.enqueue(con, "recheck", {})
    for _ in range(5):
        if not worker.run_once(con, sleep=lambda s: None):
            break
    s = stories.story_view(con, "r_o1", full=True)
    assert s["deleted"] is True and s["parts"][0]["excerpt"].startswith("word")  # текст сохранён локально


def test_without_keys_uses_archive(home, fake_keyring):
    from storystudio import archive
    c = scan_job.make_client()
    assert isinstance(c, archive.Archive)
    c.close()


def test_archive_client(home):
    """Архив листается по времени, сортировка по рейтингу — наша; «slow down» — повтор."""
    import httpx
    from storystudio import archive
    calls = []

    def handler(req):
        calls.append(dict(req.url.params))
        if len(calls) == 1:
            return httpx.Response(422, json={"data": None, "error": "Timeout. Maybe slow down a bit"})
        if req.url.path.endswith("/posts/ids"):
            return httpx.Response(200, json={"data": [{"id": "a1", "title": "t", "selftext": "[removed]", "author": "x", "created_utc": 1}]})
        page = [{"id": f"p{i}", "title": f"t{i}", "selftext": "w " * 10, "author": "u", "score": i, "created_utc": 1000 + i,
                 "permalink": f"/r/s/comments/p{i}/x/"} for i in range(100)] if len(calls) == 2 else                [{"id": "z", "title": "z", "selftext": "w", "author": "u", "score": 5000, "created_utc": 3000, "permalink": "/r/s/comments/z/x/"}]
        return httpx.Response(200, json={"data": page})

    a = archive.Archive(transport=httpx.MockTransport(handler), sleep=lambda s: None, pause=0, clock=lambda: 10_000_000)
    top = list(a.top("s", "month"))
    assert top[0]["id"] == "z" and len(top) == 101 and top[1]["score"] == 99
    # период поделён на отрезки по числу страниц: сначала самый новый, потом старше; в каждом — новые первыми
    month = 31 * 86400
    assert [(c["after"], c["before"], c["sort"]) for c in calls[1:3]] == [
        (str(10_000_000 - month // 2), "10000000", "desc"), (str(10_000_000 - month), str(10_000_000 - month // 2), "desc")]
    calls.clear()
    list(a.top("s", "all", pages=99))
    assert len({(c["after"], c["before"]) for c in calls}) == a.max_pages  # отрезков не больше max_pages
    assert a.post("a1")["deleted"] is True
    a.close()


def test_api_import_text_and_patch(client, monkeypatch):
    r = client.post("/api/stories/import", json={"title": "Моя история", "text": "one two three " * 400})
    assert r.status_code == 200
    s = r.json()
    assert s["source"] == "manual" and s["words"] == 1200 and s["status"] == "new"
    assert client.patch(f"/api/stories/{s['id']}", json={"status": "rejected", "rejectReason": "скучно"}).json()["rejectReason"] == "скучно"
    assert client.patch(f"/api/stories/{s['id']}", json={"favorite": True}).json()["favorite"] is True
    assert client.get(f"/api/stories/{s['id']}").json()["parts"][0]["excerpt"].startswith("one")
    assert client.post("/api/stories/import", json={"url": "https://example.com/x"}).status_code == 400
    import httpx
    from storystudio import archive
    empty = httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    monkeypatch.setattr(scan_job, "make_client", lambda: archive.Archive(transport=empty, sleep=lambda s: None, pause=0))
    r = client.post("/api/stories/import", json={"url": "https://www.reddit.com/r/a/comments/abc123/x"})
    assert r.status_code == 502 and "архиве" in r.json()["detail"]
    assert client.post("/api/stories/import", json={}).status_code == 400


def test_ai_score_parsing():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "```json\n{\"conflict\": 120, \"emotion\": 50, \"intrigue\": 50, \"twists\": 50, \"resolution\": 50, \"length\": 50, \"visual\": 50, \"has_resolution\": false, \"summary_ru\": \"Кратко\"}\n```"}}]})

    msgs = [{"role": "system", "content": ai.SYSTEM}, {"role": "user", "content": ai.score_prompt("text", 100)}]
    res = ai.parse_score(ai.chat("https://x.test/v1", "m", msgs, key="k-123", transport=httpx.MockTransport(handler)))
    assert seen["auth"] == "Bearer k-123" and seen["body"]["model"] == "m"
    assert res["axes"]["conflict"] == 100 and res["summary"] == "Кратко" and 50 < res["overall"] < 70


def test_scan_filters(home, fake_keyring, monkeypatch):
    con = db.connect()
    db.migrate(con)
    fake = FakeReddit(top={"relationship_advice": [
        post("a1", "Story one about a ring", author="x1", score=9000),
        post("a2", "Story two about a car", author="x2", score=8000),
        post("a3", "Story three about a dog", author="x3", score=7000),
        post("n1", "NSFW one", author="x4", score=9999, over_18=True),
        post("ru", "История", author="x5", body="слово " * 1500, score=9999),
    ]})
    monkeypatch.setattr(scan_job, "make_client", lambda: client(fake))
    monkeypatch.setattr(llm, "claude_cli", lambda sys_, user, model, **kw: llm.Answer(json.dumps({
        "conflict": 50, "emotion": 50, "intrigue": 50, "twists": 50, "resolution": 50, "length": 50, "visual": 50,
        "has_resolution": False, "main_characters": 3, "minors_central": False, "summary_ru": "x"}), "claude:" + model))
    con.execute("UPDATE directions SET subreddits_json='[\"relationship_advice\"]', keywords_json='[]' WHERE id='d1'")
    worker.enqueue(con, "scan", {"directions": ["d1"], "limit": 2, "require_resolution": True})
    for _ in range(20):
        if not worker.run_once(con, sleep=lambda s: None):
            break
    got = stories.list_stories(con)
    assert sorted(s["id"] for s in got) == ["r_a1", "r_a2"]  # лимит 2, NSFW и не-английский отброшены
    assert all(s["status"] == "rejected" and s["rejectReason"] == "нет развязки" for s in got)
    f = scan_job.funnel(con, 1)
    assert f["историй"] == 2 and f["оценено"] == 2 and f["отклонено"] == 2


def test_pre_rank_and_inline_updates():
    good = stories.pre_rank("My husband had an affair and his mother-in-law knew the secret", 2500, 8000, 900, True)
    dull = stories.pre_rank("My printer at work is slow", 400, 120, 10, False)
    assert good > 80 and dull < 35 and 0 <= dull <= good <= 100
    assert stories.has_inline_updates({"subreddit": "BestofRedditorUpdates", "body": "x"})
    assert stories.has_inline_updates({"body": "story text\n\n**UPDATE:** she called"})
    assert not stories.has_inline_updates({"body": "I will update you later maybe"})


def test_ai_chat_network_errors_are_ai_errors():
    import pytest

    def down(req):
        raise httpx.ConnectError("нет сети")
    with pytest.raises(ai.AIError):
        ai.chat("https://x.test/v1", "m", [], key="k", transport=httpx.MockTransport(down))
    with pytest.raises(ai.AIError):  # ответ без choices
        ai.chat("https://x.test/v1", "m", [], key="k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
