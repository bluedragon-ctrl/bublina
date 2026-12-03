import pytest

from app import tools, wordgame
from app.config import PROMPTS_DIR, Settings


@pytest.fixture
def s():
    return Settings(prompts_dir=PROMPTS_DIR)


def test_letters_ignore_accents_and_uncover_every_copy():
    game = wordgame.new_game("kočka", "zvíře")
    assert game.board() == [None] * 5
    assert "2 times" in game.guess_letter("k")
    assert game.guess_letter("C").startswith("Yes")
    assert game.board_text() == "K _ Č K _"
    assert "already guessed" in game.guess_letter("č")
    assert game.guessed == ["K", "C"]


def test_winning_and_losing():
    game = wordgame.new_game("pes")
    for letter in "PE":
        game.guess_letter(letter)
    assert "PES" in game.guess_letter("s") and game.status == "won"
    with pytest.raises(wordgame.GameError):
        game.guess_letter("a")

    game = wordgame.new_game("pes")
    for i, letter in enumerate("ABCDFGHI"):
        assert game.bubbles_left == wordgame.BUBBLES - i
        result = game.guess_letter(letter)
    assert game.status == "lost" and "PES" in result
    page = game.for_page()
    assert page["word"] == "PES" and page["board"] == [None, None, None]


def test_word_guesses():
    game = wordgame.new_game("Žirafa")
    assert "No" in game.guess_word("slon") and game.wrong == ["SLON"]
    assert game.guess_word("zirafa").startswith("Right") and game.status == "won"


def test_the_page_doesnt_get_the_word_while_playing():
    game = wordgame.new_game("kočka")
    game.guess_letter("o")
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
        wordgame.new_game("kočka").guess_letter(letter)


def test_the_tool_keeps_the_word_off_the_card(s):
    slot = wordgame.Slot()
    call = tools.run("word_game", {"action": "start", "word": "Kočka", "hint": "zvíře"}, s, slot)
    assert call.ok and call.input == {"action": "start", "hint": "zvíře", "letters": 5}
    assert "KOČKA" not in f"{call.input} {call.result} {call.game}".upper()
    assert slot.game.word == "KOČKA"
    assert "KOČKA" in slot.prompt_line()

    call = tools.run("word_game", {"action": "guess", "letter": "á"}, s, slot)
    assert call.input == {"action": "guess", "letter": "A"} and call.game["board"][-1] == "A"
    call = tools.run("word_game", {"action": "give_up"}, s, slot)
    assert call.game["word"] == "KOČKA" and slot.prompt_line() is None


def test_the_tool_refuses_moves_without_a_game_and_blocked_words(s):
    slot = wordgame.Slot()
    call = tools.run("word_game", {"action": "guess", "letter": "a"}, s, slot)
    assert not call.ok and "start one" in call.result
    blocked = tools._blocklist(PROMPTS_DIR / "blocklist.txt").entries[0].rstrip("*")
    call = tools.run("word_game", {"action": "start", "word": blocked.replace(" ", "")}, s, slot)
    assert not call.ok and slot.game is None
