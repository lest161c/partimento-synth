"""Puts analysis and drawing into the template: one self-contained HTML file."""

import json
import re
import unicodedata
from html import escape
from importlib.resources import files
from pathlib import Path

from .drawing import chord_text, entry_label, key_text, pretty
from .model import EXTRA_VOICES, VOICE_NAMES, as_number
from .wording import NUMBERS, UNITS, capital

SHOWN_DOUBTS = 9


def page_data(score, analysis):
    """Everything that the page script needs, also written as a .json file."""

    def note(n, dur=None):
        dur = n.dur if dur is None else dur
        return {"on": as_number(n.on), "dur": as_number(dur), "m": n.midi, "n": n.name}

    return {
        "score": {v: [note(n) for n in line] for v, line in score.voices.items()},
        "sections": [
            {
                "start": as_number(x.start),
                "end": as_number(x.end),
                "name": pretty(x.name),
                "summary": x.summary,
            }
            for x in analysis.sections
        ],
        "entries": [
            {
                "id": e.code,
                "voice": e.voice,
                "start": as_number(e.start),
                "end": as_number(e.end),
                "noteOns": [as_number(t) for t in e.onsets],
                "role": e.role,
                "startPitch": e.first.name,
                "transform": e.transform,
                "label": entry_label(e),
                "note": e.note,
            }
            for e in analysis.entries
        ],
        "events": [
            {
                "t": as_number(e.t),
                "end": as_number(e.end),
                "type": e.kind,
                "title": e.title,
                "text": e.text,
            }
            for e in analysis.events
        ],
        "bass": [{**note(n, dur), "voice": v} for n, dur, v in analysis.bass],
        "figures": [
            {
                "t": as_number(f.t),
                "dur": as_number(f.dur),
                "fig": f.signs,
                "reduction": [{"voice": v, "m": n.midi, "n": n.name} for v, n in f.realization],
            }
            for f in analysis.figures
        ],
        "harmonies": [
            {
                "t": as_number(h.t),
                "end": as_number(h.end),
                "chord": chord_text(h.symbol),
                "numeral": h.numeral,
                "key": key_text(h),
            }
            for h in analysis.harmonies
        ],
    }


def write_page(out, score, analysis, data, drawing, options):
    template = files(__package__).joinpath("template.html").read_text(encoding="utf8")
    title = options.title or score.meta["title"]
    full = options.full_name or f"The full {'score' if analysis.kind == 'other' else analysis.kind}"
    piece = _piece(score, title, options.tempo)
    unit = UNITS.get(score.bars[0].beat, "beat").removesuffix(" note")
    values = {
        "/*DATA*/": _json(data),
        "/*GEOM*/": _json(drawing.geometry),
        "/*PIECE*/": _json(piece),
        "<!--SCORE-->": drawing.score,
        "<!--GUTTER-->": drawing.gutter,
        "<!--DX-->": drawing.double_sharp,
        "<!--PAGETITLE-->": f"{escape(pretty(title))}: a partimento playthrough",
        "<!--H1-->": f"{escape(pretty(title))}, played through as a partimento",
        "<!--SUB-->": escape(options.subtitle or score.meta["composer"] or score.meta["file"]),
        "<!--FULL-->": escape(full),
        "<!--FULLSHORT-->": "Fugue" if full.endswith("fugue") else "Full",
        "<!--UNIT-->": capital(f"{unit} note" if unit in ("whole", "half") else unit),
        "<!--TMIN-->": str(piece["tmin"]),
        "<!--TMAX-->": str(piece["tmax"]),
        "<!--TEMPO-->": str(piece["tempo"]),
        "<!--NOTES-->": _notes(score, analysis, full, options.credit),
    }
    # One pass over the template, so that text from the score is never taken for a placeholder.
    pattern = re.compile("|".join(map(re.escape, values)))
    Path(out).write_text(pattern.sub(lambda m: values[m[0]], template), encoding="utf8")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _piece(score, title, tempo):
    """Facts about the piece as a whole."""
    beat = score.bars[0].beat
    pitches = [n.midi for n in score.all_notes()]
    low, high = min(pitches), max(pitches)
    printed = (score.tempo or 72) / float(beat)
    slowest, fastest = (36, 104) if beat == 2 else (30, 132) if beat >= 1 else (40, 200)
    slowest, fastest = min(slowest, int(printed)), max(fastest, int(printed) + 1)
    meters = []
    for b in score.bars:
        meter = [b.meter_count, b.meter_unit.bit_length() - 1]
        if not meters or meters[-1][1:] != meter:
            meters.append([as_number(b.start), *meter])
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return {
        "end": as_number(score.end),
        "voices": list(score.voices),
        "names": {v: VOICE_NAMES[v] for v in score.voices},
        "bars": [
            [as_number(b.start), b.number, as_number(b.beat), b.beats, as_number(b.length)]
            for b in score.bars
        ],
        "lo": min(36, low),
        "hi": max(82, high),
        "k0": min(36, low // 12 * 12),
        "k1": max(83, high // 12 * 12 + 11),
        "tempo": tempo or round(min(fastest, max(slowest, printed))),
        "tmin": slowest,
        "tmax": fastest,
        "unit": as_number(beat),
        "meters": meters,
        "fifths": score.fifths,
        "minor": int(score.mode == "minor"),
        "midi": ascii_title[:60],
        "slug": re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-") or "partimento",
    }


# --- the text below the score -----------------------------------------------------------------


def _items(lines):
    return "".join(f"<li>{x}</li>" for x in lines)


def _notes(score, analysis, full, credit):
    chorale = analysis.kind == "chorale"
    count = abs(score.fifths)
    signature = "no sharps or flats"
    if count:
        kind = "sharp" if score.fifths > 0 else "flat"
        signature = f"{NUMBERS[count]} {kind}{'s' if count > 1 else ''}"
    bass = "The lower staff is the partimento: the lowest active voice from beginning to end."
    if len(score.main) > 1:
        bass += (
            f" It is usually the {VOICE_NAMES[score.main[-1]].lower()}. When that voice rests for "
            "two beats or more, the next voice up takes over, and the score says so."
        )
    if chorale:
        upper = (
            "The upper staff has the chorale melody. Its phrases end at the fermatas of the score."
        )
    elif analysis.entries:
        upper = (
            "The upper staff has only the subject entries that sound above the bass. When an entry "
            "begins as the lowest voice and another voice then goes below it, it starts on the "
            "lower staff and moves to the upper one."
        )
    else:
        upper = "No subject was recognised, so the upper staff is empty."
    extra = ""
    if any(v in EXTRA_VOICES for v in score.voices):
        extra = (
            "<p>Added notes are chord notes beyond one line per voice. They sound in the full "
            "version and appear in the roll; the + button switches them on and off.</p>"
        )
    with_bass = (
        " and the melody" if chorale else " and the subject entries" if analysis.entries else ""
    )
    doubts = [escape(d.text) for d in analysis.review[:SHOWN_DOUBTS]]
    doubts = _items(doubts or ["The rules met no doubtful place."])
    if len(analysis.review) > SHOWN_DOUBTS:
        doubts += f"<li>And {len(analysis.review) - SHOWN_DOUBTS} more in the review file.</li>"
    beat = UNITS.get(score.bars[0].beat, "beat").removesuffix(" note")
    beat = f"{beat} note" if beat in ("whole", "half") else beat
    return f"""
 <div><h2>How to read it</h2>
  <p>{bass}</p>
  <p>The numbers below are intervals above that bass. No number means a plain triad (5/3) or a passing note. A sign standing alone alters the third. Signs apply against the key signature ({signature}).</p>
  <p>Above the staves stand chord symbols as in a lead sheet: G/E is a G major chord with E in the bass. Below the figures stand Roman numerals: capitals for major, small letters for minor, raised figures for the inversion, and V/V for the dominant of the dominant. A letter with a colon names a new key, such as g: for G minor. Two buttons at the top hide or show them.</p>
  <p>Patterns of the partimento tradition, such as the circle of fifths, Romanesca, Monte, Fonte, Prinner and the three cadenze, are named above the score.</p>
  <p>{upper} The piano roll shows all the voices as written.</p>
  <ul>{_colour_key(analysis)}</ul>{extra}
  <p>Positions are written bar.beat, with the {beat} as the beat.</p></div>
 <div><h2>Playing it</h2>
  <ul><li><b>Partimento</b>: the bass{with_bass}. Improvise the rest from the figures.</li><li><b>Partimento + harmony</b>: adds held chords from the notes behind the figures.</li><li><b>{escape(full)}</b>: every voice.</li></ul>
  <p>Click the score, the roll or the list to move to that point. <kbd>Space</kbd> plays and pauses, <kbd>←</kbd> <kbd>→</kbd> move by one beat, with <kbd>Shift</kbd> by one bar, and <kbd>Home</kbd> returns to the start. The voice buttons switch the voices on and off.</p>
  <p>The bass line, figures, chords, numerals, schemata, entries and event texts were worked out by rule from the notes of the score. They are not the composer’s, and nobody has edited them. The clef changes and the signs in parentheses were added too.</p></div>
 <div><h2>Sources</h2><ul>{_sources(score, credit)}</ul></div>
 <div><h2>Open to another reading</h2><ul id="unc">{doubts}</ul></div>"""  # noqa: E501


def _colour_key(analysis):
    def key(css, name, text):
        return f'<span class="key {css}">{name}</span>: {text}'

    first = {}
    for e in analysis.entries:
        first.setdefault(e.role, e.first.pitch_class)
    lines = []
    if analysis.kind == "chorale":
        lines.append(key("dux", "Phrase", "a line of the melody when it is first heard"))
        if "comes" in first:
            lines.append(key("comes", "Phrase again", "the same line repeated"))
        return _items(lines)
    if "dux" in first:
        lines.append(key("dux", "Dux", f"the subject as it first appears, on {first['dux']}"))
    if "comes" in first:
        lines.append(key("comes", "Comes", f"the answer, on {first['comes']}"))
    if "entry" in first:
        lines.append(
            key("other", "Other entry", "on another step, or changed in rhythm or direction")
        )
    return _items(lines)


def _sources(score, credit):
    meta = score.meta
    title = f", {meta['title']}" if meta["title"] not in ("", meta["file"]) else ""
    lines = [f"Score file: {meta['file']}{title}"]
    for name, key in (("Encoded by ", "encoder"), ("Source: ", "source"), ("Rights: ", "rights")):
        if meta[key]:
            lines.append(name + meta[key])
    if credit:
        lines.append(credit)
    lines += [f"Reading the file: {w}." for w in score.warnings]
    return _items(map(escape, lines))
