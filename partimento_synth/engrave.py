"""Writes the reduction as MEI and lets verovio engrave it.

The upper staff has the entries that sound above the bass, the lower staff has the bass. Note ids in
the MEI are the ones that the page script uses.
"""

import re
from fractions import Fraction

import verovio

from .model import STEPS, as_number, note_id

# Note values in quarter notes: (length, MEI name, dots).
VALUES = [
    (Fraction(8), "breve", 0),
    (Fraction(6), "1", 1),
    (Fraction(4), "1", 0),
    (Fraction(3), "2", 1),
    (Fraction(2), "2", 0),
    (Fraction(3, 2), "4", 1),
    (Fraction(1), "4", 0),
    (Fraction(3, 4), "8", 1),
    (Fraction(1, 2), "8", 0),
    (Fraction(3, 8), "16", 1),
    (Fraction(1, 4), "16", 0),
    (Fraction(3, 16), "32", 1),
    (Fraction(1, 8), "32", 0),
    (Fraction(1, 16), "64", 0),
    (Fraction(1, 32), "128", 0),
]
LENGTHS = [length for length, _, _ in VALUES]
UNDOTTED = {length: name for length, name, dots in VALUES if not dots}
TRIPLET = Fraction(2, 3)
HALF = Fraction(1, 2)

# Name -> shape, line, staff position in the middle of the comfortable range.
CLEFS = {"G": ("G", 2, 34), "F": ("F", 4, 22), "C": ("C", 4, 26)}
CLEF_CHANGE = 7
ACCIDENTALS = {0: "n", 1: "s", 2: "x", -1: "f", -2: "ff"}
CSS_ROLES = {"dux": "dux", "comes": "comes", "entry": "other"}

VEROVIO_OPTIONS = {
    "breaks": "none",
    "adjustPageWidth": True,
    "adjustPageHeight": True,
    "font": "Leipzig",
    "header": "none",
    "footer": "none",
    "mnumInterval": 0,
    "pageWidth": 100000,
    "pageHeight": 60000,
    "spacingStaff": 20,
    "spacingLinear": 0.13,
    "spacingNonLinear": 0.72,
    "xmlIdSeed": 878,
    "pageMarginLeft": 20,
    "pageMarginRight": 20,
    "pageMarginTop": 50,
    "pageMarginBottom": 50,
}
MEI_HEAD = (
    '<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0"><meiHead><fileDesc>'
    "<titleStmt><title>partimento reduction</title></titleStmt><pubStmt/></fileDesc></meiHead>"
    "<music><body><mdiv><score>"
)
MEI_TAIL = "</score></mdiv></body></music></mei>"


def is_plain(x):
    """Can be written without triplets."""
    return x.denominator & (x.denominator - 1) == 0 and x.denominator <= 32


def choose_clefs(notes, options, start=None):
    """Clef changes [(time, clef)] that need few ledger lines and few changes.

    ``notes`` is a list of (time, staff position, whether the clef may change there).
    """
    if not notes:
        return [(Fraction(0), start or "G")]

    def cost(clef, position):
        ledger = max(0, abs(position - CLEFS[clef][2]) - 5)
        return ledger + (0.15 if clef == "C" else 0)

    _, position, _ = notes[0]
    paths = {c: (cost(c, position) + (0 if c == (start or c) else 0.5), [c]) for c in options}
    for _, position, may_change in notes[1:]:
        change = CLEF_CHANGE if may_change else 1e6
        following = {}
        for c in options:
            total, source = min((paths[p][0] + (0 if p == c else change), p) for p in options)
            following[c] = (total + cost(c, position), [*paths[source][1], c])
        paths = following
    best = min(paths.values(), key=lambda p: p[0])[1]
    changes = [(Fraction(0), best[0])]
    for (t, _, _), c in zip(notes, best):
        if c != changes[-1][1]:
            changes.append((t, c))
    return changes


class Engraver:
    """Builds the MEI and remembers which engraved note stands for which note of the score."""

    def __init__(self, score, bass, entries):
        self.score = score
        self.entry_of = {id(h): e for e in entries for h in e.found}
        self.lower = [(b.note, b.dur) for b in bass]
        in_bass = {id(n) for n, _ in self.lower}
        upper = {id(h): h for e in entries for h in e.found if id(h) not in in_bass}
        self.upper = sorted(
            ((n, n.dur) for n in upper.values()),
            key=lambda x: (x[0].on, score.main.index(x[0].voice)),
        )
        self.upper_clefs = self._upper_clefs()
        self.lower_clefs = self._lower_clefs()
        self.ties = {}  # bar index -> tie elements
        self.notes = {}  # element id -> Note
        self.pieces = {}  # element id -> (time, length) of this tied piece

    def _upper_clefs(self):
        positions, end = [], Fraction(-1)
        for n, length in self.upper:
            rested = n.on >= end + HALF
            new_bar = n.on >= end and self.score.bar_at(n.on).start == n.on
            positions.append((n.on, n.diatonic, rested or new_bar))
            end = max(end, n.on + length)
        start = "G" if not positions or positions[0][1] > 24 else "F"
        return choose_clefs(positions, "GF", start)

    def _lower_clefs(self):
        positions, voice, end = [], None, Fraction(-1)
        for n, length in self.lower:
            positions.append((n.on, n.diatonic, n.voice != voice or n.on > end))
            voice, end = n.voice, n.on + length
        return choose_clefs(positions, "FCG")

    # --- lengths ---

    def _tied_pieces(self, start, length):
        """Divide a note at bar lines and into values that can be written."""
        pieces, t, end = [], start, start + length
        while t < end:
            bar = self.score.bar_at(t)
            offset = t - bar.start
            rest = min(end, bar.end) - t
            value = _triplet_value(offset, rest)
            if not value:
                in_beat = offset % 1
                if not is_plain(rest):
                    rest = rest // 1 if in_beat == 0 and rest >= 1 else 1 - in_beat
                if offset % HALF and rest > 1 - in_beat:
                    rest = 1 - in_beat  # do not hide the beat inside a short syncopation
                value = next(x for x in LENGTHS if x <= rest)
            pieces.append((t, value))
            t += value
        return pieces

    def _rests(self, start, end):
        """Fill a gap with values that begin where their length suits the bar."""
        bar_start = self.score.bar_at(start).start
        rests, t = [], start
        while t < end:
            value = _triplet_value(t - bar_start, end - t)
            if not value:
                fitting = [x for x in UNDOTTED if t + x <= end]
                aligned = (x for x in fitting if (t - bar_start) % x == 0)
                value = next(aligned, fitting[0])
            rests.append((t, value))
            t += value
        return rests

    # --- staves ---

    def _note_elements(self, notes):
        """[(time, length, voice, attributes, content)] with accidentals and ties worked out."""
        pieces = [
            (t, length, n, i)
            for n, dur in notes
            for i, (t, length) in enumerate(self._tied_pieces(n.on, dur))
        ]
        pieces.sort(key=lambda p: (p[0], -p[2].midi))
        elements, last = [], {}
        bar, signs, signs_before = None, {}, {}
        for t, length, n, i in pieces:
            if self.score.bar_at(t) is not bar:
                following = self.score.bar_at(t)
                signs_before = signs if bar and bar.end == following.start else {}
                bar, signs = following, {}
            element_id = f"n-{note_id(n.voice, n.on)}" + (f"-t{i}" if i else "")
            place, key = (n.step, n.octave), self.score.key_alter(n.step)
            needed = signs.get(place, key) != n.alter
            reminder = not needed and place not in signs and signs_before.get(place, key) != n.alter
            tied_over = False
            if i:
                before_id, before_t = last[id(n)]
                before_bar = self.score.bar_at(before_t)
                tied_over = before_bar is not bar
                self.ties.setdefault(self.score.bars.index(before_bar), []).append(
                    f'<tie startid="#{before_id}" endid="#{element_id}"/>'
                )
            if tied_over:  # needs no sign, and does not count for later notes
                needed = reminder = False
            else:
                signs[place] = n.alter
            last[id(n)] = (element_id, t)
            self.notes[element_id] = n
            self.pieces[element_id] = (t, length)

            entry = self.entry_of.get(id(n))
            kind = f"ent {CSS_ROLES[entry.role]}" if entry else "plain"
            sign = ACCIDENTALS[n.alter]
            attributes = (
                f'xml:id="{element_id}" pname="{STEPS[n.step].lower()}" oct="{n.octave}"'
                + (f' accid="{sign}"' if needed else "")
                + f' type="{kind}"'
            )
            content = f'<accid accid="{sign}" func="caution" enclose="paren"/>' if reminder else ""
            elements.append((t, length, n.voice, attributes, content))
        return elements

    def _staff(self, number, notes, clefs):
        """The content of one staff, bar by bar."""
        elements = self._note_elements(notes)
        staves = []
        for bar in self.score.bars:
            inside = [e for e in elements if bar.start <= e[0] < bar.end]
            changes = [c for c in clefs if bar.start < c[0] < bar.end]
            layers = [
                f'<layer n="{i}">{_Layer(number, i, bar, changes).write(atoms)}</layer>'
                for i, atoms in enumerate(self._layers(inside, bar, changes), 1)
            ] or ['<layer n="1"><mRest/></layer>']
            if number == 2:
                layers.append(self._spacer(bar, max(2, len(layers) + 1)))
            staves.append(f'<staff n="{number}">{"".join(layers)}</staff>')
        return staves

    def _layers(self, elements, bar, changes):
        """One layer if the notes never overlap, otherwise one per voice; gaps become rests."""
        elements = sorted(elements, key=lambda e: e[0])
        if all(b[0] >= a[0] + a[1] for a, b in zip(elements, elements[1:])):
            layers = [elements] if elements else []
        else:
            voices = [v for v in self.score.main if any(e[2] == v for e in elements)]
            layers = [[e for e in elements if e[2] == v] for v in voices]
        covered = [(e[0], e[0] + e[1]) for e in elements]
        limits = {x for span in covered for x in span} | {c[0] for c in changes}
        limits = {x for x in limits if is_plain(x)}

        for i, layer in enumerate(layers):
            atoms, t = [], bar.start
            for e in [*layer, (bar.end, 0)]:
                if e[0] > t:
                    cuts = sorted({t, e[0]} | {x for x in limits if t < x < e[0]})
                    for a, b in zip(cuts, cuts[1:]):
                        busy = i or any(x < b and a < y for x, y in covered)
                        kind = "space" if busy else "rest"
                        atoms += [(u, length, kind, None) for u, length in self._rests(a, b)]
                if len(e) > 2:
                    atoms.append((e[0], e[1], "note", e))
                    t = e[0] + e[1]
            yield atoms

    @staticmethod
    def _spacer(bar, layer):
        """An invisible regular rhythm, so that figures between the bass notes find room."""
        unit = HALF if bar.beat == Fraction(3, 2) else max(HALF, bar.beat / 2)
        count = bar.length / unit
        if count.denominator != 1 or unit not in UNDOTTED:
            return ""
        spaces = f'<space dur="{UNDOTTED[unit]}"/>' * int(count)
        return f'<layer n="{layer}">{spaces}</layer>'

    def mei(self):
        score = self.score
        upper = self._staff(1, self.upper, self.upper_clefs)
        lower = self._staff(2, self.lower, self.lower_clefs)
        measures, before = [], None
        for i, bar in enumerate(score.bars):
            measures.append(self._changes(bar, before))
            end = ' right="end"' if i == len(score.bars) - 1 else ""
            ties = "".join(self.ties.get(i, []))
            measures.append(f'<measure n="{i + 1}"{end}>{upper[i]}{lower[i]}{ties}</measure>')
            before = bar
        first = score.bars[0]
        meter = (first.meter_count, first.meter_unit)
        symbol = {(2, 2): ' meter.sym="cut"', (4, 4): ' meter.sym="common"'}.get(meter, "")
        key = f"{abs(score.fifths)}{'s' if score.fifths > 0 else 'f'}" if score.fifths else "0"
        return (
            f'{MEI_HEAD}<scoreDef meter.count="{meter[0]}" meter.unit="{meter[1]}"{symbol} '
            f'keysig="{key}"><staffGrp symbol="brace" bar.thru="true">'
            f'<staffDef n="1" lines="5" {_clef(self.upper_clefs[0][1])}/>'
            f'<staffDef n="2" lines="5" {_clef(self.lower_clefs[0][1])}/>'
            f"</staffGrp></scoreDef><section>{''.join(measures)}</section>{MEI_TAIL}"
        )

    def _changes(self, bar, before):
        """Clef and metre changes at a bar line."""
        staves = "".join(
            f'<staffDef n="{n}" {_clef(clef)}/>'
            for n, clefs in ((1, self.upper_clefs), (2, self.lower_clefs))
            for t, clef in clefs[1:]
            if t == bar.start
        )
        meter = ""
        if before and (bar.meter_count, bar.meter_unit) != (before.meter_count, before.meter_unit):
            meter = f' meter.count="{bar.meter_count}" meter.unit="{bar.meter_unit}"'
        if not staves and not meter:
            return ""
        group = f"<staffGrp>{staves}</staffGrp>" if staves else ""
        return f"<scoreDef{meter}>{group}</scoreDef>"


def _clef(name):
    shape, line, _ = CLEFS[name]
    return f'clef.shape="{shape}" clef.line="{line}"'


def _triplet_value(offset, length):
    """Length of the next triplet value, or None where plain values will do."""
    if is_plain(offset) and (is_plain(length) or (offset % 1 == 0 and length >= 1)):
        return None
    within_beat = min(length, 1 - offset % 1)
    if is_plain(offset) and is_plain(within_beat):
        return None
    return next(x for x in LENGTHS if x * TRIPLET <= within_beat) * TRIPLET


class _Layer:
    """Writes the notes and rests of one layer with beams, tuplets and clef changes."""

    def __init__(self, staff, number, bar, clef_changes):
        self.staff = staff
        self.number = number
        self.bar = bar
        self.change_times = {t for t, _ in clef_changes}
        self.pending_clefs = list(clef_changes)
        if bar.beat == Fraction(3, 2):
            self.beam_span = bar.beat
        else:
            self.beam_span = bar.length if bar.length <= Fraction(3, 2) else Fraction(1)

    def write(self, atoms):
        out, plain, i = [], [], 0
        while i < len(atoms):
            offset, length = atoms[i][0] - self.bar.start, atoms[i][1]
            if is_plain(offset) and is_plain(length):
                plain.append(atoms[i])
                i += 1
                continue
            group, total = [], Fraction(0)
            while i < len(atoms):  # a tuplet ends as soon as the time is plain again
                group.append(atoms[i])
                total += atoms[i][1]
                i += 1
                if is_plain(offset + total) and is_plain(total):
                    break
            out.append(self._beamed(plain))
            plain = []
            out.append(
                f'<tuplet num="3" numbase="2">{self._beamed(group, Fraction(3, 2))}</tuplet>'
            )
        out.append(self._beamed(plain))
        return "".join(out)

    def _beamed(self, atoms, scale=1):
        """``scale`` turns sounding into written lengths inside a tuplet."""
        out, i = "", 0
        while i < len(atoms):
            span = self._span(atoms[i][0])
            j = i
            while (
                j < len(atoms)
                and atoms[j][2] == "note"
                and atoms[j][1] * scale < 1
                and self._span(atoms[j][0]) == span
                and not (j > i and atoms[j][0] in self.change_times)
            ):
                j += 1
            out += self._clefs_until(atoms[i][0])
            if j - i > 1:
                out += f"<beam>{''.join(self._element(a, scale) for a in atoms[i:j])}</beam>"
                i = j
            else:
                out += self._element(atoms[i], scale)
                i += 1
        return out

    def _span(self, t):
        return (t - self.bar.start) // self.beam_span

    def _clefs_until(self, t):
        out = ""
        while self.pending_clefs and self.pending_clefs[0][0] <= t:
            time, name = self.pending_clefs.pop(0)
            clef_id = f"clef-{self.staff}-{note_id('c', time)}"
            if self.number == 1:
                shape, line, _ = CLEFS[name]
                out += f'<clef xml:id="{clef_id}" shape="{shape}" line="{line}"/>'
            else:
                out += f'<clef sameas="#{clef_id}"/>'
        return out

    @staticmethod
    def _element(atom, scale):
        t, length, kind, note = atom
        written = next((v for v in VALUES if v[0] == length * scale), None)
        if not written:
            raise ValueError(f"cannot write a length of {length} quarters at {as_number(t)}")
        value = f' dur="{written[1]}"' + (f' dots="{written[2]}"' if written[2] else "")
        if kind != "note":
            return f"<{kind}{value}/>"
        return f"<note {note[3]}{value}>{note[4]}</note>"


def render(mei, **options):
    """MEI -> SVG on a single strip."""
    toolkit = verovio.toolkit()
    toolkit.setOptions({**VEROVIO_OPTIONS, **options})
    if not toolkit.loadData(mei):
        raise RuntimeError("verovio could not read the generated notation")
    svg = toolkit.renderToSVG(1)
    if toolkit.getPageCount() != 1:
        raise RuntimeError("the score did not fit on one strip")
    return svg


def glyph_paths(codes):
    """Outlines of single music symbols, by SMuFL code."""
    symbols = "".join(
        '<dir staff="1" place="above" tstamp="1">'
        f'<symbol glyph.num="U+{c}" glyph.auth="smufl"/></dir>'
        for c in codes
    )
    svg = render(
        f'{MEI_HEAD}<scoreDef meter.count="4" meter.unit="4"><staffGrp>'
        f'<staffDef n="1" lines="5" {_clef("G")}/></staffGrp></scoreDef><section><measure n="1">'
        '<staff n="1"><layer n="1"><note pname="c" oct="4" dur="1"/></layer></staff>'
        f"{symbols}</measure></section>{MEI_TAIL}",
        svgTextAsPaths=True,
    )
    found = {c: re.search(rf'<path id="{c}-[^"]*"[^>]*? d="([^"]*)"', svg) for c in codes}
    return {c: m[1] for c, m in found.items() if m}
