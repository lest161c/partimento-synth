"""One miniature for every pattern that the program names."""

import pytest
from scores import make_score

from partimento_synth.cadences import find_cadences
from partimento_synth.figures import bass_line
from partimento_synth.harmony import find_harmonies
from partimento_synth.schemata import find_schemata


def titles(score):
    bass, _ = bass_line(score)
    return [e.title for e in find_schemata(score, bass, find_harmonies(score, bass))]


def triads(bass):
    """Three upper voices with a plain triad over every bass note, two quarters each."""
    scale = "CDEFGAB"
    voices = ["", "", "", ""]
    for name in bass.split():
        i = scale.index(name[0])
        for k, up in enumerate((4, 2, 7)):
            step = (i + up) % 7
            voices[k] += f"{scale[step]}{5 - (k > 0)}:2 "
        voices[3] += f"{name}:2 "
    return voices


@pytest.mark.parametrize(
    ("title", "bass"),
    [
        ("Romanesca", "C4 G3 A3 E3 F3 C3"),
        ("Monte principale", "C3 F3 D3 G3 E3 A3"),
        ("Circle of fifths", "C4 F3 B3 E3 A3 D3 G3 C3"),
        ("Rising fifths", "F2 C3 G2 D3 A2 E3"),
        ("Falling thirds", "C4 A3 F3 D3"),
    ],
)
def test_bass_motions(tmp_path, title, bass):
    assert title in titles(make_score(tmp_path, *triads(bass)))


def test_stepwise_romanesca(tmp_path):
    score = make_score(
        tmp_path,
        "E5:2 D5:2 C5:2 B4:2 A4:2 G4:2",
        "G4:2 G4:2 E4:2 E4:2 C5:2 C5:2",
        "C3:2 B2:2 A2:2 G2:2 F2:2 E2:2",
    )
    assert "Stepwise Romanesca" in titles(score)


def test_falling_sevenths_and_sixths(tmp_path):
    score = make_score(
        tmp_path,
        "C5:1 B4:2 A4:2 G4:3",
        "F4:2 E4:2 D4:2 E4:2",
        "D3:2 C3:2 B2:2 C3:2",
    )
    assert "Falling 7-6 sequence" in titles(score)


def test_fonte_and_monte(tmp_path):
    fonte = make_score(
        tmp_path,
        "G5:2 F5:2 F5:2 E5:2",
        "E5:2 D5:2 D5:2 C5:2",
        "A4:2 A4:2 G4:2 G4:2",
        "C#4:2 D4:2 B3:2 C4:2",
    )
    assert "Fonte" in titles(fonte)
    monte = make_score(
        tmp_path,
        "Bb5:2 A5:2 C6:2 B5:2",
        "G5:2 F5:2 A5:2 G5:2",
        "C5:2 C5:2 D5:2 D5:2",
        "E4:2 F4:2 F#4:2 G4:2",
    )
    assert "Monte" in titles(monte)


def test_prinner(tmp_path):
    score = make_score(
        tmp_path,
        "G5:4 A5:2 G5:2 F5:2 E5:2",
        "E5:4 C5:2 C5:2 B4:2 G4:2",
        "C4:4 F3:2 E3:2 D3:2 C3:2",
    )
    assert "Prinner" in titles(score)


def test_rule_of_the_octave(tmp_path):
    score = make_score(
        tmp_path,
        "C5:1 B4:1 C5:1 D5:1 D5:1 C5:1 D5:1 C5:1",
        "G4:1 G4:1 G4:1 C5:1 B4:1 A4:1 B4:1 G4:1",
        "E4:1 F4:1 C4:1 A4:1 G4:1 F4:1 F4:1 E4:1",
        "C3:1 D3:1 E3:1 F3:1 G3:1 A3:1 B3:1 C4:1",
    )
    assert "Rule of the Octave" in titles(score)


@pytest.mark.parametrize(
    ("title", "bass"),
    [
        ("Lament bass", "C4:2 Bb3:2 Ab3:2 G3:2 C3:4"),
        ("Chromatic lament bass", "C4:2 B3:2 Bb3:2 A3:2 Ab3:2 G3:2 C3:4"),
    ],
)
def test_laments(tmp_path, title, bass):
    chords = {
        "Lament bass": ("Eb5:2 D5:2 C5:2 B4:2 C5:4", "G4:2 G4:2 F4:2 D4:2 Eb4:4"),
        "Chromatic lament bass": (
            "Eb5:2 D5:2 D5:2 C5:2 C5:2 B4:2 C5:4",
            "G4:2 G4:2 G4:2 F4:2 F4:2 D4:2 Eb4:4",
        ),
    }[title]
    score = make_score(tmp_path, *chords, bass, fifths=-3, mode="minor")
    assert title in titles(score)


def test_quiescenza(tmp_path):
    score = make_score(tmp_path, "Bb4:4 A4:4 B4:4 C5:4", "E4:4 F4:4 F4:4 E4:4", "C3:16")
    assert "Quiescenza" in titles(score)


def test_phrygian_half_cadence(tmp_path):
    score = make_score(
        tmp_path,
        "C5:4 A4:2 B4:2 C5:2 D5:2 E5:4 B4:2 G#4:2 A4:4",
        "A4:4 E4:2 E4:2 A4:2 A4:2 G#4:4 E4:4 E4:4",
        "A3:4 C4:2 B3:2 A3:2 F3:2 E3:4 E3:4 A2:4",
    )
    assert "Phrygian half cadence in A minor" in titles(score)


@pytest.mark.parametrize(
    ("form", "soprano", "alto", "bass"),
    [
        ("semplice", "C5:4 B4:4 C5:8", "E4:4 D4:4 E4:8", "C3:4 G3:4 C3:8"),
        ("composta", "C5:6 B4:2 C5:8", "E4:4 D4:4 E4:8", "C3:4 G3:4 C3:8"),
        ("doppia", "C5:4 B4:1 C5:2 B4:1 C5:8", "E4:4 D4:1 E4:1 D4:2 E4:8", "C3:4 G3:4 C3:8"),
    ],
)
def test_the_three_cadenze(tmp_path, form, soprano, alto, bass):
    score = make_score(tmp_path, soprano, alto, bass)
    cadences, _ = find_cadences(score, bass_line(score)[0])
    assert [e.title for e in cadences] == [f"Final cadence in C major: cadenza {form}"]


def test_a_plain_cadence_is_no_sequence(tmp_path):
    """vi ii V I moves by fifths, but not in a pattern."""
    score = make_score(
        tmp_path,
        "C5:2 D5:2 B4:2 C5:2",
        "E4:2 A4:2 G4:2 G4:2",
        "A3:2 F3:2 G3:2 C3:2",
    )
    assert "Circle of fifths" not in titles(score)
