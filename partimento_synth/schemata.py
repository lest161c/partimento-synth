"""Recognises the stock patterns of partimento practice.

The rules follow the bass motions (moti del basso) and the Rule of the Octave of the Neapolitan
school (Sanguinetti, The Art of Partimento, 2012) and the two-voice schemata of Gjerdingen (Music
in the Galant Style, 2007). All patterns are described by scale steps, so they are found in every
key.

A pattern is looked for in "stages": moments at equal distances, such as a beat or a bar.
"""

from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction

from .cadences import notes_above
from .figures import interval
from .harmony import QUALITIES, goal_of_dominant, scale_of, tones_of
from .model import EXTRA_VOICES, Event, Note
from .wording import duration, note_names, voice_name

DOMINANT_QUALITIES = ("major", "dominant", "diminished", "diminished7", "half-diminished")


@dataclass(frozen=True)
class Motion:
    """A bass that repeats a pattern of steps, each stage with its own chord."""

    name: str
    text: str
    steps: tuple  # staff steps from stage to stage, repeated; up is positive
    stages: int  # how many are needed at least
    roots: tuple | None = None  # the same for the chord roots; None: the bass notes are the roots
    chords: tuple | None = None  # intervals above the bass, repeated
    slowest_arpeggio: int = 0  # stages must be longer than this many beats


# In order of preference: a longer or more specific pattern comes before a general one.
MOTIONS = (
    Motion(
        "Romanesca",
        "The bass falls a fourth and rises a step, with a plain triad on every note",
        (-3, 1),
        4,
    ),
    Motion(
        "Stepwise Romanesca",
        "The bass falls by step, with root position and first inversion in turn",
        (-1,),
        4,
        roots=(-3, 1),
    ),
    Motion(
        "Monte principale",
        "The bass rises a fourth and falls a third, with a plain triad on every note",
        (3, -2),
        5,
    ),
    Motion("Rising fifths", "The bass rises a fifth and falls a fourth in turn", (4, -3), 5),
    Motion("Falling thirds", "The bass falls by thirds", (-2,), 4, slowest_arpeggio=1),
    Motion(
        "Parallel sixths",
        "The bass moves by step and every note has a sixth chord",
        (-1,),
        4,
        roots=(-1,),
        chords=((3, 6),),
    ),
    Motion(
        "Parallel sixths",
        "The bass moves by step and every note has a sixth chord",
        (1,),
        4,
        roots=(1,),
        chords=((3, 6),),
    ),
)

# Two-voice schemata: degrees of melody and bass at each stage, as (degree, alteration).
GALANT = {
    "Prinner": (((6, 0), (5, 0), (4, 0), (3, 0)), ((4, 0), (3, 0), (2, 0), (1, 0))),
    "Do-Re-Mi": (((1, 0), (2, 0), (3, 0)), ((1, 0), (7, 0), (1, 0))),
    "Meyer": (((1, 0), (7, 0), (4, 0), (3, 0)), ((1, 0), (2, 0), (7, 0), (1, 0))),
    "Sol-Fa-Mi": (((5, 0), (4, 0), (4, 0), (3, 0)), ((1, 0), (2, 0), (7, 0), (1, 0))),
}

# The Rule of the Octave: intervals above each degree, rising and falling.
RULE_OF_THE_OCTAVE = {
    1: {1: [{3, 5}], 2: [{3, 4, 6}, {3, 6}], 3: [{3, 6}], 4: [{3, 5, 6}, {3, 5}], 5: [{3, 5}],
        6: [{3, 6}], 7: [{3, 5, 6}, {3, 6}]},
    -1: {1: [{3, 5}], 7: [{3, 6}], 6: [{3, 4, 6}, {3, 6}], 5: [{3, 5}], 4: [{2, 4, 6}, {3, 6}],
         3: [{3, 6}], 2: [{3, 4, 6}, {3, 6}]},
}  # fmt: skip
RULE_STAGES = 5


@dataclass
class _Stage:
    t: Fraction
    bass: Note
    struck: bool  # does the bass begin here?
    root: tuple | None
    chord: frozenset  # intervals above the bass, without unison and octave
    harmony: object


@dataclass
class _Found:
    t: Fraction
    end: Fraction
    title: str
    text: str
    kind: str  # patterns of one kind do not overlap
    size: int
    priority: int = 7


def find_schemata(score, bass, harmonies):
    """The patterns as events, without overlaps between patterns of the same kind."""
    search = _Search(score, bass, harmonies)
    found = [
        *search.motions(),
        *search.circles_of_fifths(),
        *search.suspended_motions(),
        *search.fonte_and_monte(),
        *search.rule_of_the_octave(),
        *search.laments(),
        *search.galant(),
        *search.quiescenza(),
        *search.phrygian_cadences(),
    ]
    kept = []
    for f in sorted(found, key=lambda f: (-f.size, f.t)):
        if not any(k.kind == f.kind and k.t < f.end and f.t < k.end for k in kept):
            kept.append(f)
    return [
        Event(f.t, f.end, "schema", f.title, f.text, f.priority)
        for f in sorted(kept, key=lambda f: f.t)
    ]


class _Search:
    def __init__(self, score, bass, harmonies):
        self.score = score
        self.bass = bass
        self.bass_onsets = [b.note.on for b in bass]
        self.harmonies = harmonies
        self.grids = self._grids()

    # --- stages ---

    def _grids(self):
        """[(distance, [stages])] for every distance and every beat it can start on."""
        beats = []
        for bar in self.score.bars:
            t = bar.start
            while t < bar.end:
                beats.append(t)
                t += bar.beat
        stage_at = {t: self._stage(t) for t in beats}
        lengths = {b.length for b in self.score.bars}
        usual = max(lengths, key=lambda x: sum(b.length == x for b in self.score.bars))
        beat = self.score.bars[-1].beat
        distances = sorted({beat, 2 * beat, usual / 2, usual, 2 * usual})
        grids = []
        for distance in distances:
            if distance < beat or distance % beat:
                continue
            used = set()
            for t in beats:
                if t in used:
                    continue
                line = []
                while t in stage_at:
                    used.add(t)
                    line.append(stage_at[t])
                    t += distance
                grids.append((distance, line))
        return grids

    def _harmony_at(self, t):
        lo, hi = 0, len(self.harmonies)
        while lo < hi:
            middle = (lo + hi) // 2
            if self.harmonies[middle].end <= t:
                lo = middle + 1
            else:
                hi = middle
        if lo < len(self.harmonies) and self.harmonies[lo].t <= t:
            return self.harmonies[lo]
        return None

    def _bass_at(self, t):
        i = bisect_right(self.bass_onsets, t) - 1
        if i < 0 or self.bass[i].note.on + self.bass[i].dur <= t:
            return None
        return self.bass[i].note

    def _stage(self, t):
        note, harmony = self._bass_at(t), self._harmony_at(t)
        if not note:
            return None
        above = notes_above(self.score, note, t)
        chord = frozenset({interval(n, note) for n in above} - {1, 8})
        root = harmony.root if harmony else None
        return _Stage(t, note, note.on == t, root, chord, harmony)

    def _runs(self, matches, needed):
        """All longest runs of stages in which ``matches(i, a, b)`` holds from each to the next.

        The pattern has to start at position 0, so i counts from the beginning of the run.
        """
        for distance, line in self.grids:
            start = 0
            while start < len(line) - 1:
                end = start
                while (
                    end + 1 < len(line)
                    and line[end]
                    and line[end + 1]
                    and matches(end - start, line[end], line[end + 1])
                ):
                    end += 1
                if end - start + 1 >= needed:
                    yield distance, line[start : end + 1]
                    start = end
                else:
                    start += 1

    def _event(self, distance, stages, title, text, kind="motion", priority=7):
        end = min(stages[-1].t + distance, self.score.end)
        return _Found(stages[0].t, end, title, text, kind, len(stages), priority)

    def _pace(self, distance, stages):
        """ "D3 A2 B2 F#2, a new stage every half note" """
        names = note_names(s.bass for s in stages[:8]) + (" ..." if len(stages) > 8 else "")
        return f"{names}, a new stage {self._every(stages[0].t, distance)}"

    def _every(self, t, distance):
        return "every " + duration(self.score, t, distance).removeprefix("one ")

    # --- bass motions ---

    def motions(self):
        for motion in MOTIONS:

            def matches(i, a, b, motion=motion):
                step = motion.steps[i % len(motion.steps)]
                if not (a.struck and b.struck and a.root and b.root):
                    return False
                if b.bass.diatonic - a.bass.diatonic not in _octaves(step):
                    return False
                if motion.chords:
                    wanted = motion.chords[i % len(motion.chords)]
                    return a.chord == b.chord == frozenset(wanted)
                if motion.roots is None:
                    return _is_plain_triad(a) and _is_plain_triad(b)
                root_step = motion.roots[i % len(motion.roots)]
                starts_on_root = i > 0 or a.root[0] == a.bass.step
                return starts_on_root and (b.root[0] - a.root[0] - root_step) % 7 == 0

            for distance, stages in self._runs(matches, motion.stages):
                if distance <= motion.slowest_arpeggio * self.score.beat_at(stages[0].t):
                    continue  # more likely one broken chord
                text = f"{motion.text}: {self._pace(distance, stages)}."
                yield self._event(distance, stages, motion.name, text)

    def circles_of_fifths(self):
        """The roots fall by fifths; the bass may have any of the chord tones."""

        def matches(_, a, b):
            return bool(a.root and b.root) and (b.root[0] - a.root[0]) % 7 == 3

        for distance, stages in self._runs(matches, 4):
            if len(stages) < 6 and not _repeats(stages):
                continue  # vi ii V I alone is a cadence, not a sequence
            roots = " ".join(s.harmony.root_name for s in stages[:8])
            plain = all(s.root[0] == s.bass.step for s in stages)
            text = (
                f"The roots fall by fifths: {roots}{' ...' if len(stages) > 8 else ''}, "
                f"one {self._every(stages[0].t, distance)}"
            )
            text += "." if plain else f". The bass has {note_names(s.bass for s in stages[:8])}."
            yield self._event(distance, stages, "Circle of fifths", text)

    def suspended_motions(self):
        """A stepwise bass on which each note has two figures: 7 6 falling, 5 6 rising."""
        forms = (
            (
                -1,
                7,
                "Falling 7-6 sequence",
                "The bass falls by step; every seventh falls to a sixth",
            ),
            (1, 5, "Rising 5-6 sequence", "The bass rises by step; every fifth moves to a sixth"),
        )
        for step, first, title, text in forms:

            def matches(_, a, b, step=step, first=first):
                return (
                    b.bass.diatonic - a.bass.diatonic == step
                    and a.struck
                    and b.struck
                    and self._has_two(a, first)
                    and self._has_two(b, first)
                )

            for distance, stages in self._runs(matches, 3):
                pace = self._pace(distance, stages)
                yield self._event(distance, stages, title, f"{text}: {pace}.")

    def _has_two(self, stage, first):
        """Does the interval ``first`` move to a sixth while this bass note lasts?"""
        note = stage.bass
        for v in self.score.voices:
            n = self.score.sounding(v, stage.t)
            if n and n is not note and n.midi > note.midi and interval(n, note) == first:
                following = self.score.sounding(v, n.end)
                if following and n.end < note.end and interval(following, note) == 6:
                    return True
        return False

    def rule_of_the_octave(self):
        for direction, rule in RULE_OF_THE_OCTAVE.items():

            def follows(stage, rule=rule):
                h = stage.harmony
                if not h or not stage.struck:
                    return False
                degree = degree_of(stage.bass, h.key, h.mode)
                return degree is not None and any(
                    stage.chord and stage.chord <= c for c in rule[degree]
                )

            def matches(_, a, b, direction=direction, follows=follows):
                same_key = a.harmony and b.harmony and _key(a) == _key(b)
                step = b.bass.diatonic - a.bass.diatonic
                return bool(same_key and step == direction and follows(a) and follows(b))

            for distance, stages in self._runs(matches, RULE_STAGES):
                way = "rises" if direction > 0 else "falls"
                key = self.score.key_name(*_key(stages[0]))
                text = (
                    f"The bass {way} by step through {key} with the usual chord on each degree: "
                    f"{self._pace(distance, stages)}."
                )
                yield self._event(distance, stages, "Rule of the Octave", text)

    def laments(self):
        """The bass falls from the tonic to the dominant in minor, by step or by semitone."""
        for distance, line in self.grids:
            for i, first in enumerate(line):
                if not first or not first.harmony or first.harmony.mode != "minor":
                    continue
                if (first.bass.step, first.bass.alter) != first.harmony.key or not first.struck:
                    continue
                for course, name in (
                    ((0, -2, -4, -5), "Lament bass"),
                    ((0, -1, -2, -3, -4, -5), "Chromatic lament bass"),
                ):
                    stages = line[i : i + len(course)]
                    if len(stages) < len(course) or not all(s and s.struck for s in stages):
                        continue
                    if [s.bass.midi - first.bass.midi for s in stages] != list(course):
                        continue
                    text = (
                        "The bass falls from the tonic to the dominant in minor: "
                        f"{self._pace(distance, stages)}."
                    )
                    yield self._event(distance, stages, name, text)

    # --- schemata of harmony ---

    def fonte_and_monte(self):
        """Dominant and goal, repeated a step lower (Fonte) or higher (Monte)."""
        steps = [
            (a, b)
            for a, b in zip(self.harmonies, self.harmonies[1:])
            if a.end == b.t and _resolves(a, b) and self.score.on_beat(b.t)
        ]
        for (a, b), (c, d) in zip(steps, steps[1:]):
            distance = c.t - a.t
            if d.t - b.t != distance or not b.t < c.t or b.end > c.t + distance:
                continue
            move = (d.root[0] - b.root[0]) % 7
            fonte = move == 6 and _is_minor(b) and not _is_minor(d)
            monte = move == 1
            if not (_has_bass_tone(a) and _has_bass_tone(c)):
                continue
            if not (fonte or monte) or distance < 2 * self.score.beat_at(a.t):
                continue
            title = "Fonte" if fonte else "Monte"
            way = "lower" if fonte else "higher"
            text = (
                f"{a.symbol} leads to {b.symbol}, then the same a step {way}: "
                f"{c.symbol} to {d.symbol}."
            )
            end = min(a.t + 2 * distance, self.score.end)
            yield _Found(a.t, end, title, text, "harmony", 4)

    # --- schemata of melody and bass ---

    def galant(self):
        """The melody is the highest voice; every stage begins a consonant or dominant chord."""
        for name, (melody, bass) in GALANT.items():
            for distance, line in self.grids:
                if distance < 2 * self.score.bars[-1].beat:
                    continue
                for i in range(len(line) - len(bass) + 1):
                    stages = line[i : i + len(bass)]
                    if not all(s and s.struck and s.harmony for s in stages):
                        continue
                    key = _key(stages[0])
                    if _key(stages[-1]) != key:
                        continue
                    tops = [self._top(s) for s in stages]
                    if not all(tops) or len({n.voice for n in tops}) > 1:
                        continue
                    if all(
                        degree_of(s.bass, *key) == b[0] and degree_of(n, *key) == m[0]
                        for s, n, m, b in zip(stages, tops, melody, bass)
                    ):
                        text = (
                            f"The {voice_name(tops[0].voice)} has {note_names(tops)} "
                            f"({'-'.join(str(d) for d, _ in melody)}) over "
                            f"{note_names(s.bass for s in stages)} "
                            f"({'-'.join(str(d) for d, _ in bass)})."
                        )
                        yield self._event(distance, stages, name, text, "melody")

    def _top(self, stage):
        """The highest note, if it is struck at this stage."""
        above = notes_above(self.score, stage.bass, stage.t)
        top = max(above, key=lambda n: n.midi, default=None)
        return top if top and top.on == stage.t and top.voice not in EXTRA_VOICES else None

    def quiescenza(self):
        """Over a held or repeated tonic: lowered seventh, sixth, leading note."""
        i = 0
        while i < len(self.bass):
            tonic, length, _ = self.bass[i]
            end = tonic.on + length
            i += 1
            while i < len(self.bass) and self.bass[i].note.midi == tonic.midi:
                end = self.bass[i].note.on + self.bass[i].dur
                i += 1
            if end - tonic.on < 2 * self.score.bar_at(tonic.on).length:
                continue
            guides = []  # the notes on these three degrees, without repetitions
            for n in sorted(self.score.all_notes(), key=lambda n: n.on):
                degree = (n.midi - tonic.midi) % 12
                if not tonic.on <= n.on < end or degree not in (9, 10, 11):
                    continue
                if not guides or (guides[-1].midi - tonic.midi) % 12 != degree:
                    guides.append(n)
            for a, b, c in zip(guides, guides[1:], guides[2:]):
                degrees = [(n.midi - tonic.midi) % 12 for n in (a, b, c)]
                if degrees == [10, 9, 11] and c.on - a.on >= self.score.bar_at(a.on).length:
                    text = (
                        f"Over the repeated {tonic.name} come {note_names((a, b, c))}: "
                        "lowered seventh, sixth and leading note."
                    )
                    yield _Found(a.on, end, "Quiescenza", text, "pedal", 4)
                    break

    def phrygian_cadences(self):
        """In minor the bass falls a semitone to the dominant, from a sixth chord."""
        for a, b in zip(self.bass, self.bass[1:]):
            low, goal = a.note, b.note
            h = self._harmony_at(goal.on)
            beat = self.score.beat_at(goal.on)
            if not h or h.mode != "minor" or a.voice != b.voice or low.end != goal.on:
                continue
            if low.midi - goal.midi != 1 or degree_of(goal, h.key, h.mode) != 5:
                continue
            rests = b.dur >= 2 * beat or self._phrase_ends(goal)
            if h.quality != "major" or h.root != (goal.step, goal.alter) or not rests:
                continue
            sixth = next(
                (n for n in notes_above(self.score, low, low.end - Fraction(1, 8))
                 if interval(n, low) == 6 and (n.midi - low.midi) % 12 in (9, 10)),
                None,
            )  # fmt: skip
            if sixth and self.score.on_beat(goal.on):
                key = self.score.key_name(h.key, h.mode)
                text = (
                    f"The bass falls a semitone from {low.name} to {goal.name}, the dominant, "
                    f"while the {voice_name(sixth.voice)} rises from {sixth.name}."
                )
                title = f"Phrygian half cadence in {key}"
                yield _Found(low.on, goal.on + b.dur, title, text, "cadence", 2, 8)

    def _phrase_ends(self, bass):
        notes = (self.score.sounding(v, bass.on) for v in self.score.main)
        return any(n and n.fermata for n in notes)


# --- small helpers ----------------------------------------------------------------------------


def degree_of(note, tonic, mode):
    """1 to 7, or None if the note is foreign to the key. Minor allows both sixths and sevenths."""
    degree = (note.step - tonic[0]) % 7
    plain = scale_of(tonic, mode)[degree][1]
    allowed = {plain, plain + 1} if mode == "minor" and degree >= 5 else {plain}
    return degree + 1 if note.alter in allowed else None


def _octaves(step):
    """The same motion in the other direction, such as a rising fifth for a falling fourth."""
    return {step} if abs(step) == 1 else {step, step - 7 if step > 0 else step + 7}


def _is_plain_triad(stage):
    return stage.root[0] == stage.bass.step and 6 not in stage.chord


def _repeats(stages):
    """Does the bass move in a two-stage pattern, as sequences do?"""
    steps = [(b.bass.diatonic - a.bass.diatonic) % 7 for a, b in zip(stages, stages[1:])]
    return all(a == b for a, b in zip(steps, steps[2:]))


def _key(stage):
    return stage.harmony.key, stage.harmony.mode


def _has_bass_tone(h):
    return h.bass and (h.bass.step, h.bass.alter) in tones_of(h.root, h.quality).values()


def _is_minor(h):
    return QUALITIES[h.quality].minor


def _resolves(a, b):
    """A dominant or leading-note chord goes to its goal."""
    return b.quality in ("major", "minor", "dominant") and goal_of_dominant(a) == b.root
