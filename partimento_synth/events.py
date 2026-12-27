"""Finds what happens in the piece and describes it.

Every pitch in a text is read from the score.
"""

from dataclasses import dataclass
from fractions import Fraction

from .cadences import find_cadences
from .figures import interval
from .model import STEPS, Event, Note
from .wording import (
    INTERVALS,
    capital,
    duration,
    interval_name,
    note_names,
    number,
    voice_name,
    with_article,
)

ALTERED_FORMS = {
    "inverted": ("Inverted subject", "Each step goes the other way"),
    "diminished": ("Subject in halved values", "All note values are halved"),
    "augmented": ("Subject in doubled values", "All note values are doubled"),
}
SUSPENSIONS = {7: "7-6", 4: "4-3", 2: "9-8"}


def find_events(score, bass, subject, entries, sections, exposition_end, schemata):
    """All events, thinned out to what a listener can read; and doubtful cadences."""
    events = []
    if subject:
        events += _opening(score, subject, entries)
        events += _countersubjects(score, subject, entries)
        strettos = find_strettos(subject, entries)
        events += [_stretto(score, a, b) for a, b in strettos]
        events += _later_entries(score, entries, strettos, exposition_end)
    cadences, doubts = find_cadences(score, bass)
    events += cadences
    events += general_events(score, bass)
    for section in sections:
        events += _episode(score, section)
    events = with_schemata(events, schemata)
    return _thin_out(score, events), doubts


def general_events(score, bass):
    """Events that do not depend on a subject."""
    return [
        *_suspension_chains(score, bass),
        *_pedals(score, bass),
        *_chromatic_lines(score),
    ]


def with_schemata(events, schemata):
    """Add the schemata, and leave out plainer descriptions of the same passage."""

    def named_already(e):
        plain = e.title.startswith(("Sequence", "Suspensions", "Episode"))
        length = e.end - e.t
        return plain and any(
            min(e.end, s.end) - max(e.t, s.t) >= length / 2
            for s in schemata
            if not s.title.startswith("Phrygian")
        )

    return [e for e in events if not named_already(e)] + schemata


# --- the subject and what goes with it --------------------------------------------------------


def _opening(score, subject, entries):
    notes = subject.notes
    high, low = max(notes, key=lambda n: n.midi), min(notes, key=lambda n: n.midi)
    alone = subject.answer_at >= notes[-1].on
    yield Event(
        subject.start,
        max(subject.answer_at, notes[-1].on),
        "other",
        "The subject alone" if alone else "The subject",
        f"{capital(number(len(notes)))} notes in the {voice_name(subject.voice)}, "
        f"from {notes[0].name} to {notes[-1].name}, between {low.name} and {high.name}.",
        6,
    )
    answer = next((e for e in entries if e.voice == subject.entry_order[1]), None)
    if not answer:
        return
    steps = answer.level - notes[0].diatonic
    adjusted = [
        (o, h) for h, o in zip(answer.hits, notes) if h and h.diatonic - o.diatonic != steps
    ]
    side = "above" if steps > 0 else "below"
    voice = voice_name(answer.voice)
    if adjusted:
        o, h = adjusted[0]
        distance = f"{with_article(interval_name(steps))} {side}" if steps else "at the unison"
        count = (
            "One note is" if len(adjusted) == 1 else f"{capital(number(len(adjusted)))} notes are"
        )
        title = "Tonal answer"
        text = (
            f"The {voice} answers {distance}. {count} adjusted to stay in the key: "
            f"{o.name} is answered by {h.name}, not by {STEPS[(o.diatonic + steps) % 7]}."
        )
    else:
        title = "Real answer"
        text = f"The {voice} answers {with_article(interval_name(steps))} {side}, step for step."
    yield Event(answer.t, answer.t + subject.length, "other", title, text, 6)


def find_countersubjects(score, subject, entries):
    """What the first voice plays against later entries, if it returns with other statements.

    Gives (name, [(voice, notes), ...]) for up to two countersubjects.
    """
    statements = [e for e in entries if e.transform == "original"]
    order = subject.entry_order
    if len(statements) < 3:
        return []
    found, taken = [], set()
    for name, voice in zip(("Countersubject", "Second countersubject"), order[1:]):
        host = next((e for e in statements if e.voice == voice), None)
        if not host:
            break
        line = [
            n
            for n in score.voices[order[0]]
            if host.t <= n.on <= host.t + subject.length
            and (n.on > host.t or n not in subject.notes)
        ]
        if len(line) < 5:
            continue
        pattern = [(n.on - host.t, n.diatonic - host.level) for n in line]
        uses = [(order[0], line)]
        for e in statements:
            if e is host or e.t <= host.t:
                continue
            for v in score.main:
                notes = _same_line(score, v, e, pattern, taken) if v != e.voice else None
                if notes:
                    uses.append((v, notes))
        taken |= {id(n) for _, notes in uses for n in notes}
        if len(uses) >= 3 or len(uses) == len(order) == 2:
            found.append((name, uses))
    return found


def _same_line(score, voice, entry, pattern, taken):
    """The notes of a voice that match the pattern at an entry, on any step of the scale."""
    onsets = {n.on: n for n in score.voices[voice]}
    best_share, best = 0, None
    for offset in range(7):
        notes = []
        for t, step in pattern:
            n = onsets.get(entry.t + t)
            if n and (n.diatonic - entry.level - step - offset) % 7 == 0:
                notes.append(n)
        if any(id(n) in taken for n in notes[:3]):
            continue
        share = len(notes) / len(pattern) - (0.08 if offset else 0)
        if share > best_share:
            best_share, best = share, notes
    return best if best_share >= 0.68 else None


def _countersubjects(score, subject, entries):
    for name, uses in find_countersubjects(score, subject, entries):
        for i, (voice, notes) in enumerate(uses):
            more = len(uses) - 1
            text = f"Against the subject the {voice_name(voice)} has {note_names(notes[:6])}"
            text += " and so on." if len(notes) > 6 else "."
            if i == 0:
                text += f" It returns with {number(more)} later statement{'s' if more > 1 else ''}."
            yield Event(
                notes[0].on,
                max(n.end for n in notes),
                "countersubject",
                f"{name} in the {voice_name(voice)}",
                text,
                5 if i == 0 else 4,
            )


def find_strettos(subject, entries):
    """Pairs of statements where the second voice enters well before the first has finished."""
    full = [e for e in entries if not e.partial]
    return [
        (a, b)
        for a, b in zip(full, full[1:])
        if a.voice != b.voice and a.t < b.t < a.t + subject.length * a.ratio * Fraction(85, 100)
    ]


def _stretto(score, a, b):
    distance = b.start - a.start if b.start > a.start else b.t - a.t
    first, second = voice_name(a.voice), voice_name(b.voice)
    return Event(
        a.start,
        max(a.end, b.end),
        "stretto",
        f"Stretto: {first} and {second}",
        f"The {second} enters on {b.first.name}, {duration(score, a.t, distance)} after the "
        f"{first} on {a.first.name}, before that statement has ended.",
        7,
    )


def _later_entries(score, entries, strettos, exposition_end):
    in_stretto = {id(e) for pair in strettos for e in pair}
    for e in entries:
        voice = voice_name(e.voice)
        if e.transform in ALTERED_FORMS:
            title, text = ALTERED_FORMS[e.transform]
            title, text = f"{title}: {voice}", f"{text}, from {e.first.name}."
            yield Event(e.start, e.end, "other", title, text, 6)
        elif e.key and e.t >= exposition_end - Fraction(1, 8) and id(e) not in in_stretto:
            what, part = "Subject", "The subject"
            if e.partial:
                what, part = "Subject head", "The opening of the subject"
            title = f"{what} in {score.key_name(e.key, e.mode)}: {voice}"
            yield Event(
                e.start, e.end, "other", title, f"{part} in the {voice}, from {e.first.name}.", 4
            )


# --- lines ------------------------------------------------------------------------------------


@dataclass
class _Suspension:
    t: Fraction
    name: str
    held: Note
    falls_to: Note
    bass: Note


def _suspensions(score, bass):
    found = []
    for voice in score.main:
        line = score.voices[voice]
        for held, following in zip(line, line[1:]):
            if following.on != held.end or following.diatonic != held.diatonic - 1:
                continue
            under = next((b for b, d, _ in bass if b.on <= following.on < b.on + d), None)
            for b, _, bass_voice in bass:
                if not held.on < b.on < held.end or bass_voice == voice or under is not b:
                    continue
                beat, name = score.beat_at(b.on), SUSPENSIONS.get(interval(held, b))
                timely = held.end - b.on <= 2 * beat and b.on - held.on >= beat / 2
                resolves = name != "4-3" or (following.midi - b.midi) % 12 in (3, 4)
                if name and timely and resolves and held.diatonic > b.diatonic:
                    found.append(_Suspension(b.on, name, held, following, b))
    return sorted(found, key=lambda s: (s.t, s.held.voice))


def _suspension_chains(score, bass):
    found = _suspensions(score, bass)
    chain = []
    for s in [*found, None]:
        if chain and (
            not s or not chain[-1].t < s.t <= chain[-1].t + 4 * score.beat_at(chain[-1].t)
        ):
            if len(chain) >= 2:
                yield _suspension_event(score, chain)
            chain = []
        if s:
            chain.append(s)


def _suspension_event(score, chain):
    first, second, last = chain[0], chain[1], chain[-1]
    end = last.falls_to.end
    if end - last.t >= 4 * score.beat_at(first.t):
        end = last.falls_to.on + 1
    names = ", ".join(s.name for s in chain[:4]) + (" ..." if len(chain) > 4 else "")
    text = (
        f"{capital(voice_name(first.held.voice))} {first.held.name} is held over the bass "
        f"{first.bass.name} and falls to {first.falls_to.name}; then "
        f"{voice_name(second.held.voice)} {second.held.name} falls to {second.falls_to.name}."
    )
    return Event(first.t, end, "suspension", f"Suspensions: {names}", text, 3)


def _pedals(score, bass):
    i = 0
    while i < len(bass):
        note, length, voice = bass[i]
        end = note.on + length
        i += 1
        while i < len(bass) and bass[i].note.midi == note.midi and bass[i].note.on == end:
            end += bass[i].dur
            i += 1
        bar = score.bar_at(note.on)
        if end - note.on >= max(5 * bar.beat, bar.length * Fraction(5, 4)):
            held = duration(score, note.on, end - note.on)
            text = f"The {voice_name(voice)} holds {note.name} for {held}."
            yield Event(note.on, end, "pedal", f"Pedal on {note.pitch_class}", text, 6)


def _chromatic_lines(score):
    for voice in score.main:
        line = score.voices[voice]
        i = 0
        while i < len(line) - 1:
            step = line[i + 1].midi - line[i].midi
            j = i
            while (
                abs(step) == 1
                and j + 1 < len(line)
                and line[j + 1].on == line[j].end
                and line[j + 1].midi - line[j].midi == step
            ):
                j += 1
            if j - i >= 4:
                title = f"Chromatic line in the {voice_name(voice)}"
                text = f"{note_names(line[i : j + 1])}, semitone by semitone."
                yield Event(line[i].on, line[j].end, "chromatic", title, text, 5)
            i = max(j, i + 1)


# --- episodes ---------------------------------------------------------------------------------


def _episode(score, section):
    if section.kind not in ("episode", "coda"):
        return
    found = _sequence(score, section.start, section.end)
    if found:
        t, length, repeats, steps = found
        down, size = steps < 0, abs(steps)
        by = "step" if size == 1 else f"{INTERVALS[size]}s"
        times = "twice" if repeats == 1 else f"{number(repeats + 1)} times"
        yield Event(
            t,
            t + (repeats + 1) * length,
            "episode",
            f"Sequence {'falling' if down else 'rising'} by {by}",
            f"A pattern of {duration(score, t, length)} is stated {times}, "
            f"each time {with_article(INTERVALS[size])} {'lower' if down else 'higher'}.",
            6,
        )
    elif section.kind == "episode":
        length = duration(score, section.start, section.end - section.start)
        text = f"No complete statement of the subject for {length}."
        yield Event(section.start, section.end, "episode", "Episode", text, 2)


def _sequence(score, start, end):
    """The longest passage in which all voices repeat a pattern on another step.

    Gives (start, length of the pattern, number of repeats, steps per repeat).
    """
    bar = score.bar_at(start)
    best, best_span = None, 0
    for length in sorted({bar.beat, 2 * bar.beat, bar.length / 2, bar.length, 2 * bar.length}):
        if length < bar.beat or start + 2 * length > end + bar.beat:
            continue
        limit = end + length / 4
        t = start
        while t + 2 * length <= limit:
            repeats, steps = 0, None
            while t + (repeats + 2) * length <= limit:
                shift = _shift(score, t + repeats * length, length)
                if not shift or (repeats and shift != steps):
                    break
                steps = shift
                repeats += 1
            if repeats * length > best_span:
                best, best_span = (t, length, repeats, steps), repeats * length
            t += bar.beat
    return best


def _shift(score, t, length):
    """By how many steps the passage after t + length moves the one before it; None if unclear."""
    shifts, total = [], 0
    for voice in score.main:
        line = score.voices[voice]
        first = [(n.on - t, n.diatonic) for n in line if t <= n.on < t + length]
        second = {
            n.on - t - length: n.diatonic for n in line if t + length <= n.on < t + 2 * length
        }
        if len(first) >= 2:
            total += len(first)
            shifts += [second[offset] - step for offset, step in first if offset in second]
    if total < 4 or not shifts:
        return None
    usual = max(sorted(set(shifts)), key=shifts.count)
    clear = shifts.count(usual) >= 0.72 * total
    return usual if clear and 0 < abs(usual) <= 4 else None


# --- choice -----------------------------------------------------------------------------------


def _thin_out(score, events):
    """At most two events begin together and four overlap; the more important ones stay."""
    kept = []
    for e in sorted(events, key=lambda e: -e.priority):
        e.end = min(e.end, score.end)
        if e.end <= e.t:
            e.end = e.t + 1
        close = [k for k in kept if abs(k.t - e.t) < score.beat_at(e.t)]
        overlapping = [k for k in kept if k.t < e.end and e.t < k.end]
        repeated = any(k.title == e.title and k.t == e.t for k in kept)
        crowded = len(overlapping) >= 4 and e.priority < 6
        if not repeated and len(close) < 2 and not crowded:
            kept.append(e)
    kept = kept[: max(12, len(score.bars) * 3 // 2)]
    return sorted(kept, key=lambda e: (e.t, -e.priority))
