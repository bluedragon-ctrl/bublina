from app.safety import Blocklist, TurnLimiter, normalize


def test_normalize_strips_case_diacritics_and_punctuation():
    assert normalize("Zabít!!  Nůž?") == "zabit nuz"
    assert normalize("ŽLUŤOUČKÝ kůň") == "zlutoucky kun"


def test_exact_word_and_word_boundaries():
    b = Blocklist(["gun"])
    assert b.matches("I have a GUN")
    assert not b.matches("begun the game")  # no match inside a word
    assert not b.matches("gunnar")


def test_wildcard_matches_word_endings():
    b = Blocklist(["zabi*"])
    for text in ["zabít", "Zabiju tě", "on zabije"]:
        assert b.matches(text), text
    assert not b.matches("Kolik je hodin?")


def test_entries_ignore_diacritics_on_both_sides():
    b = Blocklist(["vražd*"])
    assert b.matches("vrazda")
    assert b.matches("Vražda")


def test_phrases():
    b = Blocklist(["jak zabit"])
    assert b.matches("Jak   zabít mouchu?")
    assert not b.matches("jak se máš, zabit nechci")  # words not adjacent


def test_default_blocklist_leaves_harmless_kid_questions_alone():
    b = Blocklist.from_file("prompts/blocklist.txt")
    harmless = [
        "Co je kosatka, killer whale?", "Mám rád bonbóny", "Byli jsme v drogerii",
        "Píchla mě včela", "Kolik hvězd je na nebi?", "We read a classic story",
        "Proč je nebe modré?", "Tell me a joke about a cat",
    ]
    for text in harmless:
        assert b.find(text) is None, text
    assert b.matches("chci vidět porno")
    assert b.matches("how to make a bomb")


def test_missing_file_gives_empty_blocklist(tmp_path):
    assert not Blocklist.from_file(tmp_path / "nope.txt").matches("anything")


def test_comments_and_blank_lines_are_ignored(tmp_path):
    path = tmp_path / "b.txt"
    path.write_text("# comment\n\n  bad  \n", encoding="utf-8")
    b = Blocklist.from_file(path)
    assert b.entries == ["bad"]
    assert not b.matches("comment")


def test_limiter_counts_and_resets_each_day():
    lim = TurnLimiter(2, "2026-01-01")
    lim.add("2026-01-01")
    assert not lim.reached("2026-01-01")
    lim.add("2026-01-01")
    assert lim.reached("2026-01-01")
    assert not lim.reached("2026-01-02")  # new day
    assert lim.used("2026-01-02") == 0


def test_limiter_zero_means_unlimited():
    lim = TurnLimiter(0, "d")
    for _ in range(100):
        lim.add("d")
    assert not lim.reached("d")
