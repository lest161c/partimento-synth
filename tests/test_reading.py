import pytest
from scores import make_score, musicxml, parse_voice

from partimento_synth.musicxml import InputError, load


def names(score, voice):
    return [n.name for n in score.voices[voice]]


def test_ties_across_the_barline_become_one_note(tmp_path):
    score = make_score(tmp_path, "C5:3 D5:2 E5:3", "C3:8")
    assert [(float(n.on), float(n.dur)) for n in score.voices["S"]] == [(0, 3), (3, 2), (5, 3)]
    assert len(score.voices["B"]) == 1
    assert score.place(score.voices["S"][2].on) == "2.2"


def test_transposing_instruments_sound_at_pitch(tmp_path):
    b_flat = "<transpose><diatonic>-1</diatonic><chromatic>-2</chromatic></transpose>"
    score = make_score(tmp_path, "D5:2 F#5:2", transpose=b_flat)
    assert names(score, "S") == ["C5", "E5"]


def test_last_bass_note_decides_between_major_and_minor(tmp_path):
    upper = "E5:2 G#5:2 A5:4"
    assert make_score(tmp_path, upper, "A3:2 E3:2 A3:4").key_name() == "A minor"
    assert make_score(tmp_path, "E5:2 D5:2 C5:4", "C3:2 G3:2 C3:4").key_name() == "C major"


def test_leading_note_written_as_a_flat_is_renamed(tmp_path):
    score = make_score(tmp_path, "G4:1 Gb4:1 G4:2 C5:4", "C3:4 C3:4", fifths=-3, mode="minor")
    assert names(score, "S")[:3] == ["G4", "F#4", "G4"]
    assert score.voices["S"][1].midi == 66


def test_correct_flats_are_kept(tmp_path):
    """The Neapolitan D flat in C minor belongs to no rising line."""
    score = make_score(tmp_path, "F4:1 Db5:1 C5:2 C5:4", "C3:4 C3:4", fifths=-3)
    assert "Db5" in names(score, "S")


def test_keyboard_layout_is_divided_into_voices(tmp_path):
    voices = [
        "E5:1 F5:1 G5:2 E5:4",
        "C5:2 B4:2 C5:4",
        "G4:1 A4:1 D4:2 G4:4",
        "C3:2 G3:2 C3:4",
    ]
    path = tmp_path / "keyboard.musicxml"
    path.write_text(musicxml([[parse_voice(v) for v in voices]]))
    score = load(path)
    assert "keyboard" in score.meta["voicing"]
    for voice, text in zip("SATB", voices):
        assert names(score, voice) == [n[2] for n in parse_voice(text)]


def test_thick_chords_are_kept_as_added_notes(tmp_path):
    voices = [[parse_voice(f"{n}:4") for n in ("C5", "G4", "E4", "C4", "G3", "E3", "C3")]]
    path = tmp_path / "chord.musicxml"
    path.write_text(musicxml(voices))
    assert sum(1 for _ in load(path).all_notes()) == 7


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("hello", "not readable as XML"),
        ("<html/>", "not a MusicXML score"),
        ("<score-timewise/>", "export part-wise"),
        ('<score-partwise><part id="P1"/></score-partwise>', "no pitched notes"),
    ],
)
def test_unusable_files_are_refused_with_a_reason(tmp_path, content, message):
    path = tmp_path / "bad.xml"
    path.write_text(content)
    with pytest.raises(InputError, match=message):
        load(path)
