"""Cadences, and which of the three Neapolitan forms their dominant takes."""

from dataclasses import dataclass
from fractions import Fraction

from .figures import interval
from .model import Event, Note
from .wording import voice_name

CADENZA_TEXTS = {
    "cadenza semplice": "The dominant has a plain chord (cadenza semplice).",
    "cadenza composta": "Over the dominant a fourth resolves to the third (cadenza composta).",
    "cadenza doppia": (
        "The dominant passes through third, 6/4, 5/4 and third again (cadenza doppia)."
    ),
}


@dataclass
class _Cadence:
    kind: str  # perfect or deceptive
    dominant: Note
    goal: Note
    leading: Note
    resolution: Note | None
    mode: str | None
    suspended: bool
    form: str | None  # semplice, composta or doppia
    weight: int  # how clearly it closes


def find_cadences(score, bass):
    """The clear cadences as events, and weaker ones as places to review."""
    events, doubts, used = [], [], []
    found = [c for pair in zip(range(len(bass)), bass[1:]) if (c := _cadence(score, bass, pair[0]))]
    for c in sorted(found, key=lambda c: -c.weight):
        t = c.goal.on
        if any(abs(t - u) < 2 * score.beat_at(t) for u in used):
            continue
        if c.weight >= 5 and (c.mode or c.kind == "perfect"):
            used.append(t)
            events.append(_describe_cadence(score, c))
        elif c.weight == 4 and c.kind == "perfect":
            doubts.append((t, f"possible cadence on {c.goal.pitch_class}, not listed"))
    return events, doubts


def _cadence(score, bass, i):
    """The bass falls a fifth, or rises a step, while a leading note belongs to the first chord."""
    (a, a_dur, a_voice), (b, b_dur, b_voice) = bass[i], bass[i + 1]
    if a_voice != b_voice or a.on + a_dur != b.on:
        return None
    steps = b.diatonic - a.diatonic
    perfect = steps % 7 == 3 and (b.midi - a.midi) % 12 == 5
    if not (perfect or steps == 1) or not score.on_beat(b.on):
        return None

    start = a.on  # an octave leap on the dominant belongs to it
    while i and bass[i - 1].voice == a_voice:
        before = bass[i - 1]
        if (before.note.midi - a.midi) % 12 or before.note.on + before.dur != start:
            break
        i, start = i - 1, before.note.on

    leading = find_leading_note(score, a, a_voice, start, b.on)
    if not leading:
        return None
    resolution = _resolution(score, leading, b.on)
    if not perfect and not resolution:
        return None

    above = [n for v in score.voices if v != b_voice for n in [score.sounding(v, b.on)] if n]
    if not {(n.diatonic - b.diatonic) % 7 for n in above} <= {0, 2, 4}:
        return None
    third = next((n for n in above if (n.diatonic - b.diatonic) % 7 == 2), None)
    top = max(above, key=lambda n: n.midi, default=None)
    suspended = any(
        (n.midi - a.midi) % 12 == 5 and n.on <= a.on + a_dur / 2 and a.on < n.end
        for v in score.main
        if v != a_voice
        for n in score.voices[v]
    )
    bar = score.bar_at(b.on)
    weight = sum(
        (
            2 * bool(resolution),
            b.on - start >= bar.beat,
            b_dur >= bar.beat,
            suspended,
            (b.on - bar.start) % max(bar.beat, bar.length / 2) == 0,
            bool(top and (top.diatonic - b.diatonic) % 7 == 0),
        )
    )
    mode = None
    if third:
        mode = "major" if (third.midi - b.midi) % 12 == 4 else "minor"
    kind = "perfect" if perfect else "deceptive"
    form = cadenza_form(score, a, start, b.on) if perfect else None
    return _Cadence(kind, a, b, leading, resolution, mode, suspended, form, weight)


def find_leading_note(score, dominant, voice, start, end):
    """The last major third above the dominant that sounds between start and end."""
    leading = None
    for v, line in score.voices.items():
        for n in line:
            if (
                v != voice
                and n.on < end
                and n.end > start
                and (n.midi - dominant.midi) % 12 == 4
                and (n.diatonic - dominant.diatonic) % 7 == 2
                and (not leading or n.on > leading.on)
            ):
                leading = n
    return leading


def _resolution(score, leading, t):
    """The note a semitone above the leading note, if its voice has it at time t."""
    if leading.voice not in score.main:
        return None
    line = score.voices[leading.voice]
    i = line.index(leading) + 1
    following = line[i] if i < len(line) else None
    if following and following.on < t:  # an ornament or anticipation comes between
        following = score.sounding(leading.voice, t) or following
    if following and following.on <= t < following.end and following.midi == leading.midi + 1:
        return following
    return None


def _describe_cadence(score, c):
    t, beat, voice = c.goal.on, score.beat_at(c.goal.on), voice_name(c.leading.voice)
    if c.kind == "deceptive":
        text = (
            f"The {voice} rises {c.leading.name} to {c.resolution.name}, but the bass steps up "
            f"from {c.dominant.name} to {c.goal.name} "
            f"instead of going to {c.resolution.pitch_class}."
        )
        return Event(c.dominant.on, t + 2 * beat, "cadence", "Deceptive cadence", text, 7)

    final = t + score.bar_at(t).length * 2 >= score.end
    home = (c.goal.step, c.goal.alter) == score.tonic
    mode = score.mode if home and (final or not c.mode) else c.mode or ""
    name = "Final cadence" if final else "Perfect cadence"
    text = f"Bass {c.dominant.name} to {c.goal.name}, {voice} {c.leading.name}"
    text += f" to {c.resolution.name}" if c.resolution else " as leading note"
    text += ", with a 4-3 suspension over the dominant." if c.suspended and not c.form else "."
    text += f" {CADENZA_TEXTS[c.form]}" if c.form else ""
    if final and home and score.mode == "minor" and c.mode == "major":
        text += " The last chord is major."
    title = f"{name} in {c.goal.pitch_class} {mode}".rstrip()
    title += f": {c.form}" if c.form else ""
    return Event(c.dominant.on, t + max(2 * beat, 1), "cadence", title, text, 8)


def cadenza_form(score, dominant, start, end):
    """Which of the three Neapolitan cadences the dominant forms, by the intervals above it."""
    grid = min(Fraction(1, 2), score.beat_at(start) / 2)
    course = []
    t = start
    while t < end:
        above = {interval(n, dominant) for n in notes_above(score, dominant, t)} - {1, 8}
        stage = None
        if {4, 6} <= above and 3 not in above:
            stage = "64"
        elif 4 in above and 3 not in above:
            stage = "4"
        elif 3 in above and 4 not in above:
            stage = "3"
        if stage and (not course or course[-1] != stage):
            course.append(stage)
        t += grid
    for i in range(len(course) - 3):
        if course[i : i + 4] == ["3", "64", "4", "3"]:
            return "cadenza doppia"
    if len(course) >= 2 and course[-1] == "3" and course[-2] in ("4", "64"):
        return "cadenza composta"
    return "cadenza semplice" if course == ["3"] else None


def notes_above(score, bass, t):
    notes = (score.sounding(v, t) for v in score.voices)
    return [n for n in notes if n and n is not bass and n.midi > bass.midi]
