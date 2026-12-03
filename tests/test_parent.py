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
