"""Finds the subject of a fugue and its statements.

A statement may be transposed, answered tonally, halved, doubled, inverted or varied. The search
compares staff steps, so major and minor forms count as the same.
"""

from bisect import bisect_left
from fractions import Fraction

from .model import SEMITONES, Entry, Subject, nearest_alter, pattern_of

RATIOS = (Fraction(1), Fraction(1, 2), Fraction(2))
MISPLACED = 0.6  # the right note, but not on time
LATE_START = 0.9  # a shortened first note
LEVEL_CHANGE = 0.35  # cost of moving by a step, as tonal answers do
IMITATION = 0.86  # how closely another voice must follow to confirm the length of the subject
MIN_SUBJECT = 4


def find_matches(score, voice, pattern, ratio=RATIOS[0], inverted=False, floor=0.5):
    """All places where a voice follows the pattern with at least ``floor`` of its notes."""
    line = score.voices[voice]
    pattern = [(offset * ratio, -step if inverted else step) for offset, step in pattern]
    search = _Search(line, pattern, floor)
    best = {}
    for a in line:
        for j in (0, 1):  # the first note may be missing or shortened
            t = a.on - pattern[j][0]
            if t < -pattern[1][0] or t + pattern[-1][0] > score.end:
                continue
            m = search.at(t, a.diatonic - pattern[j][1])
            if m and (t not in best or best[t].score < m.score):
                m.voice, m.ratio, m.inverted = voice, ratio, inverted
                best[t] = m
    return list(best.values())


class _Search:
    """Follows a pattern through one voice, on three neighbouring levels at once.

    Tonal answers move some notes by a step. The best path through the levels -1, 0 and +1 is found
    by dynamic programming.
    """

    def __init__(self, line, pattern, floor):
        self.line = line
        self.onsets = [n.on for n in line]
        self.by_onset = {n.on: n for n in line}
        self.pattern = pattern
        self.floor = floor

    def at(self, t, level):
        size = len(self.pattern)
        paths = {shift: (0.0, ()) for shift in (-1, 0, 1)}  # shift -> score, ((shift, note), ...)
        for i, (_, step) in enumerate(self.pattern):
            following = {}
            for shift in paths:
                gain, hit = self._hit(i, t, level + shift + step)
                source = max(
                    paths,
                    key=lambda p: (
                        paths[p][0] - (0 if p == shift else LEVEL_CHANGE),
                        p == shift,
                    ),
                )
                total = paths[source][0] - (0 if source == shift else LEVEL_CHANGE)
                following[shift] = (total + gain, (*paths[source][1], (shift, hit)))
            paths = following
            if max(p[0] for p in paths.values()) + size - 1 - i < self.floor * size:
                return None  # can no longer reach the threshold
        shift = max(paths, key=lambda p: (paths[p][0], p == 0))
        score = paths[shift][0] / size
        hits = [h for _, h in paths[shift][1]]
        if score < self.floor or not (hits[0] or (hits[1] and score >= 0.8)):
            return None
        shifts = [p for p, h in paths[shift][1] if h]
        usual = max(sorted(set(shifts)), key=lambda p: (shifts.count(p), p == 0))
        exact = sum(1 for h, (offset, _) in zip(hits, self.pattern) if h and h.on == t + offset)
        return Entry("", t, hits, score=score, level=level + usual, exact=exact)

    def _hit(self, i, start, wanted):
        """Score and note for note i of the pattern, if the voice plays it about there."""
        pattern, line = self.pattern, self.line
        t = start + pattern[i][0]
        note = self.by_onset.get(t)
        if note and note.diatonic == wanted:
            return 1.0, note
        if i + 1 < len(pattern):
            until = start + pattern[i + 1][0]
        else:
            until = t + pattern[i][0] - pattern[i - 1][0]
        j = bisect_left(self.onsets, t)
        while j < len(line) and line[j].on < until:
            if line[j].diatonic == wanted:
                return MISPLACED, line[j]
            j += 1
        if i == 0:
            second = start + pattern[1][0]
            j = bisect_left(self.onsets, second) - 1
            if j >= 0 and line[j].diatonic == wanted and line[j].end == second:
                return LATE_START, line[j]
        return 0, None


# --- the subject ------------------------------------------------------------------------------


def find_subject(score, length=None):
    """The opening of the first voice, cut to what the other voices repeat; None if not a fugue."""
    order = sorted(score.main, key=lambda v: score.voices[v][0].on)
    if len(order) < 2:
        return None
    line = score.voices[order[0]]
    answer_at = score.voices[order[1]][0].on
    if length:
        size, how = min(length, len(line)), "set by hand"
    else:
        size, how = _subject_size(score, line, order, answer_at)
        if not size:
            return None
    return Subject(order[0], line[:size], order, answer_at, how)


def _subject_size(score, line, order, answer_at):
    size, how = sum(n.on <= answer_at for n in line), "the answer enters"
    if answer_at <= line[0].on or size < MIN_SUBJECT:
        size, how = min(len(line), max(size, 8)), "the first voice is hardly ever alone"

    # A link that leads from the subject to the answer is not repeated by the other voices.
    repeated = [_repeated_size(score, v, line[:size]) for v in order[1:]]
    repeated = [r for r in repeated if r >= max(MIN_SUBJECT, 0.6 * size)]
    if not repeated:
        if answer_at - line[0].on < score.beat_at(answer_at):
            return 0, ""  # all begin together and nobody imitates
        how += " (no other voice repeats it exactly)"
    elif min(repeated) < size:
        size, how = min(repeated), "the other voices repeat it up to here"

    # It ends on a beat, if there is one just before.
    while (
        size > MIN_SUBJECT
        and not score.on_beat(line[size - 1].on)
        and any(score.on_beat(n.on) for n in line[max(MIN_SUBJECT, size - 3) : size - 1])
    ):
        size -= 1
    return size, how


def _repeated_size(score, voice, notes):
    """How much of the notes a voice repeats at its first entry."""
    line = score.voices[voice]
    for size in range(min(len(notes), len(line)), MIN_SUBJECT - 1, -1):
        for m in find_matches(score, voice, pattern_of(notes[:size]), floor=IMITATION):
            if m.t == line[0].on and m.hits[-1]:
                return size
    return 0


# --- its statements ---------------------------------------------------------------------------


def find_entries(score, subject):
    """All statements in order, and a list of similar places that were not counted."""
    size = len(subject.notes)
    candidates = []
    for voice in score.main:
        for ratio in RATIOS:
            for inverted in (False, True):
                if inverted and size < 6:
                    continue
                plain = ratio == 1 and not inverted
                candidates += find_matches(
                    score, voice, subject.pattern, ratio, inverted, 0.62 if plain else 0.85
                )
    candidates.sort(key=lambda e: (-_rank(e), e.t))

    used, accepted, rejected = set(), [], []
    for e in candidates:
        ids = {id(h) for h in e.found}
        if ids & used or any(_same_place(a, e, subject.length) for a in accepted):
            continue
        if e.score < _threshold(score, e):
            head = next((i for i, h in enumerate(e.hits) if not h), size)
            plain = e.ratio == 1 and not e.inverted
            if not (size >= 8 and plain and head >= max(6, 0.6 * size)):
                rejected.append(e)
                continue
            e.partial = True
        used |= ids
        accepted.append(e)

    near = []
    for e in rejected:
        overlaps = any(
            a.voice == e.voice and abs(a.t - e.t) < subject.length / 2 for a in accepted + near
        )
        if not overlaps and not {id(h) for h in e.found} & used:
            near.append(e)
    return describe(score, subject, accepted), near


def _rank(e):
    """Plain statements are preferred to changed ones."""
    return e.score - (0.08 if e.inverted else 0 if e.ratio == 1 else 0.04)


def _same_place(a, b, length):
    share = Fraction(9, 10)
    return (
        a.voice == b.voice
        and b.t < a.t + length * a.ratio * share
        and a.t < b.t + length * b.ratio * share
    )


def _threshold(score, e):
    """Short subjects and changed forms are found by chance more easily, so they must fit better."""
    first = score.voices[e.voice][0].on
    if e.t == first or (e.hits[0] and e.hits[0].on == first):
        return 0.66  # a voice that enters for the first time very likely has the subject
    if e.ratio == 1 and not e.inverted:
        return 0.8 if e.size >= 8 else 0.9
    if e.size >= 8:
        return 0.9
    return 1 if e.inverted else 0.92


def describe(score, subject, entries):
    """Sort the entries and name their form, role and key."""
    entries.sort(key=lambda e: (e.t, score.main.index(e.voice)))
    home = next(
        (e.level for e in entries if e.voice == subject.voice and e.t == subject.start),
        subject.notes[0].diatonic,
    )
    second = subject.entry_order[1]
    answer = next((e for e in entries if e.voice == second and not e.partial), None)
    answer_level = (answer.level - home) % 7 if answer else 4
    for e in entries:
        longest = e.t + subject.length * e.ratio + 2 * score.beat_at(e.t)
        e.end = min(max(h.end for h in e.found), longest)
        e.transform = _transform(e, subject)
        level = (e.level - home) % 7
        e.role = "entry"
        if e.transform == "original" and level in (0, answer_level):
            e.role = "dux" if level == 0 else "comes"
        e.key, e.mode = (None, None) if e.inverted else _key(score, subject, e, home)
    return entries


def _transform(e, subject):
    if e.partial:
        return "partial"
    if e.inverted:
        return "inverted"
    if e.ratio != 1:
        return "diminished" if e.ratio < 1 else "augmented"
    inner = list(zip(e.hits, subject.pattern))[1:-1]
    moved = any(not h or h.on != e.t + offset for h, (offset, _) in inner)
    varied = e.exact < e.size * 0.75 or (e.size < 8 and moved)
    return "varied" if varied else "original"


def _key(score, subject, e, home):
    """The tonic moves with the subject; the thirds and sixths of the scale show the mode."""
    pairs = [(h, o) for h, o in zip(e.hits, subject.notes) if h]
    shifts = [h.midi - o.midi for h, o in pairs]
    step = (score.tonic[0] + e.level - home) % 7

    def tonic_alter(shift):
        return nearest_alter(SEMITONES[score.tonic[0]] + score.tonic[1] + shift, step)

    # the usual shift; of two equally common ones, the one that gives the simpler key
    shift = max(sorted(set(shifts)), key=lambda x: (shifts.count(x), -abs(tonic_alter(x))))
    alter = tonic_alter(shift)
    modal = [h.midi - o.midi for h, o in pairs if (o.diatonic - score.tonic[0]) % 7 in (2, 5)]
    mode = score.mode
    if modal and modal.count(shift) * 2 < len(modal):
        mode = "minor" if mode == "major" else "major"
    return ((step, alter) if abs(alter) <= 2 else None), mode
