"""Chorales have no subject to follow, but a melody whose phrases end at the fermatas."""

from fractions import Fraction

from .cadences import CADENZA_TEXTS, cadenza_form, find_leading_note
from .events import general_events, with_schemata
from .model import SEMITONES, Entry, Event, Section, nearest_alter, pitch_class


def find_phrases(score):
    """The top voice cut after each fermata; None when the piece is not laid out like that."""
    melody = score.voices[score.main[0]]
    if len(score.main) < 3 or sum(n.fermata for n in melody) < 3:
        return None
    phrases = [[]]
    for n in melody:
        phrases[-1].append(n)
        if n.fermata:
            phrases.append([])
    phrases = [p for p in phrases if p]
    return phrases if len(melody) / len(phrases) >= 3 else None


def phrase_entries(phrases):
    """Phrases in the form of entries, so that the page can show them like a subject."""
    numbers, entries = {}, []
    for notes in phrases:
        # the length of the last note does not matter for a repetition
        content = tuple((n.dur if n is not notes[-1] else 0, n.midi) for n in notes)
        again = content in numbers
        count = numbers.setdefault(content, len(numbers) + 1)
        entries.append(
            Entry(
                notes[0].voice,
                notes[0].on,
                notes,
                exact=len(notes),
                end=notes[-1].end,
                role="comes" if again else "dux",
                label=f"Phrase {count}" + (" again" if again else ""),
                note=f"From {notes[0].name} to {notes[-1].name}.",
            )
        )
    return entries


def describe(score, bass, entries, schemata):
    """Events and sections of a chorale."""
    ends = [e.hits[-1].end for e in entries]
    # the phrase endings name Phrygian cadences themselves
    schemata = [s for s in schemata if not s.title.startswith("Phrygian")]
    events = with_schemata(general_events(score, bass), schemata)
    events = [e for e in events if not any(e.t < t < e.end for t in ends)]
    sections = []
    for e, following in zip(entries, [*entries[1:], None]):
        cadence = _phrase_ending(score, bass, e.hits[-1])
        events.append(cadence)
        sections.append(
            Section(
                e.t if sections else Fraction(0),
                following.t if following else score.end,
                e.label,
                "phrase",
                [e],
                f"The melody goes from {e.first.name} to {e.hits[-1].name}. {cadence.title}.",
            )
        )
    return sorted(events, key=lambda e: (e.t, -e.priority)), sections


def _phrase_ending(score, bass, final):
    """Name the cadence on which a phrase ends. ``final`` is the note under the fermata."""
    notes = [b.note for b in bass if b.note.on < final.end]
    i = len(notes) - 1
    while i > 0 and notes[i].on > final.on:
        i -= 1

    def chord(i):
        root = notes[i]
        t = max(final.on, root.on)
        above = [n for v in score.voices for n in [score.sounding(v, t)] if n and n is not root]
        return {(n.diatonic - root.diatonic) % 7: n for n in above}

    if not set(chord(i)) <= {0, 2, 4} and i + 1 < len(notes):  # the bass still moves
        i += 1
    root, intervals = notes[i], chord(i)
    j = i - 1
    while j > 0 and (notes[j].midi - root.midi) % 12 == 0:
        j -= 1
    before = notes[j] if j >= 0 else None

    def event(title, text, t):
        return Event(t, final.end, "cadence", title, text, 8)

    if before is None or not set(intervals) <= {0, 2, 4}:
        text = f"The melody rests on {final.name} over the bass {root.name}."
        return event("Phrase ending", text, max(final.on, root.on))

    third = intervals.get(2)
    mode = ""
    if third:
        mode = "major" if (third.midi - root.midi) % 12 == 4 else "minor"
    home = (root.step, root.alter) == score.tonic
    motion = f"Bass {before.name} to {root.name}"
    falls_a_fifth = (root.diatonic - before.diatonic) % 7 == 3 and (
        root.midi - before.midi
    ) % 12 == 5
    leading = find_leading_note(score, before, None, before.on, root.on)
    if falls_a_fifth and leading:
        text = f"{motion}, with {leading.name} as leading note. The melody ends on {final.name}."
        if home and score.mode == "minor" and mode == "major":
            text += " The last chord is major."
        title = f"Perfect cadence in {root.pitch_class} {score.mode if home else mode}"
        form = cadenza_form(score, before, before.on, root.on)
        if form:
            title, text = f"{title}: {form}", f"{text} {CADENZA_TEXTS[form]}"
        return event(title, text, before.on)

    key = _key_of_dominant(score, root, third) if mode == "major" and not home else None
    if key:
        text = (
            f"The phrase stops on the dominant, {root.pitch_class} major. {motion}; "
            f"the melody ends on {final.name}."
        )
        if before.midi - root.midi == 1:
            text += " The bass falls a semitone to it."
            return event(f"Phrygian half cadence in {key}", text, before.on)
        return event(f"Half cadence in {key}", text, before.on)
    title = f"Close on {root.pitch_class} {mode}".strip()
    text = f"{motion}; the melody ends on {final.name}."
    if root.diatonic - before.diatonic == -1:
        text += " The bass closes like a tenor, from the step above (clausula tenorizans)."
    elif root.midi - before.midi == 1:
        text += " The bass closes like a soprano, from the leading note (clausula cantizans)."
    return event(title, text, before.on)


def _key_of_dominant(score, root, third):
    """The key in which a major chord is the dominant, if its third shows that it is one."""
    step = (root.step + 3) % 7
    alter = nearest_alter(root.midi + 5, step)
    if (step, alter) == score.tonic:
        return score.key_name()
    if third.alter == score.key_alter(third.step) or abs(alter) > 1:
        return None
    mediant = (step + 2) % 7
    size = (SEMITONES[mediant] + score.key_alter(mediant) - SEMITONES[step] - alter) % 12
    return f"{pitch_class(step, alter)} {'major' if size == 4 else 'minor'}"
