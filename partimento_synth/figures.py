"""The partimento bass and its figures."""

from fractions import Fraction

from .model import BassNote, Figure

HALF = Fraction(1, 2)
CONSONANT = ({3, 5}, {3, 6})
# Which intervals (within an octave) a figure stands for.
IMPLIED = {
    "": "358",
    "3": "358",
    "5": "358",
    "53": "358",
    "8": "358",
    "85": "358",
    "6": "368",
    "63": "368",
    "86": "368",
    "65": "3568",
    "43": "3468",
    "643": "3468",
    "42": "246",
    "2": "246",
    "642": "246",
    "4": "458",
    "54": "458",
    "64": "468",
    "7": "357",
    "73": "357",
    "74": "457",
    "75": "357",
    "753": "357",
    "9": "359",
    "97": "3579",
    "96": "369",
    "973": "3579",
}
# Dissonant chords that need no preparation, and those that do.
FREE_DISSONANCES = ({3, 5, 7}, {3, 7}, {3, 5, 6}, {3, 4, 6}, {2, 4, 6}, {4, 6})
PREPARED_DISSONANCES = ({2, 4}, {4, 5}, {4}, {5, 7}, {7}, {2, 6}, {2})


def split_sign(sign):
    """``"#6"`` -> ``("#", 6)``; a sign without a number alters the third."""
    accidental = sign[0] if sign[0] in "#xnbd" else ""
    return accidental, int(sign[len(accidental) :] or 3)


def numbers(signs):
    return [split_sign(s)[1] for s in signs]


def implied(signs):
    """All intervals that a player adds when reading these figures."""
    wanted = numbers(signs)
    key = "".join(map(str, wanted))
    intervals = {int(c) for c in IMPLIED[key]} if key in IMPLIED else {*wanted, 8}
    return intervals | {2} if 9 in intervals else intervals


def interval(note, bass):
    """1 for the unison, otherwise 2 to 8 (compound intervals are reduced)."""
    steps = note.diatonic - bass.diatonic
    return 1 if steps == 0 else (steps - 1) % 7 + 2


def accidental(score, note):
    """The sign that a figure needs against the key signature."""
    if note.alter == score.key_alter(note.step):
        return ""
    return {1: "#", 2: "x", 0: "n", -1: "b", -2: "d"}[note.alter]


def bass_line(score):
    """The lowest active voice, and the places where another voice dips below it.

    A voice stays active through a rest shorter than two beats.
    """
    upwards = score.main[::-1]
    active = {}
    for v in upwards:
        spans = []
        for n in score.voices[v]:
            if spans and n.on - spans[-1][1] < 2 * score.beat_at(n.on):
                spans[-1][1] = n.end
            else:
                spans.append([n.on, n.end])
        active[v] = spans

    cuts = {x for spans in active.values() for span in spans for x in span}
    cuts = sorted(cuts | {Fraction(0), score.end})
    leads = []  # [start, end, voice]
    for a, b in zip(cuts, cuts[1:]):
        lowest = next((v for v in upwards if any(x <= a < y for x, y in active[v])), None)
        if lowest and (not leads or leads[-1][2] != lowest):
            leads.append([a, b, lowest])
        elif leads and leads[-1][2] == lowest:
            leads[-1][1] = b

    bass = [
        BassNote(n, min(n.dur, b - n.on), v)
        for a, b, v in leads
        for n in score.voices[v]
        if a <= n.on < b
    ]
    crossings = []
    for n, _, v in bass:
        for other in score.main:
            x = score.sounding(other, n.on) if other != v else None
            if x and x.midi < n.midi:
                crossings.append((n, x))
    return bass, crossings


def figure_bass(score, bass, density="half"):
    """Figures for a bass line. ``density`` is the finest grid on which they may change."""
    return _Figurer(score, density).run(bass)


class _Figurer:
    def __init__(self, score, density):
        self.score = score
        self.density = density
        self.neighbours = {}  # id(note) -> notes that join it directly before and after
        for line in score.voices.values():
            for i, n in enumerate(line):
                before = line[i - 1] if i and line[i - 1].end == n.on else None
                after = line[i + 1] if i + 1 < len(line) and line[i + 1].on == n.end else None
                self.neighbours[id(n)] = (before, after)

    def run(self, bass):
        figures = []
        for b in bass:
            grid = self._grid(b.note.on)
            times = self._times(b, grid)
            if self._is_passing_bass(b, times, grid):
                continue
            last = None
            for t in times:
                figure = self._figure(b, t, grid, last)
                if figure:
                    figures.append(figure)
                    last = figure
        figures.sort(key=lambda f: f.t)
        for f, following in zip(figures, [*figures[1:], None]):
            f.dur = min(f.end, following.t if following else self.score.end) - f.t
        return figures

    # --- where figures may stand ---

    def _grid(self, t):
        bar = self.score.bar_at(t)
        if self.density == "bar":
            return bar.length
        if self.density == "beat":
            return bar.beat
        return HALF if bar.beat == Fraction(3, 2) else max(HALF, bar.beat / 2)

    def _times(self, b, grid):
        start = self.score.bar_at(b.note.on).start
        t = start + -(-(b.note.on - start) // grid) * grid
        times = []
        while t < b.note.on + b.dur:
            times.append(t)
            t += grid
        if b.note.on not in times and b.dur >= grid:
            times.insert(0, b.note.on)
        return times

    def _is_passing_bass(self, b, times, grid):
        """A short bass note between the beats, reached and left by step, gets no figure."""
        before, after = self.neighbours[id(b.note)]
        return (
            times == [b.note.on]
            and b.dur < grid < 1
            and not self.score.on_beat(b.note.on)
            and before
            and after
            and abs(before.diatonic - b.note.diatonic) == 1
            and abs(after.diatonic - b.note.diatonic) == 1
        )

    # --- one figure ---

    def _figure(self, b, t, grid, last):
        """The figure at time t, or None if nothing sounds above or nothing new needs saying."""
        bass = b.note
        above = [
            (v, n)
            for v in self.score.voices
            if v != b.voice
            for n in [self.score.sounding(v, t)]
            if n and (n.midi > bass.midi or n.diatonic > bass.diatonic)
        ]
        if not above:
            return None
        above = self._without_passing_notes(above, bass, t, grid)
        chord = _by_interval(above, bass)
        core = set(chord) - {1, 8}
        signs = {k: accidental(self.score, n) for k, (_, n) in chord.items()}

        ninth = self._is_ninth(chord, bass, t)
        wanted = _choose(core, signs)
        if ninth:
            wanted = [9 if x == 2 else x for x in wanted]
            wanted = sorted((x for x in wanted if x not in (3, 5) or signs.get(x)), reverse=True)
        if last and last.ninth and core <= {3, 5} and t > bass.on and (8 in chord or 1 in chord):
            wanted = [8, *wanted]  # 9 8
        written = [_write(x, signs.get(2 if x == 9 else x, "")) for x in wanted]
        if last:
            written = _only_what_is_new(written, wanted, core, signs, last.signs)
            if written is None:
                return None
        return Figure(
            t=t,
            signs=written,
            bass=bass,
            end=bass.on + b.dur,
            realization=_realization(written, chord, above),
            ninth=ninth,
            doubt=self._doubt(core, chord, bass, t),
        )

    def _without_passing_notes(self, above, bass, t, grid):
        """Leave out short stepwise notes, if a consonant chord remains."""
        if any(set(_by_interval(above, bass)) - {1, 8} <= c for c in CONSONANT):
            return above
        kept = []
        for v, n in above:
            before, after = self.neighbours[id(n)]
            short = n.dur < grid or (n.dur == grid and not self.score.on_beat(t))
            stepwise = (
                after
                and abs(after.diatonic - n.diatonic) == 1
                and (not before or abs(before.diatonic - n.diatonic) <= 1)
            )
            if not (short and stepwise and n.on == t):
                kept.append((v, n))
        core = set(_by_interval(kept, bass)) - {1, 8}
        consonant = core and core != {5} and any(core <= c for c in CONSONANT)
        return kept if consonant else above

    def _is_held(self, note, t):
        """Tied over or repeated from the note before."""
        before = self.neighbours[id(note)][0]
        return note.on < t or bool(before and before.midi == note.midi)

    def _is_ninth(self, chord, bass, t):
        """A held second that falls to the octave over a new bass note is a ninth."""
        if 2 not in chord or bass.on != t:
            return False
        note = chord[2][1]
        after = self.neighbours[id(note)][1]
        return bool(
            self._is_held(note, t)
            and after
            and after.diatonic == note.diatonic - 1
            and note.diatonic - bass.diatonic >= 8
        )

    def _doubt(self, core, chord, bass, t):
        """Consonances and prepared dissonances are safe; anything else is worth a look."""
        if any(core <= c for c in CONSONANT):
            return ""
        if len(core) >= 4:
            return "four different intervals at once"
        if core in FREE_DISSONANCES:
            return ""
        if core not in PREPARED_DISSONANCES:
            return "unusual combination"
        dissonant = [chord[k][1] for k in core & {2, 4, 7}]
        if bass.on < t or any(self._is_held(n, t) for n in dissonant):
            return ""
        return "dissonance without preparation"


def _by_interval(above, bass):
    """The highest note for each interval above the bass."""
    chord = {}
    for v, n in sorted(above, key=lambda x: -x[1].midi):
        chord.setdefault(interval(n, bass), (v, n))
    return chord


def _choose(core, signs):
    """The numbers to write for a chord, from top to bottom, in the usual short forms."""

    def altered(*intervals):
        return [x for x in intervals if signs.get(x)]

    if core <= {3, 5}:
        return altered(5, 3)
    if core <= {3, 6}:
        return [6, *altered(3)]
    if 7 in core and core <= {3, 5, 7}:
        return [7, *altered(5, 3)]
    if core in ({3, 5, 6}, {5, 6}):
        return [6, 5, *altered(3)]
    if core in ({3, 4, 6}, {3, 4}):
        return [*altered(6), 4, 3]
    if core in ({2, 4, 6}, {2, 4}):
        return [*altered(6), 4, 2]
    return sorted(core, reverse=True)[:4]


def _write(number, sign):
    return sign if number == 3 and sign else f"{sign}{number}"


def _only_what_is_new(written, wanted, core, signs, last):
    """The figure after ``last`` on the same bass note; None if it would repeat what is known."""
    before = numbers(last)
    if not wanted and 4 in before and 2 not in before and 3 in core:
        return ["3"]  # 4 3 and 5/4 3
    if written == last:
        return None
    if not written:  # back to the plain triad
        if core <= implied(last) and before[0] not in (4, 7, 9, 2):
            return None
        if {3, 5} <= core:
            return ["5", "3"]
        return ["3"] if 3 in core else ["5"] if 5 in core else None
    if core <= implied(last) and not any(signs.get(x) for x in core) and {*wanted} <= implied(last):
        return None
    return written


def _realization(written, chord, above):
    """The notes behind a figure: what it asks for, without doublings that the ear does not need."""
    wanted, meant = numbers(written), implied(written)
    notes = {
        8 if k == 1 else k: x
        for k, x in chord.items()
        if k in meant or (k == 1 and 8 in meant) or (k == 2 and 9 in wanted)
    }
    needed = {k for k in notes if k != 8 or 8 in wanted}
    top = max((n for _, n in above), key=lambda n: n.midi)
    if len(needed) >= 2 or 8 in wanted:
        notes = {k: x for k, x in notes.items() if k in needed or x[1] is top}
    return list(notes.values())
