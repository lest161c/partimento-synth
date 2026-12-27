import pytest
from scores import make_score

from partimento_synth.figures import bass_line, figure_bass
from partimento_synth.harmony import find_harmonies


def harmonies(score):
    return find_harmonies(score, bass_line(score)[0])


def names(score):
    return [(h.symbol, h.numeral) for h in harmonies(score)]


def test_inversions(tmp_path):
    score = make_score(
        tmp_path,
        "E5:4 G5:4 G5:4 F5:4 E5:4",
        "G4:4 C5:4 E5:4 D5:4 C5:4",
        "C4:4 C4:4 C4:4 B4:4 G4:4",
        "C3:4 E3:4 G3:4 G3:4 C3:4",
    )
    assert names(score) == [
        ("C", "I"),
        ("C/E", "I6"),
        ("C/G", "I64"),
        ("G7", "V7"),
        ("C", "I"),
    ]


def test_applied_dominant(tmp_path):
    score = make_score(
        tmp_path,
        "E5:2 A4:2 B4:2 C5:2",
        "G4:2 D5:2 D5:2 G4:2",
        "C4:2 C4:2 F4:2 E4:2",
        "C3:2 F#3:2 G3:2 C3:2",
    )
    assert names(score) == [("C", "I"), ("D7/F#", "V65/V"), ("G7", "V7"), ("C", "I")]


def test_suspended_dominant(tmp_path):
    score = make_score(
        tmp_path,
        "E5:4 C5:4 B4:4 C5:4",
        "G4:4 F4:4 F4:4 E4:4",
        "C4:4 D4:4 D4:4 G4:4",
        "C3:4 G2:4 G2:4 C3:4",
    )
    assert names(score) == [("C", "I"), ("G7sus4", "V7sus4"), ("G7", "V7"), ("C", "I")]


def test_picardy_third_and_neapolitan(tmp_path):
    score = make_score(
        tmp_path,
        "C5:4 Db5:4 B4:4 C5:4",
        "G4:4 Ab4:4 G4:4 G4:4",
        "Eb4:4 F4:4 D4:4 E4:4",
        "C3:4 F3:4 G3:4 C3:4",
        fifths=-3,
        mode="minor",
    )
    assert names(score) == [("Cm", "i"), ("Db/F", "N6"), ("G", "V"), ("C", "I")]


def test_modulation_is_read_in_the_new_key(tmp_path):
    score = make_score(
        tmp_path,
        "E5:2 D5:2 E5:4 D5:4 C5:4 B4:4 A4:2 F#4:2 G4:4 D5:4 C5:2 B4:2 C5:8",
        "G4:2 G4:2 G4:4 A4:4 A4:4 G4:4 E4:2 D4:2 D4:4 G4:4 E4:2 D4:2 E4:8",
        "C4:2 B3:2 C4:4 F#4:4 E4:4 D4:4 C4:2 C4:2 B3:4 B3:4 G3:2 G3:2 G3:8",
        "C3:2 G3:2 C3:4 D3:4 A2:4 B2:4 C3:2 D3:2 G2:4 G2:4 C3:2 G2:2 C3:8",
    )
    keys = [score.key_name(h.key, h.mode) for h in harmonies(score)]
    assert keys[0] == keys[-1] == "C major"
    assert "G major" in keys


def test_an_unaccompanied_line_has_no_chords(tmp_path):
    score = make_score(tmp_path, "r:4 G5:4 E5:4", "C4:1 D4:1 E4:1 F4:1 G4:4 C4:4")
    assert harmonies(score)[0].t == 4


@pytest.mark.parametrize(
    ("upper", "middle", "bass", "expected"),
    [
        ("E5:2 F5:2", "G4:2 G4:2", "C3:2 B2:2", [[], ["6", "5"]]),
        ("C5:2 B4:2", "G4:2 G4:2", "C3:2 D3:2", [[], ["6", "4"]]),
        ("C5:1 B4:1 C5:2", "D5:2 E5:2", "G3:2 C3:2", [["5", "4"], ["3"], []]),
    ],
)
def test_figures(tmp_path, upper, middle, bass, expected):
    score = make_score(tmp_path, upper, middle, bass)
    signs = [f.signs for f in figure_bass(score, bass_line(score)[0], "beat")]
    assert signs == expected
