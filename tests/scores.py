"""Small scores for the tests, written as text.

A voice is a string of notes such as ``"C5:1 D5:1/2 r:1/2 E5:2^"``: name, length in quarter notes,
``r`` for a rest and ``^`` for a fermata.
"""

import re
from fractions import Fraction
from math import lcm

from partimento_synth.musicxml import load

NOTE = re.compile(r"([A-G])(#*|b*)(\d)")


def parse_voice(text):
    """[(onset, length, name or None, fermata)]"""
    notes, t = [], Fraction(0)
    for word in text.split():
        name, length = word.rstrip("^").split(":")
        notes.append((t, Fraction(length), None if name == "r" else name, word.endswith("^")))
        t += Fraction(length)
    return notes


def musicxml(parts, meter=(4, 4), fifths=0, mode="major", title="Test", transpose=""):
    """``parts`` is a list of parts; each part is a list of voices as given by parse_voice."""
    bar = Fraction(4 * meter[0], meter[1])
    lengths = [x[i] for part in parts for voice in part for x in voice for i in (0, 1)]
    divisions = lcm(*(x.denominator for x in lengths), bar.denominator)
    end = max(t + d for part in parts for voice in part for t, d, *_ in voice)
    body = ""
    for i, part in enumerate(parts, 1):
        body += f'<part id="P{i}">'
        for number in range(int(-(-end // bar))):
            body += f'<measure number="{number + 1}">'
            if number == 0:
                body += (
                    f"<attributes><divisions>{divisions}</divisions>"
                    f"<key><fifths>{fifths}</fifths><mode>{mode}</mode></key>"
                    f"<time><beats>{meter[0]}</beats><beat-type>{meter[1]}</beat-type></time>"
                    f"{transpose}</attributes>"
                )
            for j, voice in enumerate(part):
                if j:
                    body += f"<backup><duration>{bar * divisions}</duration></backup>"
                body += _measure(voice, number * bar, (number + 1) * bar, divisions, j + 1)
            body += "</measure>"
        body += "</part>"
    names = "".join(f'<score-part id="P{i + 1}"/>' for i in range(len(parts)))
    return (
        f'<score-partwise version="4.0"><work><work-title>{title}</work-title></work>'
        f"<part-list>{names}</part-list>{body}</score-partwise>"
    )


def _measure(voice, start, end, divisions, number):
    out, now = "", start
    for t, length, name, fermata in voice:
        a, b = max(t, start), min(t + length, end)
        if a >= b:
            continue
        if a > now:
            out += f"<forward><duration>{(a - now) * divisions}</duration></forward>"
        now = b
        pitch = "<rest/>"
        ties = ""
        if name:
            step, sign, octave = NOTE.fullmatch(name).groups()
            alter = len(sign) * (1 if "#" in sign else -1)
            pitch = (
                f"<pitch><step>{step}</step><alter>{alter}</alter><octave>{octave}</octave></pitch>"
            )
            ties += '<tie type="stop"/>' if a > t else ""
            ties += '<tie type="start"/>' if b < t + length else ""
        staff = 1 if not name or int(name[-1]) >= 4 else 2
        marks = "<notations><fermata/></notations>" if fermata else ""
        out += (
            f"<note>{pitch}<duration>{(b - a) * divisions}</duration>{ties}"
            f"<voice>{number}</voice><staff>{staff}</staff>{marks}</note>"
        )
    if now < end:
        out += f"<forward><duration>{(end - now) * divisions}</duration></forward>"
    return out


def make_score(tmp_path, *voices, **options):
    """A Score with one part for each voice."""
    path = tmp_path / "score.musicxml"
    path.write_text(musicxml([[parse_voice(v)] for v in voices], **options), encoding="utf8")
    return load(path)
