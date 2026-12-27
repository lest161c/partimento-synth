"""Voice separation for keyboard scores, after the contig method of Chew and Wu (2004).

Where all voices sound at once, pitch order names them. From there each voice is followed outwards,
in both directions, along the nearest notes. The printed voice and staff serve only as hints.
"""

from fractions import Fraction
from itertools import combinations

# Costs of giving a note to a voice.
NEW_VOICE = 12
OTHER_LAYOUT = 3
CROSSING = 8
MAX_VOICES = 6
# A voice counts as real when it sounds during at least this share of the piece.
MIN_SHARE = Fraction(4, 100)


def separate(notes, voice_count=None):
    """Divide notes into voices, from top to bottom."""
    notes.sort(key=lambda n: (n.on, n.midi))
    chords = _chords(notes)
    count = voice_count or _count_voices(chords)
    return _Separation(notes, chords, count).run()


def _chords(notes):
    """The sounding notes, from high to low, between every two changes: [(start, end, notes)]."""
    cuts = sorted({n.on for n in notes} | {n.end for n in notes})
    chords, active, i = [], [], 0
    for a, b in zip(cuts, cuts[1:]):
        active = [n for n in active if n.end > a]
        while i < len(notes) and notes[i].on <= a:
            active.append(notes[i])
            i += 1
        chords.append((a, b, sorted(active, key=lambda n: -n.midi)))
    return chords


def _count_voices(chords):
    total = sum(b - a for a, b, _ in chords)
    count = 1
    for k in range(1, MAX_VOICES + 1):
        if sum(b - a for a, b, notes in chords if len(notes) >= k) >= total * MIN_SHARE:
            count = k
    return count


class _Separation:
    def __init__(self, notes, chords, count):
        self.notes = notes
        self.chords = [c[2] for c in chords]
        self.count = count
        self.voice = {}  # id(note) -> voice index, 0 = top

    def run(self):
        anchors = self._name_full_chords()
        self._spread(anchors)
        voices = [[] for _ in range(self.count)]
        for n in self.notes:
            if id(n) not in self.voice:  # too many notes at once: take the usual range
                self.voice[id(n)] = min(range(self.count), key=lambda k: abs(k * 6 - (78 - n.midi)))
            voices[self.voice[id(n)]].append(n)
        return [v for v in voices if v]

    def _split(self, chord):
        """The unnamed notes of a chord, and the named ones by voice."""
        free = [n for n in chord if id(n) not in self.voice]
        return free, {self.voice[id(n)]: n for n in chord if id(n) in self.voice}

    def _name_full_chords(self):
        full = [j for j, c in enumerate(self.chords) if len(c) == self.count]
        if not full:
            full = [max(range(len(self.chords)), key=lambda j: len(self.chords[j]))]
        for j in full:
            if not self._split(self.chords[j])[1]:
                for k, n in enumerate(self.chords[j]):
                    self.voice[id(n)] = min(k, self.count - 1)
        for j in full:  # chords that share held notes with one already named
            free, named = self._split(self.chords[j])
            for n, k in zip(free, [k for k in range(self.count) if k not in named]):
                self.voice[id(n)] = k
        return full

    def _spread(self, anchors):
        """Work from every full chord towards the middle of the gap to the next one."""
        end = len(self.chords)
        limits = [-1, *anchors, end]
        for a, b in zip(limits, limits[1:]):
            if b - a <= 1:
                continue
            middle = -1 if a < 0 else end - 1 if b == end else (a + b) // 2
            if a >= 0:
                last = {}
                for j in range(a, -1, -1):
                    for k, n in self._split(self.chords[j])[1].items():
                        last.setdefault(k, n)
                    if len(last) == self.count:
                        break
                for j in range(a + 1, middle + 1):
                    self._assign(j, last, forward=True)
            if b < end:
                last = self._split(self.chords[b])[1]
                for j in range(b - 1, middle, -1):
                    self._assign(j, last, forward=False)

    def _assign(self, j, last, forward):
        """Give the unnamed notes of chord j to the free voices at the lowest cost."""
        free, named = self._split(self.chords[j])
        slots = [k for k in range(self.count) if k not in named]
        if free and slots:
            free = free[: len(slots)]
            choice = min(
                combinations(slots, len(free)),
                key=lambda c: sum(
                    self._cost(n, k, last.get(k), named, forward) for n, k in zip(free, c)
                ),
            )
            for n, k in zip(free, choice):
                self.voice[id(n)] = k
        last.update(self._split(self.chords[j])[1])

    @staticmethod
    def _cost(note, k, neighbour, named, forward):
        if neighbour is None:
            cost = NEW_VOICE
        else:
            gap = note.on - neighbour.end if forward else neighbour.on - note.end
            cost = abs(note.midi - neighbour.midi) + min(4, float(max(0, gap))) * 0.8
            if note.layout[:3] != neighbour.layout[:3]:
                cost += OTHER_LAYOUT
        for other, n in named.items():
            if (other < k) != (n.midi > note.midi) and n.midi != note.midi:
                cost += CROSSING
        return cost
