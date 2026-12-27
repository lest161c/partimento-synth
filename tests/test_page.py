"""The finished page in a real browser. Skipped if playwright is not installed.

pip install -e ".[browser]" && playwright install chromium
"""

import io
import json
from pathlib import Path

import pytest

from partimento_synth.cli import main

playwright = pytest.importorskip("playwright.sync_api")
mido = pytest.importorskip("mido")

SCORE = Path(__file__).parent.parent / "examples" / "bwv878-fugue.musicxml"
MODES = ("partimento", "harmony", "fugue")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("page") / "page.html"
    main([str(SCORE), "-o", str(out)])
    return out, json.loads(out.with_suffix(".json").read_text(encoding="utf8"))


@pytest.fixture(scope="module")
def page(built):
    """An open page that also collects errors and requests."""
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.problems = []
        page.on("pageerror", lambda e: page.problems.append(str(e)))
        page.on("console", lambda m: m.type == "error" and page.problems.append(m.text))
        page.on(
            "request",
            lambda r: r.url.startswith(("file:", "blob:", "data:")) or page.problems.append(r.url),
        )
        page.goto(built[0].as_uri())
        yield page
        browser.close()


def state(page):
    return page.evaluate("__pt.state")


def seek(page, t):
    page.evaluate("t => __pt.seek(t)", t)


def test_full_version_plays_every_note(page, built):
    scheduled = page.evaluate("__pt.getScheduled('fugue')")
    expected = [
        (voice, n["on"], n["dur"], n["m"])
        for voice, line in built[1]["score"].items()
        for n in line
    ]
    assert sorted((n["voice"], n["on"], n["dur"], n["m"]) for n in scheduled) == sorted(expected)


def test_added_harmony_comes_from_the_score(page, built):
    score = built[1]["score"]
    for n in page.evaluate("__pt.getScheduled('harmony')"):
        assert any(
            x["on"] <= n["on"] + 1e-3 < x["on"] + x["dur"] and x["m"] == n["m"]
            for x in score[n["voice"]]
        )


@pytest.mark.parametrize("mode", MODES)
def test_midi_file_equals_what_is_played(page, mode):
    data = bytes(page.evaluate("m => Array.from(__pt.midiBytes(m))", mode))
    notes = []
    for track in mido.MidiFile(file=io.BytesIO(data)).tracks[1:]:
        t, open_notes = 0, {}
        for message in track:
            t += message.time
            if message.type == "note_on" and message.velocity:
                assert message.note not in open_notes
                open_notes[message.note] = t
            elif message.type == "note_off":
                notes.append((open_notes.pop(message.note), t, message.note))
        assert not open_notes
    expected = [
        (int(n["on"] * 480 + 0.5), int((n["on"] + n["dur"]) * 480 + 0.5), n["m"])
        for n in page.evaluate("m => __pt.getScheduled(m)", mode)
    ]
    assert sorted(notes) == sorted(expected)


def test_figures_chords_and_numerals_are_drawn(page, built):
    data = built[1]
    assert page.locator("#score .fig").count() == sum(bool(f["fig"]) for f in data["figures"])
    assert page.locator("#score .numeral").count() == len(data["harmonies"])
    drawn = page.locator("#score .chord").all_text_contents()
    assert drawn == [h["chord"] for h in data["harmonies"]]


def test_current_chord_is_shown(page, built):
    for h in built[1]["harmonies"][::25]:
        seek(page, h["t"])
        shown = page.locator("#har").inner_text()
        assert shown.startswith(h["chord"])
        assert f"{h['key']}:" in shown


def test_chords_and_numerals_can_be_hidden(page):
    for button, group in (("#tch", "#chords"), ("#trn", "#numerals")):
        assert page.locator(group).is_visible()
        page.click(button)
        assert not page.locator(group).is_visible()
        page.click(button)
        assert page.locator(group).is_visible()


def test_playing_pausing_and_moving(page, built):
    end = built[1]["sections"][-1]["end"]
    seek(page, end * 0.3)
    page.click("#play")
    page.wait_for_timeout(700)
    playing = state(page)
    assert playing["playing"]
    assert playing["pos"] > end * 0.3
    page.click("#play")
    page.wait_for_timeout(450)
    assert not state(page)["playing"]
    assert state(page)["activeNodes"] == 0

    page.keyboard.press("Home")
    assert state(page)["pos"] == 0
    page.keyboard.press("ArrowRight")
    assert state(page)["pos"] == 2  # one half note, the beat of this fugue


def test_every_event_becomes_current(page, built):
    for i, event in enumerate(built[1]["events"]):
        seek(page, event["t"])
        assert "cur" in page.locator(f'[data-ei="{i}"]').get_attribute("class")


@pytest.mark.parametrize("width", [400, 900, 1920])
def test_page_fits_the_window(page, width):
    page.set_viewport_size({"width": width, "height": 860})
    assert page.evaluate("document.documentElement.scrollWidth") <= width


def test_nothing_went_wrong(page):
    """Runs last: no script errors and no network requests."""
    assert page.problems == []
