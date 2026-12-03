import pytest

from app import music


def test_notes_with_lengths_dots_rests_and_bar_lines():
    assert music.parse_notes("C4/4 D#4/8 | Eb4 R/2. F4") == [
        [60, 1.0], [63, 0.5], [63, 0.5], [None, 3.0], [65, 3.0]]


def test_length_defaults_to_quarter_and_carries_on():
    assert music.parse_notes("C4 D4/8 E4 F4/1") == [[60, 1.0], [62, 0.5], [64, 0.5], [65, 4.0]]


def test_czech_h_and_lower_case_are_read():
    assert music.parse_notes("h4/4 c5 r") == [[71, 1.0], [72, 1.0], [None, 1.0]]


def test_tune_is_moved_into_the_piano_range_by_octaves():
    assert [m for m, _ in music.parse_notes("C3 E3 G3")] == [60, 64, 67]
    assert [m for m, _ in music.parse_notes("C6 G6")] == [72, 79]
    assert [m for m, _ in music.parse_notes("B5 C6")] == [71, 72]


@pytest.mark.parametrize("text, message", [
    ("", "no notes"),
    ("R/4 R/2", "only rests"),
    ("C4/3", "can't read note"),
    ("C4/4 Q4", "can't read note"),
    ("C4 " * 65, "too many notes"),
    ("C4/4 " + "x" * 1300, "too long"),
])
def test_bad_tunes(text, message):
    with pytest.raises(music.MusicError, match=message):
        music.parse_notes(text)


def test_too_wide_a_tune_says_so():
    with pytest.raises(music.MusicError, match="spans too many"):
        music.parse_notes("C4 C6")


def test_tempo_is_clamped():
    assert music.tempo_of(30) == 50 and music.tempo_of("140") == 140
    assert music.tempo_of(None) == music.DEFAULT_TEMPO and music.tempo_of(999) == 200


def test_every_song_in_the_songbook_plays_in_range():
    songs = music.songbook()
    assert len(songs) >= 10 and "twinkle" in songs
    for song in songs.values():
        notes, tempo, found = music.tune(song.id)
        assert found is song and tempo == song.tempo
        pitches = [m for m, _ in notes if m is not None]
        assert music.LOWEST_NOTE <= min(pitches) and max(pitches) <= music.HIGHEST_NOTE
        assert song.title_cs and song.title_en


def test_new_tunes_are_limited_in_time():
    music.tune(notes="C4/1 " * 10, tempo=60)   # 40 seconds: fine
    with pytest.raises(music.MusicError, match="too long"):
        music.tune(notes="C4/1 " * 11, tempo=60)
