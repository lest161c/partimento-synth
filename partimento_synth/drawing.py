"""Turns the engraved SVG into the scrolling strip of the page.

Adds figures, names and highlights, and works out where each moment lies on the strip, so that the
piano roll and the playhead can share its spacing.
"""

import re
from dataclasses import dataclass
from html import escape

from .engrave import CSS_ROLES, Engraver, glyph_paths, render
from .figures import split_sign
from .harmony import numeral_parts
from .model import VOICE_NAMES, as_number, note_id, pitch_class
from .wording import lower_first

SCALE = 0.047  # page pixels per engraving unit
STAFF_SPACE = 180
GLYPH_SCALE = 0.72
FONT_SIZE = 285
FIGURE_LEADING = int(1.72 * STAFF_SPACE)
DIGIT_WIDTH, SIGN_WIDTH = 179, 120
HARMONY_LEADING = 330  # rows of chord symbols and numerals
MAX_HARMONY_ROWS = 4

# SMuFL figured bass symbols
FIGURE_GLYPHS = {
    "0": "EA50",
    "1": "EA51",
    "2": "EA52",
    "3": "EA54",
    "4": "EA55",
    "5": "EA57",
    "6": "EA5B",
    "7": "EA5D",
    "8": "EA60",
    "9": "EA61",
    "n": "EA65",
    "#": "EA66",
    "x": "EA67",
    "b": "EA64",
    "d": "EA63",
}
SHARP, FLAT, DOUBLE_SHARP = "E262", "E260", "E263"
# Clef -> glyph and its height in staff spaces from the top line.
CLEF_GLYPHS = {"G": ("E050", 3), "F": ("E062", 1), "C": ("E05C", 1)}
# Heights of the signs in a key signature.
SHARP_HEIGHTS = {
    "G": [0, 1.5, -0.5, 1, 2.5, 0.5, 2],
    "F": [1, 2.5, 0.5, 2, 3.5, 1.5, 3],
    "C": [3, 1, 2.5, 0.5, 2, 0, 1.5],
}
FLAT_HEIGHTS = {
    "G": [2, 0.5, 2.5, 1, 3, 1.5, 3.5],
    "F": [3, 1.5, 3.5, 2, 4, 2.5, 4.5],
    "C": [1.5, 0, 2, 0.5, 2.5, 1, 3],
}

NOTE_PATTERN = re.compile(
    r'<g id="(n-[A-Z]-[\w-]+)" class="note[^"]*">(.*?)(?=<g id="n-|<g id="[^"]*" class='
    r'"(?:layer|measure|mRest|rest|space|clef|beam|tuplet|tie|staff|barLine)"|\Z)',
    re.S,
)


@dataclass
class Drawing:
    score: str  # SVG of the strip
    gutter: str  # SVG of the clefs that stay visible
    geometry: dict  # for the page script
    double_sharp: str  # outline used by the piano roll
    figure_count: int


@dataclass
class _NoteBox:
    x: int
    y: int
    top: int
    bottom: int


def pretty(text):
    """Real accidentals instead of # and b after a note name."""
    signs = {"##": "♯♯", "bb": "♭♭", "#": "♯", "b": "♭"}
    return re.sub(r"\b([A-G])(##|bb|#|b)(?![a-z])", lambda m: m[1] + signs[m[2]], text)


def chord_text(symbol):
    """Chord symbol with real accidentals: ``F#m7b5/A`` becomes F♯m7♭5/A."""
    symbol = symbol.replace("m7b5", "m7♭5")
    signs = str.maketrans("#b", "♯♭")
    return re.sub(r"([A-G])(#+|b+)", lambda m: m[1] + m[2].translate(signs), symbol)


def key_text(h):
    """The usual short form for a key: capital for major, small letter for minor."""
    name = pretty(pitch_class(*h.key))
    return name if h.mode == "major" else name.lower()


def entry_label(e):
    if e.label:
        return e.label
    role = {"dux": "Dux", "comes": "Comes", "entry": "Entry"}[e.role]
    form = "" if e.transform == "original" else f" ({e.transform})"
    return f"{role} on {e.first.pitch_class}{form}"


def draw(score, bass, entries, figures, harmonies):
    return _Strip(score, bass, entries, figures, harmonies).draw()


class _Strip:
    def __init__(self, score, bass, entries, figures, harmonies):
        self.score = score
        self.harmonies = harmonies
        self.bass = bass
        self.entries = entries
        self.figures = [f for f in figures if f.signs]
        self.engraver = Engraver(score, bass, entries)
        self.on_lower = {id(n) for n, _ in self.engraver.lower}

    def draw(self):
        svg = render(self.engraver.mei())
        self._read(svg)
        self.anchors = self._anchors()
        signs = {c for f in self.figures for sign in f.signs for c in sign}
        clefs = {glyph for glyph, _ in CLEF_GLYPHS.values()}
        glyphs = glyph_paths(
            sorted({FIGURE_GLYPHS[c] for c in signs} | clefs | {SHARP, FLAT, DOUBLE_SHARP})
        )
        lowest = max(b.bottom for i, b in self.boxes.items() if self._is_lower(i))
        self.figure_y = int(max(self.lower_top + 4 * STAFF_SPACE, lowest) + 1.75 * STAFF_SPACE)
        rows = max((len(f.signs) for f in self.figures), default=1)

        figures = "".join(map(self._figure, self.figures))
        self._place_labels()
        tops = [b.top for b in self.boxes.values()] + [
            y - 0.8 * FONT_SIZE for _, y, _ in self.label_boxes
        ]
        top = min([*tops, self.upper_top - STAFF_SPACE])
        chords, chord_rows = self._chord_row(int(top - 0.45 * STAFF_SPACE))
        numerals_y = int(self.figure_y + rows * FIGURE_LEADING + 0.6 * STAFF_SPACE)
        numerals, numeral_rows = self._numeral_row(numerals_y)
        self.top = int(top - 0.7 * STAFF_SPACE) - chord_rows * HARMONY_LEADING
        bottom = numerals_y + numeral_rows * HARMONY_LEADING - 0.4 * STAFF_SPACE
        self.height = int(bottom) - self.top

        halos = "".join(
            f'<ellipse id="h{i[1:]}" class="halo" cx="{self._centre(i)}" cy="{b.y}" '
            'rx="215" ry="175"/>'
            for i, b in self.boxes.items()
        )
        shapes = "".join(
            f'<path id="g{c}" transform="scale(1,-1)" d="{d}"/>' for c, d in glyphs.items()
        )
        defs = re.sub(r"\n *", "", re.search(r"<defs>(.*?)</defs>", svg, re.S)[1])
        shift = f'<g transform="translate({self.dx} {self.dy})">'
        width, height = round(self.width * SCALE, 1), round(self.height * SCALE, 1)
        strip = (
            '<svg id="score" class="music" role="img" '
            'aria-label="Partimento score: figured bass and subject entries" '
            f'width="{width}" height="{height}" '
            f'viewBox="0 {self.top + self.dy} {self.width} {self.height}">'
            f"<defs>{defs}{shapes}</defs>{shift}{halos}</g>{_compact(self.body)}"
            f"{shift}{figures}{''.join(self.labels)}{chords}{numerals}</g></svg>"
        ).replace("xlink:href", "href")
        return Drawing(
            strip,
            self._gutter(height),
            self._geometry(width, height),
            glyphs[DOUBLE_SHARP],
            len(self.figures),
        )

    # --- reading verovio's output ---

    def _read(self, svg):
        body = svg[svg.index('<g class="page-margin"') :]
        for _ in range(2):  # verovio nests two svg elements
            body = body[: body.rindex("</svg>")]
        self.body = body
        margin = re.search(r'page-margin" transform="translate\((\d+), (\d+)\)', body)
        self.dx, self.dy = int(margin[1]), int(margin[2])
        self.width = int(re.search(r'viewBox="0 0 (\d+)', svg)[1])

        self.boxes = {}
        for note_element, content in NOTE_PATTERN.findall(body):
            head = re.search(r'class="notehead">\s*<use[^>]*translate\((-?\d+), (-?\d+)\)', content)
            stem = re.search(r'class="stem">\s*<path d="M-?\d+ (-?\d+) L-?\d+ (-?\d+)"', content)
            x, y = int(head[1]), int(head[2])
            ends = [int(stem[1]), int(stem[2])] if stem else []
            self.boxes[note_element] = _NoteBox(x, y, min([y - 90, *ends]), max([y + 90, *ends]))
        missing = set(self.engraver.notes) - set(self.boxes)
        if missing:
            raise RuntimeError(f"notes missing from the engraving: {sorted(missing)[:5]}")

        horizontal = re.findall(r'<path d="M-?\d+ (\d+) L\d+ \1" stroke-width="13"', body)
        lines = {int(y) for y in horizontal if horizontal.count(y) >= len(self.score.bars)}
        self.lines = sorted(lines)[:10]
        if len(self.lines) != 10:
            raise RuntimeError("staff lines not recognised")
        self.upper_top, self.lower_top = self.lines[0], self.lines[5]
        self.bar_lines = [
            max(int(x) for x in re.findall(r'class="barLine">\s*<path d="M(\d+)', measure))
            for measure in re.split(r'(?=<g id="[^"]*" class="measure">)', body)[1:]
        ]

    def _is_lower(self, element):
        return id(self.engraver.notes[element]) in self.on_lower

    def _centre(self, element):
        """Whole notes have wider heads."""
        return self.boxes[element].x + (150 if self.engraver.pieces[element][1] >= 4 else 108)

    # --- time and place ---

    def _anchors(self):
        """[(time, x)], both rising."""
        at = {}
        for i in self.boxes:
            t = self.engraver.pieces[i][0]
            at[t] = min(at.get(t, float("inf")), self._centre(i))
        first = min(at)
        if first > 0:  # the piece begins with a rest: start after the signature
            opening = self.body[: self.body.find('class="note')]
            signs = re.findall(
                r'class="(?:meterSig|keyAccid)[^"]*">\s*<use[^>]*translate\((\d+)', opening
            )
            start = max(map(int, signs)) + 420 if signs else at[first] - 400
            at[self.score.bars[0].start] = min(at[first] - 250, start)
        for bar, line in zip(self.score.bars[1:], self.bar_lines):
            at.setdefault(bar.start, line + 300)
        at.pop(self.score.end, None)
        anchors = []
        for t, x in sorted(at.items()):
            if not anchors or x > anchors[-1][1] + 1:
                anchors.append((t, x))
        while anchors and anchors[-1][1] >= self.bar_lines[-1]:
            anchors.pop()
        return [*anchors, (self.score.end, self.bar_lines[-1])]

    def _x(self, t):
        for (a, x), (b, y) in zip(self.anchors, self.anchors[1:]):
            if a <= t <= b:
                return x + (y - x) * float((t - a) / (b - a))
        return self.anchors[-1][1]

    def _geometry(self, width, height):
        def pixels(x):
            return round((x + self.dx) * SCALE, 2)

        starts = [self._x(self.score.bars[0].start) - STAFF_SPACE, *self.bar_lines]
        return {
            "w": width,
            "h": height,
            "anchors": [[as_number(t), pixels(x)] for t, x in self.anchors],
            "bars": [pixels(x) for x in starts],
            "clefU": [[as_number(t), c] for t, c in self.engraver.upper_clefs],
            "clefL": [[as_number(t), c] for t, c in self.engraver.lower_clefs],
        }

    # --- additions ---

    def _figure(self, f):
        centre, glyphs = self._x(f.t), ""
        for row, sign in enumerate(f.signs):
            y = self.figure_y + row * FIGURE_LEADING
            accidental, _ = split_sign(sign)
            digits = sign[len(accidental) :]
            x = centre - (DIGIT_WIDTH if digits else SIGN_WIDTH) / 2
            if accidental:
                shift = SIGN_WIDTH + 12 if digits else 0
                glyphs += _glyph(FIGURE_GLYPHS[accidental], x - shift, y)
            for i, digit in enumerate(digits):
                glyphs += _glyph(FIGURE_GLYPHS[digit], x + i * DIGIT_WIDTH, y)
        name = escape(" ".join(f.signs))
        return f'<g class="fig" id="f-{note_id("", f.t)[1:]}" data-fig="{name}">{glyphs}</g>'

    # --- chord symbols and numerals ---

    def _rows(self, widths):
        """Rows for texts that would run into each other on one line, and how many are needed."""
        ends, rows = [], []
        for h, width in zip(self.harmonies, widths):
            x = self._x(h.t) - 60
            row = next((i for i, end in enumerate(ends) if end + 90 <= x), len(ends))
            if row == MAX_HARMONY_ROWS:
                row = min(range(row), key=ends.__getitem__)
            if row == len(ends):
                ends.append(0)
            ends[row] = x + width
            rows.append((x, row))
        return rows, len(ends)

    def _chord_row(self, y):
        texts = [chord_text(h.symbol) for h in self.harmonies]
        places, count = self._rows([len(t) * FONT_SIZE * 0.58 for t in texts])
        out = "".join(
            f'<text class="chord" x="{x:.0f}" y="{y - row * HARMONY_LEADING}">{escape(text)}</text>'
            for text, (x, row) in zip(texts, places)
        )
        return f'<g id="chords" font-size="{FONT_SIZE}">{out}</g>', count

    def _numeral_row(self, y):
        texts, widths, key = [], [], None
        for h in self.harmonies:
            prefix = ""
            if (h.key, h.mode) != key:
                key = (h.key, h.mode)
                prefix = f"{key_text(h)}: "
            text, width = _numeral_svg(h.numeral)
            texts.append(f'<tspan class="key">{prefix}</tspan>{text}' if prefix else text)
            widths.append(width + len(prefix) * FONT_SIZE * 0.45)
        places, count = self._rows(widths)
        out = "".join(
            f'<text class="numeral" x="{x:.0f}" y="{y + row * HARMONY_LEADING}">{text}</text>'
            for text, (x, row) in zip(texts, places)
        )
        return f'<g id="numerals" font-size="{FONT_SIZE}">{out}</g>', count

    def _place_labels(self):
        self.labels, self.label_boxes = [], []
        self.placed = {True: [], False: []}  # by staff: is it the lower one?
        for e in self._label_order():
            voice, role = VOICE_NAMES[e.voice], CSS_ROLES[e.role]
            notes = e.found
            self._label(notes[0], f"{voice}: {lower_first(entry_label(e))}", role)
            for a, b in zip(notes, notes[1:]):
                if (id(a) in self.on_lower) != (id(b) in self.on_lower):
                    self._label(b, f"({voice.lower()}, continued)", role, small=True)
        usual = self.score.main[-1]
        for n, _, voice in self.bass:
            if voice != usual and id(n) not in self.engraver.entry_of:
                self._label(n, f"{VOICE_NAMES[voice].lower()} is lowest", "tag", small=True)
            usual = voice

    def _label_order(self):
        """Of two entries that begin close together, the lower voice gets the lower label."""
        order = list(self.entries)
        rank = self.score.main.index
        for i in range(len(order) - 1):
            a, b = order[i], order[i + 1]
            same_staff = (id(a.first) in self.on_lower) == (id(b.first) in self.on_lower)
            if same_staff and b.start - a.start <= 4 and rank(b.voice) > rank(a.voice):
                order[i], order[i + 1] = b, a
        return order

    def _label(self, note, text, css, small=False):
        """Put a name above a note, clear of other notes and names."""
        size = FONT_SIZE * (0.84 if small else 1)
        lower = id(note) in self.on_lower
        x = self.boxes[f"n-{note_id(note.voice, note.on)}"].x
        width = len(text) * size * 0.49
        near = [
            b.top - 0.45 * STAFF_SPACE
            for i, b in self.boxes.items()
            if self._is_lower(i) == lower and b.x < x + width + 60 and b.x + 230 > x - 40
        ]
        staff_top = self.lower_top if lower else self.upper_top
        y = min([staff_top - 0.75 * STAFF_SPACE, *near])
        placed = self.placed[lower]
        while any(
            px < x + width + 90 and x < px + pw + 90 and abs(py - y) < size * 1.02
            for px, py, pw in placed
        ):
            y -= 20
        placed.append((x, y, width))
        self.label_boxes.append((x, y, width))
        self.labels.append(
            f'<text class="lb {css}" x="{x}" y="{y:.0f}" font-size="{size:.0f}">'
            f"{escape(pretty(text))}</text>"
        )

    def _gutter(self, height):
        """Clef and key signature, which stay visible while the strip scrolls."""
        count = abs(self.score.fifths)
        sharps = self.score.fifths >= 0
        heights = SHARP_HEIGHTS if sharps else FLAT_HEIGHTS
        sign, step = (SHARP, 170) if sharps else (FLAT, 150)
        width = 880 + 170 * count
        parts = [f'<path d="M0 {y}H{width}" stroke-width="13"/>' for y in self.lines]
        for staff, top in (("u", self.upper_top), ("l", self.lower_top)):
            for clef, (glyph, line) in CLEF_GLYPHS.items():
                shapes = _glyph(glyph, 90, top + line * STAFF_SPACE)
                for i, y in enumerate(heights[clef][:count]):
                    shapes += _glyph(sign, 735 + i * step, top + y * STAFF_SPACE)
                parts.append(f'<g id="c-{staff}-{clef}">{shapes}</g>')
        return (
            f'<svg class="music" width="{width * SCALE:.1f}" height="{height}" '
            f'viewBox="0 {self.top} {width} {self.height}" aria-hidden="true">'
            f"{''.join(parts)}</svg>"
        )


def _glyph(code, x, y):
    return f'<use href="#g{code}" transform="translate({x:.0f} {y:.0f}) scale({GLYPH_SCALE})"/>'


def _numeral_svg(numeral):
    """A Roman numeral with its inversion figures stacked, and its width."""
    sign, name, mark, inversion, suspended, target = numeral_parts(numeral)
    base = sign.replace("#", "♯").replace("b", "♭") + name + mark
    small, digit = FONT_SIZE * 0.62, FONT_SIZE * 0.33
    out, width = base, len(base) * FONT_SIZE * 0.45
    if inversion:
        up = 110 if len(inversion) == 1 else 130
        out += f'<tspan font-size="{small:.0f}" dy="-{up}">{inversion[0]}</tspan>'
        back = up
        if len(inversion) == 2:
            out += (
                f'<tspan font-size="{small:.0f}" dx="-{digit:.0f}" dy="160">{inversion[1]}</tspan>'
            )
            back = up - 160
        rest = suspended + (f"/{target}" if target else "")
        out += f'<tspan dy="{back}">{rest}</tspan>' if rest else ""
        return out, width + digit + len(rest) * FONT_SIZE * 0.45
    rest = suspended + (f"/{target}" if target else "")
    return out + rest, width + len(rest) * FONT_SIZE * 0.45


def _compact(body):
    """Drop line breaks and empty groups."""
    body = re.sub(r"\n\s*", "", body)
    body = re.sub(r'<g id="[^"]*" class="[^"]*placeholder[^"]*">.*?</g>', "", body)
    return re.sub(r'<g [^>]*class="clef"[^>]*(?:/>|></g>)', "", body)
