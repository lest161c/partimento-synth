"""Chords, local keys, chord symbols and Roman numerals.

Two passes of the same method (a Viterbi search): the first finds the chain of chords that explains
the notes best with few changes, the second the chain of keys that explains the chords best. Since
pitches keep their spelling, G# is never taken for Ab.
"""

import re
from dataclasses import dataclass
from fractions import Fraction

from .model import SEMITONES, Harmony, nearest_alter, pitch_class

HALF = Fraction(1, 2)


@dataclass(frozen=True)
class Quality:
    symbol: str  # as in a lead sheet, after the root
    tones: tuple  # (staff steps, semitones) above the root
    cost: float  # rarer chords need better evidence
    minor: bool = False  # lower-case numeral
    mark: str = ""  # sign after the numeral

    @property
    def seventh(self):
        return any(step == 6 for step, _ in self.tones)

    @property
    def suspended(self):
        return self.tones[1][0] == 3


QUALITIES = {
    "major": Quality("", ((0, 0), (2, 4), (4, 7)), 0),
    "minor": Quality("m", ((0, 0), (2, 3), (4, 7)), 0, minor=True),
    "diminished": Quality("dim", ((0, 0), (2, 3), (4, 6)), 0.15, minor=True, mark="°"),
    "augmented": Quality("aug", ((0, 0), (2, 4), (4, 8)), 0.5, mark="+"),
    "dominant": Quality("7", ((0, 0), (2, 4), (4, 7), (6, 10)), 0.1),
    "major7": Quality("maj7", ((0, 0), (2, 4), (4, 7), (6, 11)), 0.35),
    "minor7": Quality("m7", ((0, 0), (2, 3), (4, 7), (6, 10)), 0.25, minor=True),
    "half-diminished": Quality(
        "m7b5", ((0, 0), (2, 3), (4, 6), (6, 10)), 0.25, minor=True, mark="ø"
    ),
    "diminished7": Quality("dim7", ((0, 0), (2, 3), (4, 6), (6, 9)), 0.2, minor=True, mark="°"),
    "sus4": Quality("sus4", ((0, 0), (3, 5), (4, 7)), 0.45),
    "7sus4": Quality("7sus4", ((0, 0), (3, 5), (4, 7), (6, 10)), 0.5),
}

# How notes count as evidence for a chord.
FOREIGN = 0.8  # a note outside the chord counts against it
LATE = 0.75  # a note that begins inside the time slice
PASSING = 0.4  # a short note, reached and left by step
BASS = 1.1
MISSING = {0: 0.45, 2: 0.4, 3: 0.4, 4: 0.05, 6: 0.4}  # by staff steps above the root
# What a change of chord costs.
CHANGE_ON_BAR, CHANGE_ON_BEAT, CHANGE_OFF_BEAT = 0.35, 0.7, 1.5
SAME_ROOT = 0.5  # share of that cost if only the quality changes

MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE = (0, 2, 3, 5, 7, 8, 10)
NUMERALS = ("I", "II", "III", "IV", "V", "VI", "VII")
INVERSIONS = {False: {0: "", 2: "6", 4: "64"}, True: {0: "7", 2: "65", 4: "43", 6: "42"}}
NUMERAL = re.compile(r"([#b]*)(N|[IViv]+)([°ø+]?)(\d*)(sus4)?(?:/([IViv]+))?")
KEY_CHANGE = 1.35
KEY_DISTANCE = 0.3  # for each step along the circle of fifths
FARTHEST_KEY = 5
# How chords speak for a key.
FIT = {
    "foreign": -0.9,  # for each note outside the key
    "tonic": 0.55,
    "V": 0.3,
    "V7": 0.7,
    "minor v": -0.35,
    "vii": 0.45,
    "applied": -0.6,  # a secondary dominant before another dominant seventh
    "other seventh": -0.5,  # a dominant seventh chord on another degree
    "subtonic": -0.15,  # in minor: III and VII, which the relative major explains better
}


def find_harmonies(score, bass):
    """The chords of the piece in order, each with its key, chord symbol and Roman numeral."""
    slices = _slices(score, bass)
    chords = _best_chords(score, slices)
    harmonies = _join(score, slices, chords)
    _assign_keys(score, harmonies)
    for h, following in zip(harmonies, [*harmonies[1:], None]):
        h.symbol = chord_symbol(h)
        h.numeral = roman_numeral(h, following)
    return harmonies


# --- chords -----------------------------------------------------------------------------------


@dataclass
class _Slice:
    t: Fraction
    end: Fraction
    weights: dict  # (step, alter) -> evidence
    bass: object  # Note or None
    change_cost: float


def _slices(score, bass):
    """Half beats with the weight of every pitch class in them."""
    passing = set()
    for line in score.voices.values():
        for before, n, after in zip([None, *line], line, [*line[1:], None]):
            joined = before and after and before.end == n.on and n.end == after.on
            if joined and abs(before.diatonic - n.diatonic) == 1 == abs(
                after.diatonic - n.diatonic
            ):
                passing.add(id(n))
    lines = [(line, [0]) for line in score.voices.values()]
    under, slices = [0], []
    for bar in score.bars:
        size = HALF if bar.beat == Fraction(3, 2) else max(HALF, bar.beat / 2)
        t = bar.start
        while t < bar.end:
            end = min(t + size, bar.end)
            lowest = _under(bass, under, t)
            weights, sounding = {}, 0
            for line, position in lines:
                heard = False
                for n in _sounding(line, position, t, end):
                    weight = float((min(n.end, end) - max(n.on, t)) / size)
                    if n.on > t:
                        weight *= LATE
                    if id(n) in passing and n.dur <= size and (n.on > t or not score.on_beat(t)):
                        weight *= PASSING
                    if n is lowest:
                        weight *= BASS
                    name = (n.step, n.alter)
                    weights[name] = weights.get(name, 0) + weight
                    heard = True
                sounding += heard
            if sounding < 2 <= len(lines):
                weights = {}  # a single line has no harmony of its own
            cost = CHANGE_OFF_BEAT
            if t == bar.start:
                cost = CHANGE_ON_BAR
            elif score.on_beat(t):
                cost = CHANGE_ON_BEAT
            slices.append(_Slice(t, end, weights, lowest, cost))
            t = end
    return slices


def _sounding(line, position, start, end):
    """Notes that sound between start and end; ``position`` remembers how far the line was read."""
    while position[0] < len(line) and line[position[0]].end <= start:
        position[0] += 1
    i = position[0]
    while i < len(line) and line[i].on < end:
        yield line[i]
        i += 1


def _under(bass, position, t):
    while position[0] < len(bass) and bass[position[0]].note.on + bass[position[0]].dur <= t:
        position[0] += 1
    if position[0] < len(bass) and bass[position[0]].note.on <= t:
        return bass[position[0]].note
    return None


def tones_of(root, quality):
    """The spelled pitch classes of a chord, by staff steps above the root."""
    step, alter = root
    sound = SEMITONES[step] + alter
    return {
        up: ((step + up) % 7, nearest_alter(sound + semitones, (step + up) % 7))
        for up, semitones in QUALITIES[quality].tones
    }


def _best_chords(score, slices):
    """One (root, quality) or None for each slice."""
    names = {name for s in slices for name in s.weights}
    chords = []
    for root in sorted(names):
        for quality in QUALITIES:
            tones = tones_of(root, quality)
            if sum(tone in names for tone in tones.values()) >= len(tones) - 1:
                chords.append((root, quality, tones))
    if not chords:
        return [None] * len(slices)

    totals = [0.0] * len(chords)
    sources = []
    for s in slices:
        best = max(range(len(chords)), key=totals.__getitem__)
        best_of_root = {}
        for i, (root, _, _) in enumerate(chords):
            if root not in best_of_root or totals[i] > totals[best_of_root[root]]:
                best_of_root[root] = i
        following, source = [], []
        loudness = sum(s.weights.values())
        for i, (root, quality, tones) in enumerate(chords):
            options = [
                (totals[i], i),
                (totals[best] - s.change_cost, best),
                (totals[best_of_root[root]] - s.change_cost * SAME_ROOT, best_of_root[root]),
            ]
            total, origin = max(options, key=lambda x: x[0])
            if loudness:
                inside = sum(s.weights.get(tone, 0) for tone in tones.values())
                missing = sum(MISSING[up] for up, tone in tones.items() if tone not in s.weights)
                total += inside - FOREIGN * (loudness - inside) - missing - QUALITIES[quality].cost
            following.append(total)
            source.append(origin)
        totals = following
        sources.append(source)

    i = max(range(len(chords)), key=totals.__getitem__)
    path = []
    for source in reversed(sources):
        path.append(i)
        i = source[i]
    return [chords[i][:2] for i in reversed(path)]


def _join(score, slices, chords):
    """Equal neighbours become one harmony; a new chord tone in the bass begins a new one."""
    harmonies = []
    for s, chord in zip(slices, chords):
        if chord is None or not s.weights:
            continue
        root, quality = chord
        last = harmonies[-1] if harmonies and harmonies[-1].end == s.t else None
        same = last and (last.root, last.quality) == chord
        if same and s.bass and last.bass and s.bass.pitch_class != last.bass.pitch_class:
            is_tone = (s.bass.step, s.bass.alter) in tones_of(root, quality).values()
            struck = s.bass.on == s.t and s.bass.dur >= s.end - s.t
            same = not (is_tone and struck)
        if same:
            last.end = s.end
        else:
            harmonies.append(Harmony(s.t, s.end, root, quality, s.bass))
    return _without_flicker(score, harmonies)


def _name(note):
    return note.name if note else None


def _without_flicker(score, harmonies):
    """Within a bar, a seventh chord is not left for its own triad: V V7 V becomes V V7."""
    kept = []
    for h in harmonies:
        last = kept[-1] if kept else None
        if (
            last
            and last.end == h.t
            and last.root == h.root
            and _name(last.bass) == _name(h.bass)
            and score.bar_at(last.t) is score.bar_at(h.t)
            and {x[0] for x in QUALITIES[h.quality].tones}
            <= {x[0] for x in QUALITIES[last.quality].tones}
        ):
            last.end = h.end
        else:
            kept.append(h)
    return kept


# --- keys -------------------------------------------------------------------------------------


def _fifths(step, alter):
    """Place on the line of fifths: F is -1, C 0, G 1."""
    return (0, 2, 4, -1, 1, 3, 5)[step] + 7 * alter


def scale_of(tonic, mode):
    """The seven spelled degrees of a key; natural minor."""
    sound = SEMITONES[tonic[0]] + tonic[1]
    steps = MAJOR_SCALE if mode == "major" else MINOR_SCALE
    return [
        ((tonic[0] + i) % 7, nearest_alter(sound + s, (tonic[0] + i) % 7))
        for i, s in enumerate(steps)
    ]


class _Key:
    def __init__(self, tonic, mode):
        self.tonic, self.mode = tonic, mode
        self.place = _fifths(*tonic) - (3 if mode == "minor" else 0)
        self.scale = scale_of(tonic, mode)
        self.tones = set(self.scale)
        if mode == "minor":  # the raised sixth and seventh degrees
            self.tones |= {(step, alter + 1) for step, alter in self.scale[5:]}

    def fit(self, h, following=None):
        """How well a chord suits the key; dominant and tonic chords speak most clearly."""
        tones = tones_of(h.root, h.quality).values()
        foreign = sum(tone not in self.tones for tone in tones)
        degree = (h.root[0] - self.tonic[0]) % 7
        if foreign and following and self._is_applied(h, following):
            return FIT["applied"]
        score = FIT["foreign"] * foreign
        if h.root == self.tonic and not foreign:
            if h.quality == self.mode:
                score += FIT["tonic"]
        elif degree == 4 and h.root == self.scale[4]:
            by_quality = {"dominant": "V7", "major": "V", "7sus4": "V", "minor": "minor v"}
            if h.quality in by_quality:
                score += FIT[by_quality[h.quality]]
        elif degree == 6 and h.quality in ("diminished", "diminished7", "half-diminished"):
            score += 0 if foreign else FIT["vii"]
        elif h.quality == "dominant":
            score += FIT["other seventh"]
        if self.mode == "minor" and self.scale[6] in tones and degree in (2, 6):
            score += FIT["subtonic"]
        return score

    def _is_applied(self, h, following):
        """Does a dominant lead to another seventh chord of this key, as in V65/V V7?

        A plain triad as goal is left to the ordinary rules: it may well be a new tonic.
        """
        goal = goal_of_dominant(h)
        return following.quality == "dominant" and goal == following.root and goal in self.scale[1:]


def goal_of_dominant(h):
    """The root to which a chord with dominant function leads, or None."""
    if h.quality in ("major", "dominant"):
        steps, semitones = 3, 5
    elif h.quality in ("diminished", "diminished7", "half-diminished"):
        steps, semitones = 1, 1
    else:
        return None
    step = (h.root[0] + steps) % 7
    return step, nearest_alter(SEMITONES[h.root[0]] + h.root[1] + semitones, step)


def _assign_keys(score, harmonies):
    home = _Key(score.tonic, score.mode)
    keys = [home]
    for step in range(7):
        for alter in (-2, -1, 0, 1, 2):
            for mode in ("major", "minor"):
                key = _Key((step, alter), mode)
                near = abs(key.place - home.place) <= FARTHEST_KEY
                if near and (key.tonic, mode) != (home.tonic, home.mode):
                    keys.append(key)

    def distance(a, b):
        return KEY_CHANGE + KEY_DISTANCE * abs(a.place - b.place)

    costs = [[0 if a is b else distance(a, b) for a in keys] for b in keys]
    totals = [0 if k is home else -distance(k, home) for k in keys]
    sources = []
    for h, next_chord in zip(harmonies, [*harmonies[1:], None]):
        weight = min(2.0, max(0.5, float((h.end - h.t) / score.beat_at(h.t))))
        following, source = [], []
        for b, key in enumerate(keys):
            origin = max(range(len(keys)), key=lambda a: totals[a] - costs[b][a])  # noqa: B023
            following.append(totals[origin] - costs[b][origin] + key.fit(h, next_chord) * weight)
            source.append(origin)
        totals = following
        sources.append(source)
    closes_at_home = bool(harmonies) and harmonies[-1].root == home.tonic
    for i in range(1, len(keys)):  # the piece ends in its key
        totals[i] -= float("inf") if closes_at_home else costs[0][i]
    i = max(range(len(keys)), key=totals.__getitem__)
    for h, source in zip(reversed(harmonies), reversed(sources)):
        h.key, h.mode = keys[i].tonic, keys[i].mode
        i = source[i]


# --- names ------------------------------------------------------------------------------------


def chord_symbol(h):
    """``G/E``, ``F#m7b5``, ``G7sus4``."""
    symbol = pitch_class(*h.root) + QUALITIES[h.quality].symbol
    if h.bass and (h.bass.step, h.bass.alter) != h.root:
        symbol += f"/{h.bass.pitch_class}"
    return symbol


def roman_numeral(h, following=None):
    """``I64``, ``V65/V``, ``viio7``: degree, quality and inversion in the local key."""
    quality = QUALITIES[h.quality]
    inversion = ""
    if h.bass:
        above = (h.bass.step - h.root[0]) % 7
        inversion = INVERSIONS[quality.seventh].get(above, "7" if quality.seventh else "")
    elif quality.seventh:
        inversion = "7"
    suspended = "sus4" if quality.suspended else ""

    target = _applied_to(h)
    if (
        h.root == h.key
        and h.quality == "major"
        and not (following and target is not None and following.root[0] == (h.root[0] + 3) % 7)
    ):
        target = None  # a major tonic in minor (Picardy third)
    if target is not None:
        dominant = "V" if h.quality in ("major", "dominant") else f"vii{quality.mark}"
        return f"{dominant}{inversion}/{_degree_numeral(h, target)}"
    degree = (h.root[0] - h.key[0]) % 7
    scale = scale_of(h.key, h.mode)
    raised = h.root[1] - scale[degree][1]
    if degree == 1 and raised == -1 and h.quality == "major":
        return f"N{inversion}"
    if h.mode == "minor" and degree == 6 and raised == 1:
        raised = 0  # the leading note needs no sign
    prefix = "#" * raised if raised > 0 else "b" * -raised
    numeral = NUMERALS[degree].lower() if quality.minor else NUMERALS[degree]
    return f"{prefix}{numeral}{quality.mark}{inversion}{suspended}"


def numeral_parts(numeral):
    """Split ``"bVI6/V"`` into (sign, numeral, quality mark, inversion, suspension, target)."""
    return NUMERAL.fullmatch(numeral).groups("")


def _applied_to(h):
    """The degree that a chord foreign to the key leads to, if it is a secondary dominant."""
    goal = goal_of_dominant(h)
    if goal is None:
        return None
    scale = scale_of(h.key, h.mode)
    if goal == h.key or goal not in scale:
        return None
    degree = scale.index(goal)
    third, fifth = scale[(degree + 2) % 7], scale[(degree + 4) % 7]
    if _size(goal, fifth) != 7 or third is None:
        return None  # nothing can be tonicized on a diminished triad
    tones = set(tones_of(h.root, h.quality).values())
    foreign = tones - set(scale)
    if h.mode == "minor":
        foreign -= {(scale[6][0], scale[6][1] + 1)}
        if not foreign and h.quality in ("dominant",):
            return degree
    return degree if foreign else None


def _size(low, high):
    return (SEMITONES[high[0]] + high[1] - SEMITONES[low[0]] - low[1]) % 12


def _degree_numeral(h, degree):
    scale = scale_of(h.key, h.mode)
    minor = _size(scale[degree], scale[(degree + 2) % 7]) == 3
    return NUMERALS[degree].lower() if minor else NUMERALS[degree]
