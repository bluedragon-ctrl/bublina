import random
from pathlib import Path

import pytest

from app import games, tools
from app.config import PROMPTS_DIR, Settings
from app.games.memory_game import CELLS, CENTER, PAIRS, MemoryGame
from app.games.pong import GOAL, LIVES, PongGame
from app.games.word_game import BUBBLES, WordGame

STATIC = Path(__file__).resolve().parent.parent / "static"


@pytest.fixture
def s():
    return Settings(prompts_dir=PROMPTS_DIR)


# ------------------------------------------------------------ every game

def test_every_game_has_a_tool_and_a_page_part(s):
    names = [t["name"] for t in tools.definitions(s)]
    for kind, game in games.GAMES.items():
        assert kind in names and game.title
        assert (STATIC / "js" / "games" / f"{kind}.js").is_file(), kind
        assert f'"./games/{kind}.js"' in (STATIC / "js" / "game.js").read_text(encoding="utf-8")


def test_slot_moves_and_ends_a_game():
    slot = games.Slot()
    assert slot.move({"letter": "A"}) is None and slot.end() is None
    slot.game = WordGame("pes")
    assert slot.move({"letter": "p"})["kind"] == "word_game"
    with pytest.raises(games.GameError):
        slot.move({"letter": "x" * 300})
    note = slot.end()
    assert note.startswith("(Note from the word game window") and slot.game is None
    assert slot.end() is None  # reported once


def test_tool_starts_a_game_and_blocks_unsuitable_input(s):
    slot = games.Slot()
    call = tools.run("word_game", {"word": "Kočka", "hint": "zvíře"}, s, slot)
    assert call.ok and call.input == {"hint": "zvíře", "letters": 5}
    assert call.game["kind"] == "word_game" and call.game["status"] == "playing"
    assert "KOČKA" not in f"{call.input} {call.result} {call.game}".upper()
    blocked = tools._blocklist(PROMPTS_DIR).entries[0].rstrip("*")
    call = tools.run("word_game", {"word": "pes", "hint": blocked}, s, slot)
    assert not call.ok and slot.game.word == "KOČKA"  # the old game stays


def test_games_can_be_turned_off(s):
    import dataclasses
    off = dataclasses.replace(s, word_game_enabled=False)
    assert "word_game" not in [t["name"] for t in tools.definitions(off)]
    assert not tools.run("word_game", {"word": "pes"}, off, games.Slot()).ok


# ------------------------------------------------------------ the word game

def test_letters_ignore_accents_and_uncover_every_copy():
    game = WordGame("kočka", "zvíře")
    assert game.board() == [None] * 5
    game.move({"letter": "k"})
    game.move({"letter": "C"})
    assert game.board_text() == "K _ Č K _" and game.last == {"letter": "C", "hit": True}
    game.move({"letter": "č"})
    assert game.last["repeat"] and game.guessed == ["K", "C"] and game.wrong == []


def test_winning_and_losing():
    game = WordGame("pes")
    for letter in "PES":
        game.guess(letter)
    assert game.status == "won"
    with pytest.raises(games.GameError):
        game.guess("a")
    assert "guessed the word PES with 0 wrong guesses" in game.note()

    game = WordGame("pes")
    for i, letter in enumerate("ABCDFGHI"):
        assert game.bubbles_left == BUBBLES - i
        game.guess(letter)
    assert game.status == "lost" and "the word was PES" in game.note()
    page = game.for_page()
    assert page["word"] == "PES" and page["board"] == [None, None, None]


def test_giving_up():
    game = WordGame("kočka")
    game.guess("o")
    game.guess("x")
    game.give_up()
    assert game.status == "given_up"
    assert "closed the game" in game.note() and "_ O _ _ _ with 1 wrong guess" in game.note()


def test_the_page_doesnt_get_the_word_while_playing():
    game = WordGame("kočka")
    game.guess("o")
    page = game.for_page()
    assert "word" not in page and page["board"] == [None, "O", None, None, None]
    assert "KOČKA" not in str(page)


@pytest.mark.parametrize("word", ["", "ab", "dvě slova", "R2D2", "a" * 13])
def test_bad_words_are_refused(word):
    with pytest.raises(games.GameError):
        WordGame(word)


@pytest.mark.parametrize("letter", ["", "ab", "7", "?", None])
def test_bad_letters_are_refused(letter):
    with pytest.raises(games.GameError):
        WordGame("kočka").move({"letter": letter})


def test_long_words_and_the_letter_count_for_claude(s):
    slot = games.Slot()
    call = tools.run("word_game", {"word": "čokoládovník", "hint": "jídlo"}, s, slot)
    assert call.ok and call.input["letters"] == 12 and len(call.game["board"]) == 12
    assert "exactly 12 letters" in call.result
    assert not tools.run("word_game", {"word": "a" * 13}, s, slot).ok


# ------------------------------------------------------------ the memory game

def _pairs(game):
    """Squares of each pair: {(colour, face): [a, b]}."""
    found = {}
    for i, card in enumerate(game.cards):
        if card:
            found.setdefault(card, []).append(i)
    return found


@pytest.mark.parametrize("level", ["easy", "normal"])
def test_memory_deal_has_twelve_pairs_and_bublina_in_the_middle(level):
    game = MemoryGame(level, random.Random(1))
    assert len(game.cards) == CELLS and game.cards[CENTER] is None
    pairs = _pairs(game)
    assert len(pairs) == PAIRS and all(len(squares) == 2 for squares in pairs.values())
    colors = [color for color, _ in pairs]
    assert len(set(colors)) == (PAIRS if level == "easy" else PAIRS // 2)


def test_memory_pairs_misses_and_winning():
    game = MemoryGame("normal", random.Random(2))
    pairs = list(_pairs(game).values())
    (a, b), (c, d) = pairs[0], pairs[1]
    game.move({"card": a})
    game.move({"card": c})
    assert game.last == {"card": c, "miss": [a, c]} and game.open == [a, c] and game.turns == 1
    game.move({"card": a})           # the page turned them back: a can be picked again
    assert game.open == [a]
    game.move({"card": a})
    assert game.last == {"repeat": True} and game.turns == 1
    game.move({"card": b})
    assert game.matched == {a, b} and game.open == [] and game.last["pair"] == [a, b]
    for x, y in pairs[1:]:
        game.turn(x)
        game.turn(y)
    assert game.status == "won" and game.turns == PAIRS + 1
    assert "found all 12 pairs in 13 turns" in game.note()
    with pytest.raises(games.GameError):
        game.turn(c)


def test_memory_page_sees_only_face_up_cards():
    game = MemoryGame("easy", random.Random(3))
    (a, _), (c, _) = list(_pairs(game).values())[:2]
    game.turn(a)
    game.turn(c)
    page = game.for_page()
    assert [i for i, card in enumerate(page["cards"]) if card] == [a, c]
    game.give_up()
    assert all(page_card for i, page_card in enumerate(game.for_page()["cards"]) if i != CENTER)
    assert "closed the game before finishing, with 0 of 12 pairs found in 1 turn" in game.note()


@pytest.mark.parametrize("card", [None, -1, CELLS, CENTER, "3", True, 2.0])
def test_memory_bad_cards_are_refused(card):
    with pytest.raises(games.GameError):
        MemoryGame().move({"card": card})


def test_memory_tool_and_its_level(s):
    slot = games.Slot()
    call = tools.run("memory_game", {"level": "normal"}, s, slot)
    assert call.ok and call.input == {"level": "normal"} and call.game["kind"] == "memory_game"
    assert not any(call.game["cards"])
    assert tools.run("memory_game", {"level": "???"}, s, slot).game["level"] == "easy"
    import dataclasses
    off = dataclasses.replace(s, memory_game_enabled=False)
    assert "memory_game" not in [t["name"] for t in tools.definitions(off)]


# ------------------------------------------------------------ pong

def test_pong_points_win_and_lose():
    game = PongGame("normal")
    assert game.for_page()["lives"] == LIVES == 3 and game.for_page()["goal"] == GOAL
    for n in range(1, GOAL):
        game.move({"score": n, "missed": 0, "hits": n})
    assert game.status == games.PLAYING
    game.move({"score": GOAL, "missed": 0, "hits": GOAL + 2})
    assert game.status == games.WON and "beat you 5 : 0" in game.result()
    with pytest.raises(games.GameError):
        game.move({"score": GOAL})

    game = PongGame("easy")
    game.move({"missed": 1})
    game.move({"missed": 3, "hits": 4})  # a dropped move: totals catch up
    assert game.status == games.LOST and game.for_page()["lives"] == 0
    assert "lost all 3 bubbles" in game.result()


@pytest.mark.parametrize("move", [{"score": -1}, {"score": GOAL + 1}, {"missed": LIVES + 1},
                                  {"hits": "9"}, {"score": True}, {"score": 1.5}])
def test_pong_bad_moves_are_refused(move):
    game = PongGame()
    game.move({"score": 1, "missed": 1, "hits": 2})
    with pytest.raises(games.GameError):
        game.move(move)
    with pytest.raises(games.GameError):
        game.move({"score": 0})  # totals never go down
    assert (game.score, game.missed, game.hits) == (1, 1, 2)


def test_pong_tool_menu_and_stopping(s):
    slot = games.Slot()
    call = tools.run("pong", {"level": "normal"}, s, slot)
    assert call.ok and call.input == {"level": "normal"} and call.game["kind"] == "pong"
    assert tools.run("pong", {"level": "???"}, s, slot).game["level"] == "easy"
    assert games.start_from_menu("pong", {"level": "normal"}, "cs", s, slot)["level"] == "normal"
    slot.move({"score": 2, "missed": 1, "hits": 7})
    note = slot.end()
    assert "stopped the game at 2 : 1" in note and "7 times" in note
    import dataclasses
    off = dataclasses.replace(s, pong_enabled=False)
    assert "pong" not in [t["name"] for t in tools.definitions(off)]
    assert "pong" not in games.menu_games(off)


# ------------------------------------------------------------ the game menu

def test_menu_words_are_all_good_words(s):
    from app.games.word_game import menu_words, _clean_word
    words = menu_words(s.prompts_dir / "words.json")
    assert set(words) == {"cs", "en"}
    for language, entries in words.items():
        assert len(entries) >= 200, language
        for entry in entries:
            _clean_word(entry["word"])
            assert entry["hint"]


def test_menu_starts_games_and_the_slot_remembers_it(s):
    slot = games.Slot()
    page = games.start_from_menu("word_game", {}, "en", s, slot)
    assert page["kind"] == "word_game" and slot.menu
    games.start_from_menu("memory_game", {"level": "normal"}, "cs", s, slot)
    assert slot.game.level == "normal"
    slot.end()
    assert not slot.menu and slot.game is None
    tools.run("memory_game", {"level": "easy"}, s, slot)
    assert not slot.menu  # Claude's game ends with Claude's comment
    import dataclasses
    off = dataclasses.replace(s, word_game_enabled=False)
    assert games.menu_games(off) == ["memory_game", "pong", "number_bubbles", "echo_game"]
    with pytest.raises(games.GameError):
        games.start_from_menu("word_game", {}, "cs", off, slot)


# ------------------------------------------------------------ number bubbles

from app.games import echo_game as echo  # noqa: E402
from app.games import number_bubbles as nb  # noqa: E402

RANGES = {  # level -> (largest operand or result, ops)
    "count_10": (10, {"count"}), "add_10": (10, {"+"}), "addsub_10": (10, {"+", "-"}),
    "addsub_20": (20, {"+", "-"}), "tens_100": (100, {"+", "-"}), "addsub_100": (100, {"+", "-"}),
    "times_easy": (100, {"*"}), "times_all": (100, {"*"}), "divide": (100, {"/"}),
    "muldiv_mix": (100, {"*", "/"}),
}


@pytest.mark.parametrize("level", nb.LEVEL_IDS)
def test_number_problems_keep_to_their_level(level):
    rng = random.Random(level)
    most, ops = RANGES[level]
    seen_ops = set()
    for _ in range(1000):
        p = nb._problem(level, None, rng)
        a, b, ans, op = p["a"], p["b"], p["answer"], p["op"]
        seen_ops.add(op)
        assert op in ops
        assert 0 <= ans <= most and 0 <= a <= most and 0 <= b <= most
        assert ans == {"count": a, "+": a + b, "-": a - b, "*": a * b,
                       "/": a // b if b else -1}[op]
        if op == "/":
            assert a % b == 0 and 2 <= b <= 10 and 1 <= ans <= 10
        if op == "*":
            assert p["table"] in (nb.EASY_TABLES if level == "times_easy" else range(2, 11))
        if level == "addsub_100":
            assert (a % 10 + b % 10 >= 10) if op == "+" else (a % 10 < b % 10)
        if level == "tens_100":
            assert a % 10 == 0 or b % 10 == 0 or b == a % 10
        if level == "count_10":
            assert 1 <= ans <= 10 and p["thing"] in nb.THINGS
        wrong = nb._wrong_answers(p, level, rng)
        assert len(wrong) == nb.choices_for(level) - 1 == len(set(wrong))
        assert ans not in wrong and all((1 if op == "count" else 0) <= n <= 100 for n in wrong)
    assert seen_ops == ops


def test_number_round_has_ten_different_problems_and_a_drilled_table():
    game = nb.NumberBubbles("times_all", 7, rng=random.Random(3))
    assert len(game.problems) == nb.ROUND == len({nb.say(p) for p in game.problems})
    assert all(p["table"] == 7 for p in game.problems)
    for p in game.problems:
        assert sorted(p["choices"]).count(p["answer"]) == 1
    game = nb.NumberBubbles("divide", 4, rng=random.Random(3))
    assert all(p["b"] == 4 for p in game.problems)
    assert nb.NumberBubbles("add_10", 7).table is None          # a table only with × and :
    assert nb.NumberBubbles("times_easy", 7).table is None      # times_easy: 2, 3, 4, 5, 10


def _answer(game, right=True):
    p = game.problems[game.index]
    pick = p["answer"] if right else next(c for c in p["choices"]
                                          if c != p["answer"] and c not in game.tried)
    game.move({"problem": game.index, "answer": pick})
    return pick


def test_number_game_win_with_mistakes_and_next_level():
    game = nb.NumberBubbles("addsub_20", rng=random.Random(1))
    state = game.for_page()
    assert "answer" not in state["problem"] and state["problem"]["choices"]
    _answer(game, right=False)
    assert game.lives == nb.LIVES - 1 and game.index == 0 and game.last["wrong"]
    _answer(game)
    while not game.finished:
        _answer(game)
    assert game.status == games.WON and game.right == nb.ROUND - 1
    assert game.for_page()["problem"] is None
    note = game.result()
    assert "9 right the first time" in note and "chose" in note
    assert "Suggest next level: tens_100" in note and game.suggestion() == "tens_100"


def test_number_game_lost_and_level_down():
    game = nb.NumberBubbles("divide", rng=random.Random(2))
    for _ in range(nb.LIVES):
        if len(game.tried) == len(game.problems[game.index]["choices"]) - 1:
            _answer(game)
        _answer(game, right=False)
    assert game.status == games.LOST
    assert game.for_page()["problem"]["answer"] == game.problems[game.index]["answer"]
    assert game.suggestion() == "times_all" and "ran out" in game.result()
    with pytest.raises(games.GameError):
        _answer(game)


def test_number_game_level_ends_and_stopping():
    top = nb.NumberBubbles("muldiv_mix", rng=random.Random(4))
    while not top.finished:
        _answer(top)
    assert top.suggestion() is None                          # nothing above the top level
    bottom = nb.NumberBubbles("count_10", rng=random.Random(4))
    for _ in range(3):
        _answer(bottom)
    bottom.give_up()
    assert bottom.suggestion() is None and "stopped after 3 of 10" in bottom.result()


@pytest.mark.parametrize("move", [{"problem": 0, "answer": 999}, {"problem": 0, "answer": True},
                                  {"problem": 0}])
def test_number_game_bad_moves_are_refused(move):
    with pytest.raises(games.GameError):
        nb.NumberBubbles("add_10").move(move)


def test_number_game_ignores_double_taps():
    game = nb.NumberBubbles("add_10", rng=random.Random(5))
    first = _answer(game)
    game.move({"problem": 0, "answer": first})               # the same tap again
    assert game.index == 1 and game.lives == nb.LIVES and game.last == {"stale": True}
    wrong = _answer(game, right=False)
    game.move({"problem": 1, "answer": wrong})
    assert game.lives == nb.LIVES - 1


def test_number_game_tool_and_menu(s):
    slot = games.Slot()
    call = tools.run("number_bubbles", {"level": "times_all", "table": 8}, s, slot)
    assert call.ok and call.input == {"level": "times_all", "table": 8}
    assert call.game["kind"] == "number_bubbles" and "answer" not in call.game["problem"]
    assert not tools.run("number_bubbles", {"level": "add_10", "table": 8}, s, slot).ok
    assert not tools.run("number_bubbles", {"level": "algebra"}, s, slot).ok
    assert games.start_from_menu("number_bubbles", {"level": "divide"}, "cs", s, slot)["level"] == "divide"
    assert games.start_from_menu("number_bubbles", {"level": "??"}, "cs", s, slot)["level"] == "add_10"
    import dataclasses
    off = dataclasses.replace(s, number_bubbles_enabled=False)
    assert "number_bubbles" not in [t["name"] for t in tools.definitions(off)]
    assert "number_bubbles" not in games.menu_games(off)


# ------------------------------------------------------------ bubble echo

@pytest.mark.parametrize("level", echo.LEVEL_IDS)
def test_echo_random_sequences_keep_the_rules(level):
    lv = echo.LEVELS[level]
    rng = random.Random(level)
    for _ in range(300):
        seq = echo.random_sequence(lv, rng)
        assert len(seq) == lv.goal and all(0 <= i < lv.bubbles for i in seq)
        for k in range(1, len(seq)):
            if lv.no_repeats:
                assert seq[k] != seq[k - 1]
            if k > 1:
                assert not seq[k] == seq[k - 1] == seq[k - 2]


def test_echo_levels_grow_harder():
    lvs = [echo.LEVELS[k] for k in echo.LEVEL_IDS]
    for easier, harder in zip(lvs, lvs[1:]):
        assert easier.bubbles < harder.bubbles and easier.note_ms > harder.note_ms
        assert easier.goal < harder.goal and easier.lives >= harder.lives
    for lv in lvs:
        assert all(60 <= m <= 83 for m in lv.notes) and list(lv.notes) == sorted(set(lv.notes))


@pytest.mark.parametrize("level", echo.LEVEL_IDS)
def test_echo_every_level_has_songs_that_fit(level):
    songs = echo.songs_for(level)
    assert len(songs) >= 3, level
    for song in songs:
        game = echo.EchoGame(level, song)
        assert game.song == song and len(game.notes) <= echo.LEVELS[level].bubbles
        assert game.notes == sorted(game.notes) and len(game.sequence) == echo.LEVELS[level].goal


def _tap(game, right=True):
    want = game.sequence[game.pos]
    tap = want if right else (want + 1) % len(game.notes)
    game.move({"tap": tap, "at": game.pos, "round": game.length})


def _play_round(game):
    for _ in range(game.length):
        _tap(game)


def test_echo_game_shows_only_this_round_and_is_won():
    game = echo.EchoGame("easy", rng=random.Random(1))
    state = game.for_page()
    assert state["play"] == game.sequence[:1] and state["last"] == {"play": True}
    assert len(state["notes"]) == 4 and state["replays_left"] is None
    _play_round(game)
    assert game.length == 2 and game.last["round_done"] and game.last["play"]
    assert game.for_page()["play"] == game.sequence[:2]
    while not game.finished:
        _play_round(game)
    assert game.status == games.WON and game.best == 8
    assert "played all 8 notes" in game.result() and game.suggestion() == "normal"
    assert "tune" not in game.for_page()                     # random notes: no song to play


def test_echo_mistakes_lives_and_replays():
    game = echo.EchoGame("normal", rng=random.Random(2))
    assert game.length == 2 and game.for_page()["replays_left"] == 3
    _tap(game, right=False)
    assert game.lives == 2 and game.pos == 0 and game.last == {"wrong": game.last["wrong"], "play": False}
    for _ in range(3):
        game.move({"replay": True, "round": game.length})
    assert game.replays == 3 and game.for_page()["replays_left"] == 0
    with pytest.raises(games.GameError):
        game.move({"replay": True, "round": game.length})
    _tap(game, right=False)
    _tap(game, right=False)
    assert game.status == games.LOST and game.suggestion() == "easy"
    assert "before all the bubbles popped" in game.result()
    tiny = echo.EchoGame("tiny", rng=random.Random(2))
    _tap(tiny, right=False)
    assert tiny.last["play"] is True                          # plays again by itself


def test_echo_ignores_stale_taps_and_refuses_bad_ones():
    game = echo.EchoGame("hard", rng=random.Random(3))
    _tap(game)
    game.move({"tap": game.sequence[0], "at": 0, "round": game.length})   # the same tap twice
    assert game.pos == 1 and game.last == {"stale": True}
    game.move({"tap": 0, "at": 0, "round": 99})
    assert game.last == {"stale": True}
    for move in ({"tap": 6, "at": 1, "round": 3}, {"tap": True, "at": 1, "round": 3}, {"round": 3}):
        with pytest.raises(games.GameError):
            game.move(move)


def test_echo_song_mode_plays_the_song_at_the_end():
    game = echo.EchoGame("tiny", "mary-lamb", rng=random.Random(4))
    assert game.for_page()["song_title"]["en"] == "Mary Had a Little Lamb"
    assert game.beats[0] == 1.0
    while not game.finished:
        _play_round(game)
    state = game.for_page()
    assert state["tune"]["notes"] and state["tune"]["tempo"] and "Mary" in game.result()


def test_echo_tool_and_menu(s):
    slot = games.Slot()
    call = tools.run("echo_game", {"level": "normal", "song": "twinkle", "ears_only": True}, s, slot)
    assert call.ok and call.input == {"level": "normal", "song": "twinkle", "ears_only": True}
    assert call.game["ears_only"] and call.game["song_title"]["cs"] == "Hvězdičko, blikej"
    unfit = next(sid for sid in echo.music.songbook() if not echo.fits(sid, "tiny"))
    call = tools.run("echo_game", {"level": "tiny", "song": unfit}, s, slot)
    assert not call.ok and "songs that fit" in call.result
    assert not tools.run("echo_game", {"level": "tiny", "song": "nope"}, s, slot).ok
    assert tools.run("echo_game", {"level": "easy", "ears_only": True}, s, slot).game["ears_only"] is False
    page = games.start_from_menu("echo_game", {"level": "hard", "song": True}, "cs", s, slot)
    assert page["song"] and "song_title" not in page          # a surprise until the end
    slot.game.give_up()
    assert "song_title" in slot.game.for_page()
    import dataclasses
    for off in (dataclasses.replace(s, echo_game_enabled=False), dataclasses.replace(s, music_enabled=False)):
        assert "echo_game" not in [t["name"] for t in tools.definitions(off)]
        assert "echo_game" not in games.menu_games(off)


# ------------------------------------------------------------ the page knows every level

def test_page_has_texts_and_menu_chips_for_every_level():
    i18n = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    main = (STATIC / "js" / "main.js").read_text(encoding="utf-8")
    for level in (*nb.LEVEL_IDS, *echo.LEVEL_IDS):
        assert i18n.count(f"{level}:") >= 2, level        # Czech and English
        assert f'"{level}"' in main, level                # a chip in the game menu
