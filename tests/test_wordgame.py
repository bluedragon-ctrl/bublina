import pytest

from app import tools, wordgame
from app.config import PROMPTS_DIR, Settings


@pytest.fixture
def s():
    return Settings(prompts_dir=PROMPTS_DIR)


def test_letters_ignore_accents_and_uncover_every_copy():
    game = wordgame.new_game("kočka", "zvíře")
    assert game.board() == [None] * 5
    game.guess("k")
    game.guess("C")
    assert game.board_text() == "K _ Č K _" and game.last == {"letter": "C", "hit": True}
    game.guess("č")
    assert game.last["repeat"] and game.guessed == ["K", "C"] and game.wrong == []


def test_winning_and_losing():
    game = wordgame.new_game("pes")
    for letter in "PES":
        game.guess(letter)
    assert game.status == "won"
    with pytest.raises(wordgame.GameError):
        game.guess("a")
    assert "guessed the word PES with 0 wrong guesses" in wordgame.result_note(game)

    game = wordgame.new_game("pes")
    for i, letter in enumerate("ABCDFGHI"):
        assert game.bubbles_left == wordgame.BUBBLES - i
        game.guess(letter)
    assert game.status == "lost" and "the word was PES" in wordgame.result_note(game)
    page = game.for_page()
    assert page["word"] == "PES" and page["board"] == [None, None, None]


def test_giving_up():
    game = wordgame.new_game("kočka")
    game.guess("o")
    game.guess("x")
    game.give_up()
    note = wordgame.result_note(game)
    assert game.status == "given_up" and "closed the game" in note
    assert "_ O _ _ _ with 1 wrong guess" in note


def test_the_page_doesnt_get_the_word_while_playing():
    game = wordgame.new_game("kočka")
    game.guess("o")
    page = game.for_page()
    assert "word" not in page and page["board"] == [None, "O", None, None, None]
    assert "KOČKA" not in str(page)


@pytest.mark.parametrize("word", ["", "ab", "dvě slova", "R2D2", "a" * 13])
def test_bad_words_are_refused(word):
    with pytest.raises(wordgame.GameError):
        wordgame.new_game(word)


@pytest.mark.parametrize("letter", ["", "ab", "7", "?"])
def test_bad_letters_are_refused(letter):
    with pytest.raises(wordgame.GameError):
        wordgame.new_game("kočka").guess(letter)


def test_the_tool_starts_a_game_and_keeps_the_word_off_the_card(s):
    slot = wordgame.Slot()
    call = tools.run("word_game", {"word": "Kočka", "hint": "zvíře"}, s, slot)
    assert call.ok and call.input == {"hint": "zvíře", "letters": 5}
    assert "KOČKA" not in f"{call.input} {call.result} {call.game}".upper()
    assert slot.game.word == "KOČKA" and call.game["status"] == "playing"


def test_the_tool_refuses_bad_and_blocked_words(s):
    slot = wordgame.Slot()
    assert not tools.run("word_game", {"word": "dvě slova"}, s, slot).ok
    blocked = tools._blocklist(PROMPTS_DIR / "blocklist.txt").entries[0].rstrip("*")
    call = tools.run("word_game", {"word": blocked.replace(" ", "")}, s, slot)
    assert not call.ok and slot.game is None
