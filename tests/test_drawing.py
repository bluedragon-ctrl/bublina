import pytest

from app import drawing, tools
from app.config import Settings

SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
CAT = ('<svg viewBox="0 0 100 100">'
       '<circle cx="50" cy="60" r="25" fill="orange" stroke="#333" stroke-width="2"/>'
       '<g><circle cx="42" cy="55" r="3"/><circle cx="58" cy="55" r="3"/></g>'
       '<rect x="0" y="85" width="100" height="15" fill="green"/></svg>')


@pytest.fixture
def canvas():
    c = drawing.Canvas()
    c.draw(CAT, "kočka")
    return c


def test_draw_gives_every_shape_an_id_but_the_page_never_sees_them(canvas):
    with_ids = canvas.svg(ids=True)
    for n in range(1, 6):
        assert f'id="s{n}"' in with_ids
    assert '<g id="s2"><circle id="s3" cx="42"' in with_ids
    assert "id=" not in canvas.svg()
    assert canvas.svg() == tools.clean_svg(CAT)


def test_claude_sees_the_picture_with_ids_until_it_is_old(canvas):
    note = canvas.for_claude()
    assert "kočka" in note and "edit_picture" in note and 'id="s1"' in note
    for _ in range(drawing.CANVAS_TURNS - 1):
        canvas.turn_done(used=False)
    assert canvas.for_claude()
    canvas.turn_done(used=False)
    assert canvas.for_claude() is None
    canvas.turn_done(used=True)
    assert canvas.for_claude()
    assert drawing.Canvas().for_claude() is None


def test_guessing_game_title_stays_secret():
    c = drawing.Canvas()
    c.draw(CAT, "?")
    assert "(a guessing game)" in c.for_claude()


def test_edit_removes_changes_and_adds(canvas):
    picture, done, added = canvas.edit({
        "remove": ["s5"],
        "change": [{"id": "s1", "fill": "royalblue", "stroke-width": ""}],
        "add": [{"shapes": '<circle cx="50" cy="20" r="5" fill="gold"/>'},
                {"shapes": '<rect x="0" y="0" width="100" height="40" fill="skyblue"/>',
                 "behind": "s1"}],
    })
    assert done == {"title": "kočka", "removed": ["s5"], "changed": ["s1"], "added": 2}
    assert added == ["s6", "s7"]
    assert picture == (
        SVG_OPEN + '<rect x="0" y="0" width="100" height="40" fill="skyblue"/>'
        '<circle cx="50" cy="60" r="25" fill="royalblue" stroke="#333"/>'
        '<g><circle cx="42" cy="55" r="3"/><circle cx="58" cy="55" r="3"/></g>'
        '<circle cx="50" cy="20" r="5" fill="gold"/></svg>')
    assert picture == canvas.svg()
    # ids keep counting, so an old id never names a new shape
    assert canvas.edit({"add": [{"shapes": '<circle r="1"/>'}]})[2] == ["s8"]


def test_edit_reaches_shapes_inside_groups(canvas):
    canvas.edit({"remove": ["s3"], "change": [{"id": "s4", "fill": "blue"}],
                 "add": [{"shapes": '<ellipse rx="2" ry="1"/>', "behind": "s4"}]})
    assert '<g id="s2"><ellipse id="s6" rx="2" ry="1"/><circle id="s4" cx="58" cy="55" r="3" ' \
           'fill="blue"/></g>' in canvas.svg(ids=True)


def test_edit_can_rename_the_picture(canvas):
    assert canvas.edit({"title": " tygr ", "change": [{"id": "s1", "fill": "gold"}]})[1]["title"] == "tygr"
    assert "tygr" in canvas.for_claude()


@pytest.mark.parametrize("change, message", [
    ({}, "nothing to change"),
    ({"remove": ["s99"]}, "no shape with id 's99'"),
    ({"change": [{"fill": "red"}]}, "needs an \"id\""),
    ({"change": [{"id": "s1", "fill": "url(#x)"}]}, "not allowed"),
    ({"change": [{"id": "s1", "onclick": "alert(1)"}]}, "not allowed"),
    ({"add": [{"shapes": "<text>hi</text>"}]}, "nothing to add"),
    ({"add": [{"shapes": "<circle"}]}, "not valid"),
    ({"add": [{"shapes": '<circle r="1"/>', "behind": "s42"}]}, "no shape"),
    ({"add": [{"shapes": '<circle r="1"/>' * drawing.MAX_PICTURE_ELEMENTS}]}, "too detailed"),
    ({"remove": ["s1", "s2", "s5"]}, "no shapes"),
    ({"remove": ["s1"] * (drawing.MAX_EDIT_ITEMS + 1)}, "too many"),
])
def test_bad_edits_change_nothing(canvas, change, message):
    before = canvas.svg(ids=True)
    with pytest.raises(drawing.PictureError, match=message):
        canvas.edit(change)
    assert canvas.svg(ids=True) == before
    assert canvas.next_id == 6


def test_added_shapes_are_cleaned_like_a_drawing(canvas):
    canvas.edit({"add": [{"shapes": '<circle r="2" onload="alert(1)" fill="red"/><script>x</script>'
                                    '<image href="https://example.com/x.png"/>'}]})
    svg = canvas.svg()
    assert '<circle r="2" fill="red"/></svg>' in svg
    for word in ("onload", "script", "image", "href"):
        assert word not in svg


def test_edit_without_a_picture_says_to_draw():
    with pytest.raises(drawing.PictureError, match="draw_picture"):
        drawing.Canvas().edit({"remove": ["s1"]})


def test_snapshot_and_restore(canvas):
    saved = canvas.snapshot()
    canvas.edit({"remove": ["s5"]})
    canvas.draw('<svg><rect width="1" height="1"/></svg>', "x")
    canvas.restore(saved)
    assert canvas.title == "kočka" and canvas.svg() == tools.clean_svg(CAT)
    canvas.edit({"remove": ["s5"]})  # the restored copy is independent of the snapshot
    canvas.restore(saved)
    assert 'id="s5"' in canvas.svg(ids=True)


# ------------------------------------------------------------------ as tools


def test_run_edit_picture(canvas):
    call = tools.run("edit_picture", {"change": [{"id": "s1", "fill": "red"}],
                                      "add": [{"shapes": '<circle r="1"/>'}]},
                     Settings(), canvas=canvas)
    assert call.ok and call.picture == canvas.svg() and 'fill="red"' in call.picture
    assert call.input == {"title": "kočka", "changed": ["s1"], "added": 1}
    assert "New shapes: s6." in call.result


def test_run_edit_picture_reports_errors(canvas):
    call = tools.run("edit_picture", {"remove": ["s77"]}, Settings(), canvas=canvas)
    assert call.ok is False and call.result.startswith("error: no shape") and call.picture is None


def test_run_draw_picture_puts_it_on_the_canvas():
    canvas = drawing.Canvas()
    call = tools.run("draw_picture", {"title": "kočka", "svg": CAT}, Settings(), canvas=canvas)
    assert call.ok and call.picture == canvas.svg() and canvas.title == "kočka"


def test_edit_picture_comes_and_goes_with_drawing():
    names = [t["name"] for t in tools.definitions(Settings())]
    assert names.index("edit_picture") == names.index("draw_picture") + 1
    off = Settings(drawing_enabled=False)
    assert "edit_picture" not in [t["name"] for t in tools.definitions(off)]
    canvas = drawing.Canvas()
    canvas.draw(CAT, "x")
    assert tools.run("edit_picture", {"remove": ["s5"]}, off, canvas=canvas).ok is False


# ------------------------------------------------------------------ bigger pictures (a persona's limits)

def _circles(n):
    return "<svg>" + '<circle cx="5" cy="5" r="1"/>' * n + "</svg>"


def test_a_persona_can_allow_bigger_pictures():
    small, big = drawing.Canvas(), drawing.Canvas(drawing.Limits(max_shapes=150,
                                                                  max_svg_chars=20000))
    picture = _circles(120)  # more shapes and characters than the defaults allow
    with pytest.raises(drawing.PictureError, match="too detailed"):
        small.draw(picture, "kruhy")
    big.draw(picture, "kruhy")
    with pytest.raises(drawing.PictureError, match="too detailed"):
        big.edit({"add": [{"shapes": '<circle r="1"/>' * 31}]})
    big.edit({"add": [{"shapes": '<circle r="1"/>' * 30}]})
    with pytest.raises(drawing.PictureError, match="under 20000"):
        big.draw("<svg>" + " " * 20000 + '<circle r="1"/></svg>', "x")


def test_a_persona_can_keep_the_picture_in_view_longer():
    c = drawing.Canvas(drawing.Limits(keep_turns=10))
    c.draw(CAT, "kočka")
    for _ in range(9):
        c.turn_done(used=False)
    assert c.for_claude()
    c.turn_done(used=False)
    assert c.for_claude() is None


def test_the_tool_says_how_big_a_bigger_picture_may_be():
    def description(limits=drawing.DEFAULT_LIMITS):
        return next(t["description"] for t in tools.definitions(Settings(), limits)
                    if t["name"] == "draw_picture")
    assert "15 to 30 shapes" in description()
    bigger = description(drawing.Limits(max_shapes=160))
    assert "15 to 30" not in bigger and "at most 160" in bigger


# ------------------------------------------------------------------ undo (the easel)

def test_undo_goes_back_one_drawing_or_change_at_a_time(canvas):
    first = canvas.svg()
    canvas.edit({"change": [{"id": "s1", "fill": "blue"}]})
    canvas.draw('<svg><rect width="5" height="5"/></svg>', "čtverec")
    assert canvas.for_page()["can_undo"]
    assert canvas.undo()["title"] == "kočka" and 'fill="blue"' in canvas.svg()
    assert canvas.undo()["picture"] == first
    page = canvas.undo()  # before the first picture: empty
    assert page == {"picture": None, "title": "", "can_undo": False}
    with pytest.raises(drawing.PictureError, match="nothing to undo"):
        canvas.undo()


def test_claude_hears_about_undo_once(canvas):
    canvas.edit({"add": [{"shapes": '<circle r="2"/>'}]})
    canvas.undo()
    note = canvas.for_claude()
    assert note.startswith("The child pressed the undo button once") and "s6" not in note
    canvas.turn_done(used=False)
    assert "undo" not in canvas.for_claude()
    canvas.undo()
    assert canvas.for_claude() == ("The child pressed the undo button once, so your last "
                                   "change is gone. The screen is empty now.")


def test_ids_are_never_reused_after_undo(canvas):
    canvas.edit({"add": [{"shapes": '<circle r="2"/>'}]})  # s6
    canvas.undo()
    _, _, added = canvas.edit({"add": [{"shapes": '<circle r="3"/>'}]})
    assert added == ["s7"]
    canvas.draw('<svg><rect width="5" height="5"/></svg>', "čtverec")
    assert 'id="s8"' in canvas.svg(ids=True)


def test_undo_keeps_only_the_last_steps():
    c = drawing.Canvas()
    for n in range(drawing.UNDO_STEPS + 5):
        c.draw(f'<svg><circle r="{n + 1}"/></svg>', str(n))
    for _ in range(drawing.UNDO_STEPS):
        c.undo()
    assert c.title == "4" and not c.for_page()["can_undo"]


def test_a_failed_turn_also_forgets_its_undo_step(canvas):
    before = canvas.snapshot()
    canvas.edit({"remove": ["s1"]})
    canvas.restore(before)
    canvas.undo()
    assert canvas.empty  # the restored history: just the empty canvas before the cat
