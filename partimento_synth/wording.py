"""Words shared by the texts of events and sections."""

from fractions import Fraction

from .model import VOICE_NAMES

NUMBERS = [
    *("zero", "one", "two", "three", "four", "five", "six"),
    *("seven", "eight", "nine", "ten", "eleven", "twelve"),
]
INTERVALS = [
    *("unison", "second", "third", "fourth", "fifth", "sixth", "seventh", "octave"),
    *("ninth", "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth"),
]
UNITS = {
    Fraction(4): "whole note",
    Fraction(3): "dotted half",
    Fraction(2): "half note",
    Fraction(3, 2): "dotted quarter",
    Fraction(1): "quarter note",
    Fraction(3, 4): "dotted eighth",
    Fraction(1, 2): "eighth note",
    Fraction(1, 4): "sixteenth note",
}


def capital(text):
    return text[0].upper() + text[1:]


def lower_first(text):
    return text[0].lower() + text[1:]


def voice_name(voice):
    return VOICE_NAMES[voice].lower()


def number(x):
    x = Fraction(x)
    if x.denominator == 1:
        return NUMBERS[int(x)] if 0 < x < len(NUMBERS) else str(int(x))
    return (f"{int(x)} " if x >= 1 else "") + str(x % 1)


def duration(score, t, length):
    """A length counted in the beats of the metre at time t: "three half notes"."""
    beat = score.beat_at(t)
    count = Fraction(length) / beat
    return f"{number(count)} {UNITS.get(beat, 'beat')}{'' if count <= 1 else 's'}"


def interval_name(steps):
    steps = abs(steps)
    if steps < len(INTERVALS):
        return INTERVALS[steps]
    octaves = "two octaves" if steps // 7 == 2 else f"{steps // 7} octaves"
    return f"{INTERVALS[steps % 7]} and {octaves}"


def with_article(word):
    return ("an " if word[0] in "aeiou" else "a ") + word


def note_names(notes):
    return " ".join(n.name for n in notes)
