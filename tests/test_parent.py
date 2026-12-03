def test_parent_needs_pin(client):
    r = client.get("/parent")
    assert 'name="pin"' in r.text and "Kolik" not in r.text


def test_wrong_pin_rejected(client, monkeypatch):
    monkeypatch.setattr("app.server.time.sleep", lambda s: None)
    r = client.post("/parent/login", data={"pin": "0000"})
    assert r.status_code == 401 and "Wrong PIN" in r.text
    assert "bublina_parent" not in client.cookies


def test_parent_sees_todays_log_and_can_log_out(client, fake):
    client.post("/api/chat", json={"text": "Kolik nohou má <b>pavouk</b>?"})
    r = client.post("/parent/login", data={"pin": "4321"})
    assert r.status_code == 200
    assert "Kolik nohou má &lt;b&gt;pavouk&lt;/b&gt;?" in r.text  # escaped
    assert fake.reply in r.text
    assert "Turns used today: 1 / 5" in r.text
    client.post("/parent/logout")
    assert 'name="pin"' in client.get("/parent").text


def test_parent_bad_day_falls_back_to_today(client):
    client.post("/parent/login", data={"pin": "4321"})
    r = client.get("/parent", params={"day": "../../etc/passwd"})
    assert r.status_code == 200


def test_parent_disabled_without_pin(make_client):
    c = make_client(parent_pin="")
    assert "Set <code>PARENT_PIN</code>" in c.get("/parent").text
    c2 = make_client(parent_pin="change-me")
    assert c2.post("/parent/login", data={"pin": "change-me"}).status_code == 401


def test_parent_sees_tool_calls(client, fake):
    from app.tools import ToolCall
    fake.tools = [ToolCall("calculate", {"expression": "6 * 7"}, "42", True, 1)]
    client.post("/api/chat", json={"text": "Kolik je šest krát sedm?"})
    r = client.post("/parent/login", data={"pin": "4321"})
    assert "🔧 calculate(expression=&#x27;6 * 7&#x27;) → 42" in r.text


def test_parent_shows_day_stats_and_cost(make_client, fake):
    c = make_client(tts_price_per_1k_chars=0.3)
    from app.tools import ToolCall
    fake.tools = [ToolCall("calculate", {"expression": "6 * 7"}, "42", True, 1)]
    fake.usage = {"input_tokens": 200_000, "output_tokens": 100_000,
                  "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0}
    c.post("/api/chat", json={"text": "Kolik je šest krát sedm?", "speak": True})
    fake.tools, fake.usage = [], {}
    c.post("/api/chat", json={"text": "Kolik je šest krát sedm?", "speak": True})  # cached audio
    r = c.post("/parent/login", data={"pin": "4321"})
    assert "<b>2</b> turns" in r.text and "calculate 1×" in r.text
    # 0.2M × 0.10 + 0.1M × 0.50 + 1M × 0.01 = 0.08 dollars
    assert "$0.0800" in r.text and "(83% read from the prompt cache)" in r.text
    chars = len(fake.reply)  # spoken once, the second time it came from the cache
    assert f"{chars:,} characters ≈ ${chars / 1000 * 0.3:.3f}" in r.text


def test_parent_sees_drawn_pictures_as_images(client, fake):
    from app.tools import ToolCall
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle r="5"/></svg>'
    fake.tools = [ToolCall("draw_picture", {"title": "kolečko"}, "shown", True, 1, picture=svg)]
    client.post("/api/chat", json={"text": "Nakresli kolečko"})
    r = client.post("/parent/login", data={"pin": "4321"})
    assert '<img class="pic"' in r.text
    assert "data:image/svg+xml,%3Csvg%20xmlns" in r.text and "<circle" not in r.text
