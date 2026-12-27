"""The whole program on the example fugue, compared with an analysis edited by hand."""

import json
from pathlib import Path

import pytest

from partimento_synth.cli import main
from partimento_synth.model import as_number
from partimento_synth.musicxml import load
from partimento_synth.pipeline import Options, analyse

HERE = Path(__file__).parent
SCORE = HERE.parent / "examples" / "bwv878-fugue.musicxml"


@pytest.fixture(scope="module")
def analysis():
    return analyse(load(SCORE))


@pytest.fixture(scope="module")
def reference():
    return json.loads((HERE / "data" / "bwv878_reference.json").read_text())


def test_entries_agree_with_the_edited_analysis(analysis, reference):
    found, expected = {e.code for e in analysis.entries}, set(reference["entries"])
    assert len(found & expected) >= 26
    assert len(found - expected) <= 1


def test_figures_agree_with_the_edited_analysis(analysis, reference):
    found = {str(as_number(f.t)): f.signs for f in analysis.figures}
    same = sum(found.get(t) == signs for t, signs in reference["figures"].items())
    assert same >= 230  # of 264


def test_the_stepwise_romanesca_is_named(analysis):
    assert "Stepwise Romanesca" in [e.title for e in analysis.events]


def test_corrections_are_applied():
    edits = {
        "drop_entries": ["S245"],
        "add_entries": ["A222"],
        "figures": {"28": "7", "3.3": "6"},
        "drop_events": ["Tonal answer"],
    }
    analysis = analyse(load(SCORE), Options(edits=edits))
    codes = [e.code for e in analysis.entries]
    assert "S245" not in codes
    assert "A222" in codes
    assert next(f.signs for f in analysis.figures if f.t == 28) == ["7"]
    assert "Tonal answer" not in [e.title for e in analysis.events]
    assert analysis.messages == ["figures: nothing is figured at 3.3"]


def test_command_line_writes_page_data_and_review(tmp_path, capsys):
    out = tmp_path / "page.html"
    main([str(SCORE), "-o", str(out), "--title", "A <Fugue> & more"])
    page = out.read_text(encoding="utf8")
    assert "A &lt;Fugue&gt; &amp; more" in page
    assert 'src="http' not in page
    assert 'href="http' not in page
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf8"))
    assert {"score", "figures", "harmonies", "entries", "events", "bass"} <= set(data)
    assert out.with_suffix(".review.md").exists()
    assert "E major, 4 voices" in capsys.readouterr().out


def test_a_page_made_by_hand_is_not_overwritten(tmp_path):
    out = tmp_path / "mine.html"
    out.write_text("<!DOCTYPE html>precious")
    with pytest.raises(SystemExit, match="not made by this program"):
        main([str(SCORE), "-o", str(out)])
    assert out.read_text().endswith("precious")


def test_missing_file_gives_a_message(tmp_path):
    with pytest.raises(SystemExit, match="cannot read"):
        main([str(tmp_path / "nothing.xml")])
