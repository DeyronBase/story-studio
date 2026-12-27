"""Монтаж: субтитры ASS, привязка вступления/прощания к тому, что прочитал голос, отпечаток клипа, уборка."""
import json

from storystudio import db, render_job as rj


def test_ass_text_is_escaped():
    assert rj.ass_text("a{\\b1}c") == "a\\{\uff3cb1\\}c"  # фигурные скобки — буквально, «\» не станет тегом
    cues = [{"start": 1.0, "end": 2.0, "text": "Он сказал {тихо} \\N нет"}]
    words = [{"start": 1.0, "end": 1.5, "word": "{тихо}"}, {"start": 1.5, "end": 2.0, "word": "\\N"}]
    for karaoke in (False, True):
        ev = [x for x in rj.build_ass(cues, words, karaoke).splitlines() if x.startswith("Dialogue")][0]
        text = ev.split(",,", 2)[-1]
        assert "{тихо}" not in text and "\\{тихо\\}" in text and "\\N" not in text


def test_greeting_end_follows_spoken_text():
    # сценарий: «в 2019 году» (короче), голос прочитал «в две тысячи девятнадцатом году» — тайминги по прочитанному
    spoken = "Привет! Это было в две тысячи девятнадцатом году.\n\nСубботний вечер."
    text = ["Привет!", "Это", "было", "в", "две", "тысячи", "девятнадцатом", "году.", "Субботний", "вечер."]
    ws = [{"word": w, "start": i * 1.0, "end": i * 1.0 + 0.8} for i, w in enumerate(text)]
    cues = [{"start": 0, "end": 7.8, "text": "..."}, {"start": 8.0, "end": 9.8, "text": "..."}]
    assert abs(rj.greeting_end(spoken, ws, cues) - (7.8 + 0.15)) < 0.01


def test_farewell_start_survives_spelled_numbers():
    # в тексте сценария цифры, голос прочитал их словами: по счёту букв сценария прощание началось бы раньше
    script_text = ["Ей было 26 лет, а ему 31 год.", "Мораль.\n\nСпасибо, что дослушали. Пока!"]
    spoken = ["Ей было двадцать шесть лет, а ему тридцать один год.", "Мораль.\n\nСпасибо, что дослушали. Пока!"]
    text = ["Ей", "было", "двадцать", "шесть", "лет,", "а", "ему", "тридцать", "один", "год.", "Мораль.",
            "Спасибо,", "что", "дослушали.", "Пока!"]
    ws = [{"word": w, "start": i * 1.0, "end": i * 1.0 + 0.8} for i, w in enumerate(text)]
    thanks = "Спасибо, что дослушали эту историю до конца"
    for texts in (spoken, script_text):  # первые слова абзаца ищутся в самой озвучке — верно в обоих случаях
        assert abs(rj.farewell_start(texts, thanks, ws, [], 14.8) - 10.9) < 0.01
    # «Спасибо, что дослушали» звучит и раньше (в рассказе) — берётся последнее
    ws2 = [{"word": w, "start": i * 1.0, "end": i * 1.0 + 0.8} for i, w in enumerate(["Спасибо,", "что", "дослушали", *text])]
    assert abs(rj.farewell_start(spoken, thanks, ws2, [], 17.8) - 13.9) < 0.01


def test_spoken_text_from_speech_cache(monkeypatch, tmp_path):
    from storystudio import script, voice_job
    secs = [{"id": "a", "title": "A", "text": "В 2019 году."}, {"id": "b", "title": "B", "text": "Без вычитки."}]
    monkeypatch.setattr(script, "load", lambda con, pid: ("md", secs))
    monkeypatch.setattr(voice_job, "manifest", lambda con, pid: {"sections": {"a": {"hash": "h1"}, "b": {"hash": "h2"}}})
    monkeypatch.setattr(voice_job, "voice_dir", lambda con, pid: tmp_path)
    (tmp_path / "speech.json").write_text(json.dumps({"h1": "В две тысячи девятнадцатом году."}, ensure_ascii=False), encoding="utf-8")
    assert rj._spoken(None, "p") == ["В две тысячи девятнадцатом году.", "Без вычитки."]


def test_clip_key_depends_on_encoder(tmp_path):
    img = tmp_path / "s.png"
    img.write_bytes(b"x")
    t = {"image": str(img), "start": 0, "end": 5}
    gpu = rj.clip_key(t, 5.0, "zoom", "push", rj.encoder_name(rj.GPU_ENCODERS["nvenc"]))
    cpu = rj.clip_key(t, 5.0, "zoom", "push", rj.encoder_name(rj.CPU_ENCODER))
    assert gpu != cpu and "h264_nvenc" in gpu and "libx264" in cpu


def test_failed_gpu_encode_is_marked(monkeypatch):
    import pytest
    with pytest.raises(rj._EncoderFailed):  # ошибка с кодировщиком видеокарты — монтаж повторится на процессоре
        rj._run(["-f", "lavfi", "-i", "nullsrc=s=16x16:d=0.1", "-c:v", "h264_nvenc", "-badopt", "1", "-f", "null", "-"], "тест")
    with pytest.raises(rj.worker.Transient) as e:
        rj._run(["-f", "lavfi", "-i", "nullsrc=s=16x16:d=0.1", "-c:v", "libx264", "-badopt", "1", "-f", "null", "-"], "тест")
    assert not isinstance(e.value, rj._EncoderFailed)


def test_concat_line_quotes():
    assert rj._concat_line("C:/a/it's.mp3") == "file 'C:/a/it'\\''s.mp3'\n"


def test_cleanup_keeps_preview_files(tmp_path):
    for n in ("video.mp4", "scenes.mp4", "mix.m4a", "parts.txt", "voice.m4a", "voice.txt", "s000.mp4", "s000.key",
              "s001.mp4", "s002.mp4", "s002.key", "00-greeting.mp4"):
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "morph-in").mkdir()
    (tmp_path / "morph-in" / "m_000.png").write_bytes(b"x")
    rj._cleanup(tmp_path, 2)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["s000.key", "s000.mp4", "s001.mp4", "voice.m4a", "voice.txt"]


def test_render_marks_stories_produced(client):
    client.put("/api/settings", json={"voice_template": "t-test"})
    ids = [client.post("/api/stories/import", json={"title": f"Story {i}", "text": "Long text here. " * 100}).json()["id"] for i in range(2)]
    pid = client.post("/api/projects", json={"storyIds": ids}).json()["id"]
    con = db.connect()
    rj._mark_produced(con, pid)
    assert {r[0] for r in con.execute("SELECT status FROM stories WHERE id IN (?,?)", ids)} == {"produced"}


def test_small_helpers():
    from storystudio import export, prompts
    from storystudio.textclean import strip_stress
    assert strip_stress("за\u0301мок") == "замок"
    assert export.safe("CON") == "_CON" and export.safe("nul.txt") == "_nul.txt" and export.safe("Console") == "Console"
    assert "«ё»" in prompts.speech_system("ru") and "«ё»" not in prompts.speech_system("uk") and "U+0301" in prompts.speech_system("uk")
    assert "U+0301" not in prompts.speech_system("en")
    en = prompts.humanize_system("en")
    assert "словно" not in en and "English" in en and "словно" in prompts.humanize_system("ru")


def test_adaptation_prompts():
    from storystudio import prompts
    brief = "Героиня — пожилая мать, её обирает взрослый сын"
    sys_a = prompts.write_system("20", code="de", adapt=brief)
    assert "ADAPTATION" in sys_a and "Facts come only from the source" not in sys_a
    assert "Facts come only from the source" in prompts.write_system("20", code="de")
    assert brief in prompts.write_user("t", "src", code="de", adapt=brief)
    assert "ADAPTS" in prompts.check_system("de", True, adapted=True)
    assert brief in prompts.check_user("s", "src", (100, 200), 150, adapt=brief)


def test_script_notes_are_stripped():
    from storystudio import script
    md = ("## hook | A\n\n- Hallo, sagte sie.\n\nText.\n\n## outro | B\n\nTschüss!\n\n- -\n\n**Anmerkungen:**\n- **X:** geändert\n")
    secs = script.parse(md)
    assert secs[0]["text"] == "- Hallo, sagte sie.\n\nText." and secs[1]["text"] == "Tschüss!"


def test_plan_sections_spread_when_titles_unknown():
    from storystudio.plan_job import assign_sections, _key
    secs = [{"title": "Приветствие", "words": 100}, {"title": "Переезд", "words": 300}, {"title": "Мораль", "words": 100}]
    scenes = [{"section": "Приветствие"}] + [{"section": None} for _ in range(9)]
    assign_sections(scenes, secs)
    got = [s["section"] for s in scenes]
    assert got.count("Приветствие") == 2 and got.count("Переезд") == 6 and got.count("Мораль") == 2 and got[-1] == "Мораль"
    assert _key("2. «Переезд»") == _key("переезд")


def test_ui_language_in_service_texts(client):
    from storystudio import prompts
    s = prompts.plan_system("de")
    assert prompts.uiz(s, "ru") == s and "in Russian" in s
    en = prompts.uiz(s, "en")
    assert "are in English (the program's interface language)" in en and "German" in en  # язык рассказа не меняется
    assert "по-русски" not in prompts.uiz(prompts.plan_user("## hook | X\nТекст", 60, "cine"), "uk")
    client.put("/api/settings", json={"ui_language": "uk"})
    assert prompts.ui_code() == "uk"
