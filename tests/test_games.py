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
    blocked = tools._blocklist(PROMPTS_DIR / "blocklist.txt").entries[0].rstrip("*")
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
    assert games.menu_games(off) == ["memory_game", "pong"]
    with pytest.raises(games.GameError):
        games.start_from_menu("word_game", {}, "cs", off, slot)
