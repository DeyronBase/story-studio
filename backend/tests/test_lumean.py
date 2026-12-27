import json

import httpx

from storystudio import lumean


def make(posted):
    templates = [{"id": "t-ru", "name": "RU", "config": {"tts_settings": {"voice_id": "B" * 20, "language_code": "ru", "model_id": "eleven_v3",
                                                                       "public_owner_id": "x"}, "output_settings": {"audio_format": "mp3"}}}]

    def handler(req: httpx.Request):
        assert req.headers["X-API-KEY"] == "k"
        if req.url.path.endswith("/templates/browse"):
            return httpx.Response(200, json={"success": True, "data": {"items": templates, "last_page": 1}})
        if req.url.path.endswith("/templates") and req.method == "POST":
            body = json.loads(req.content)
            posted.append(body)
            templates.append({"id": "t-new", "name": body["name"], "config": body["config"]})
            return httpx.Response(201, json={"success": True, "data": {"id": "t-new"}})
        if req.url.path.endswith("/voices"):
            assert req.url.params["provider"] == "elevenlabs" and req.url.params["page"] == "1"
            return httpx.Response(200, json={"success": True, "data": {"items": [
                {"voice_id": "A" * 20, "name": "Alexander - Russian Narrator", "gender": "male", "age": "middle_aged", "preview_url": "https://p"}],
                "has_more": False}})
        return httpx.Response(404, json={"success": False, "message": "нет"})
    return lumean.Lumean("k", transport=httpx.MockTransport(handler))


def test_add_voice_copies_base_config_once():
    posted = []
    lu = make(posted)
    t = lu.add_voice("A" * 20, "Alexander - Russian Narrator")
    cfg = posted[0]["config"]
    assert cfg["tts_settings"] == {"voice_id": "A" * 20, "language_code": "ru", "model_id": "eleven_v3"}
    assert cfg["output_settings"] == {"audio_format": "mp3"} and posted[0]["service_key"] == "elevenlabs"
    assert lumean.voice_label(t) == "Alexander - Russian Narrator"
    lu.add_voice("A" * 20, "Alexander - Russian Narrator")  # второй раз — без нового шаблона
    assert len(posted) == 1


def test_catalog_ranks_native_popular_first(home):
    from storystudio import lumean as L
    det = lambda lang, u, c, use: {"language": lang, "usage_character_count_1y": u, "cloned_by_count": c, "use_case": use, "gender": "male"}  # noqa: E731
    raw = [{"voice_id": "E" * 20, "name": "English pro", "details": det("en", 5_000_000_000, 900_000, "narrative_story")},
           {"voice_id": "B" * 20, "name": "Ru small", "details": det("ru", 1_000_000, 100, "conversational")},
           {"voice_id": "A" * 20, "name": "Ru narrator", "details": det("ru", 200_000_000, 80_000, "narrative_story")}]
    rows = L.rank([L.voice_row(v, "ru") for v in raw])
    assert [r["name"] for r in rows] == ["Ru narrator", "Ru small", "English pro"]  # родной язык выше, даже если чужой популярнее
    assert rows[0]["top"] and not rows[2]["top"] and rows[0]["usageYear"] == 200_000_000


def test_catalog_uses_cache_and_filters(home):
    calls = []

    def handler(req):
        calls.append(req.url.params.get("page"))
        return httpx.Response(200, json={"success": True, "data": {"items": [
            {"voice_id": "A" * 20, "name": "Ru narrator", "details": {"language": "ru", "gender": "male", "use_case": "narrative_story", "usage_character_count_1y": 5}},
            {"voice_id": "B" * 20, "name": "Ru girl", "details": {"language": "ru", "gender": "female", "use_case": "conversational"}}], "has_more": False}})
    lu = lumean.Lumean("k", transport=httpx.MockTransport(handler))
    assert [v["name"] for v in lu.catalog(gender="female")["items"]] == ["Ru girl"]
    assert [v["name"] for v in lu.catalog(narration=True)["items"]] == ["Ru narrator"]
    assert calls == ["1"]  # второй раз — из кэша
