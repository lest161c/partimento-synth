"""The data that travels through the program.

All times are exact ``Fraction`` values, counted in quarter notes from the start of the piece.
Pitches keep their spelling: ``step`` is 0-6 for C-B, ``alter`` counts sharps (negative: flats).
"""

from bisect import bisect_right
from dataclasses import dataclass, field
from fractions import Fraction
from typing import NamedTuple

STEPS = "CDEFGAB"
SEMITONES = (0, 2, 4, 5, 7, 9, 11)

# Voice letters from top to bottom, by number of voices.
VOICE_IDS = {1: "S", 2: "SB", 3: "SAB", 4: "SATB", 5: "SATUB", 6: "SMATUB"}
# Chord notes beyond one line per voice are kept in these extra voices.
EXTRA_VOICES = "XYZ"
VOICE_NAMES = {
    "S": "Soprano",
    "M": "Mezzo",
    "A": "Alto",
    "T": "Tenor",
    "U": "Tenor 2",
    "B": "Bass",
    "X": "Added notes",
    "Y": "Added notes 2",
    "Z": "Added notes 3",
}


def pitch_class(step, alter):
    """Name without octave, such as ``F#`` or ``Bb``."""
    return STEPS[step % 7] + ("#" * alter if alter > 0 else "b" * -alter)


def as_number(t):
    """The one number format shared by the JSON data, the element ids and the page script."""
    r = round(float(t), 5)
    return int(r) if r == int(r) else r


def note_id(voice, onset):
    return f"{voice}-{as_number(onset)}".replace(".", "_")


def nearest_alter(semitone, step):
    """The accidental that makes ``step`` sound like ``semitone`` (octaves ignored)."""
    return (semitone - SEMITONES[step] + 6) % 12 - 6


@dataclass(eq=False)
class Note:
    on: Fraction
    dur: Fraction
    step: int
    alter: int
    octave: int
    voice: str = ""
    layout: tuple = ()  # part, staff, printed voice, stem: hints for voice separation
    fermata: bool = False

    @property
    def end(self):
        return self.on + self.dur

    @property
    def midi(self):
        return 12 * (self.octave + 1) + SEMITONES[self.step] + self.alter

    @property
    def diatonic(self):
        """Staff position: 0 is C0, 7 is C1, whatever the accidental."""
        return self.step + 7 * self.octave

    @property
    def pitch_class(self):
        return pitch_class(self.step, self.alter)

    @property
    def name(self):
        return f"{self.pitch_class}{self.octave}"


@dataclass
class Bar:
    start: Fraction
    length: Fraction
    number: int
    meter_count: int
    meter_unit: int

    @property
    def end(self):
        return self.start + self.length

    @property
    def beat(self):
        """Length of the counted beat; three units long in compound metres such as 6/8."""
        unit = Fraction(4, self.meter_unit)
        compound = self.meter_count % 3 == 0 and self.meter_count > 3 and self.meter_unit >= 8
        return unit * 3 if compound else unit

    @property
    def beats(self):
        return max(1, int(-(-self.length // self.beat)))


@dataclass
class Score:
    voices: dict[str, list[Note]]  # from top to bottom, extra voices last
    bars: list[Bar]
    fifths: int
    tonic: tuple[int, int] = (0, 0)  # step, alter
    mode: str = "major"
    tempo: float | None = None
    meta: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    _onsets: dict = field(default_factory=dict, init=False, repr=False)  # for sounding()

    @property
    def end(self):
        return self.bars[-1].end

    @property
    def main(self):
        """The real voices, without the extra chord notes."""
        return [v for v in self.voices if v not in EXTRA_VOICES]

    def all_notes(self):
        return (n for line in self.voices.values() for n in line)

    def bar_at(self, t):
        lo, hi = 0, len(self.bars) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.bars[mid].start <= t:
                lo = mid
            else:
                hi = mid - 1
        return self.bars[lo]

    def beat_at(self, t):
        return self.bar_at(t).beat

    def on_beat(self, t):
        bar = self.bar_at(t)
        return (t - bar.start) % bar.beat == 0

    def place(self, t):
        """Position as ``bar.beat``."""
        bar = self.bar_at(t)
        return f"{bar.number}.{int((t - bar.start) // bar.beat) + 1}"

    def key_alter(self, step):
        """The accidental that the key signature gives to a step."""
        sharps = [3, 0, 4, 1, 5, 2, 6]
        if self.fifths >= 0:
            return int(step in sharps[: self.fifths])
        return -int(step in sharps[::-1][: -self.fifths])

    def key_name(self, tonic=None, mode=None):
        return f"{pitch_class(*(tonic or self.tonic))} {mode or self.mode}"

    def sounding(self, voice, t):
        """The note that a voice holds or strikes at time t, or None."""
        if voice not in self._onsets:
            self._onsets[voice] = [n.on for n in self.voices[voice]]
        i = bisect_right(self._onsets[voice], t) - 1
        if i < 0 or self.voices[voice][i].end <= t:
            return None
        return self.voices[voice][i]


class BassNote(NamedTuple):
    """A note of the partimento; ``dur`` is cut where another voice takes over the bass."""

    note: Note
    dur: Fraction
    voice: str


@dataclass(eq=False)
class Figure:
    t: Fraction
    signs: list[str]  # from top to bottom, such as ["#6", "5"]; empty means a plain triad
    bass: Note
    end: Fraction
    realization: list[tuple[str, Note]]  # the notes of the score that the figures stand for
    ninth: bool = False
    doubt: str = ""  # why a reader should check this figure
    dur: Fraction = Fraction(0)


@dataclass(eq=False)
class Harmony:
    """A chord with its place in the local key."""

    t: Fraction
    end: Fraction
    root: tuple[int, int]  # step, alter
    quality: str  # a key of harmony.QUALITIES
    bass: Note | None
    key: tuple[int, int] = (0, 0)
    mode: str = "major"
    symbol: str = ""
    numeral: str = ""

    @property
    def root_name(self):
        return pitch_class(*self.root)


@dataclass
class Subject:
    voice: str
    notes: list[Note]
    entry_order: list[str]  # voices by first note
    answer_at: Fraction
    ended_by: str  # how its length was decided

    @property
    def start(self):
        return self.notes[0].on

    @property
    def length(self):
        """From the first to the last onset."""
        return self.notes[-1].on - self.start

    @property
    def pattern(self):
        return pattern_of(self.notes)


def pattern_of(notes):
    """Notes as (offset, steps above the first note)."""
    first = notes[0]
    return [(n.on - first.on, n.diatonic - first.diatonic) for n in notes]


@dataclass(eq=False)
class Entry:
    """A statement of the subject, or a phrase of a chorale melody."""

    voice: str
    t: Fraction  # where the pattern begins, even if its first note is missing
    hits: list[Note | None]  # one per note of the subject
    score: float = 1.0
    level: int = 0  # staff position on which the statement begins
    ratio: Fraction = Fraction(1)
    inverted: bool = False
    exact: int = 0  # notes that are exactly in place
    partial: bool = False
    # filled in by subject.describe()
    end: Fraction = Fraction(0)
    transform: str = "original"
    role: str = "entry"  # dux, comes or entry
    key: tuple[int, int] | None = None
    mode: str | None = None
    label: str = ""
    note: str = ""

    @property
    def found(self):
        return [h for h in self.hits if h]

    @property
    def first(self):
        return self.found[0]

    @property
    def start(self):
        return self.first.on

    @property
    def onsets(self):
        return sorted({h.on for h in self.found})

    @property
    def size(self):
        return len(self.hits)

    @property
    def code(self):
        """How an edits file names this entry."""
        return f"{self.voice}{as_number(self.start)}"


@dataclass(eq=False)
class Event:
    t: Fraction
    end: Fraction
    kind: str
    title: str
    text: str
    priority: int = 5


@dataclass(eq=False)
class Section:
    start: Fraction
    end: Fraction
    name: str
    kind: str
    entries: list[Entry] = field(default_factory=list)
    summary: str = ""
