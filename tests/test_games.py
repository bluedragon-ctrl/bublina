from pathlib import Path

import pytest

from app import games, tools
from app.config import PROMPTS_DIR, Settings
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
