"""Divides a fugue into exposition, episodes, entries, strettos and coda."""

from fractions import Fraction

from .events import find_strettos
from .model import Section
from .wording import duration, lower_first, voice_name

TOLERANCE = Fraction(1, 8)


def exposition_end(score, subject, entries):
    """The end of the last voice's first statement."""
    firsts = []
    for voice in subject.entry_order:
        e = next((e for e in entries if e.voice == voice), None)
        limit = 4 * subject.length + 2 * score.bars[0].length
        if e and (not firsts or e.t <= firsts[-1].t + limit):
            firsts.append(e)
    return max((e.t + subject.length for e in firsts), default=Fraction(0))


def find_sections(score, subject, entries, expo_end):
    if not subject or not entries:
        return [Section(Fraction(0), score.end, "Whole piece", "whole")]
    groups = _group_entries(score, subject, entries, expo_end)
    _name_groups(score, groups, find_strettos(subject, entries))

    sections = []
    episodes = 0
    for group in groups:
        if sections and group.start != sections[-1].end:
            before = sections[-1]
            gap = group.start - before.end
            if gap >= score.bar_at(before.end).length * Fraction(3, 4):
                episodes += 1
                name = f"Episode {episodes}"
                sections.append(Section(before.end, group.start, name, "episode"))
            else:
                before.end = group.start
        sections.append(group)

    end = sections[-1].end
    if score.end - end >= score.bar_at(max(Fraction(0), end - TOLERANCE)).length:
        sections.append(Section(end, score.end, "Coda", "coda"))
    else:
        sections[-1].end = score.end
    return sections


def _group_entries(score, subject, entries, expo_end):
    """Complete statements that follow closely on each other belong together."""
    groups = []
    for e in entries:
        if e.partial:
            continue
        end = min(max(e.t + subject.length * e.ratio, e.onsets[-1]), score.end)
        close = min(score.bar_at(e.start).length, subject.length / 2)
        if groups and (e.start < expo_end - TOLERANCE or e.start - groups[-1].end < close):
            groups[-1].entries.append(e)
            groups[-1].end = max(groups[-1].end, end)
        else:
            groups.append(Section(e.start, end, "", "entries", [e]))
    return groups


def _name_groups(score, groups, strettos):
    count = 0
    for group in groups:
        if group is groups[0]:
            group.name, group.kind, group.start = "Exposition", "exposition", Fraction(0)
        elif any(a in group.entries and b in group.entries for a, b in strettos):
            count += 1
            group.name, group.kind = f"Stretto {count}", "stretto"
        else:
            keys = dict.fromkeys(score.key_name(e.key, e.mode) for e in group.entries if e.key)
            group.name = "Entry" if len(group.entries) == 1 else "Entries"
            if 1 <= len(keys) <= 2:
                group.name += " in " + " and ".join(keys)
            else:
                group.name = "Entries"


def summarize(score, sections, events):
    """Write the summary of every section."""
    for x in sections:
        if x.kind == "whole":
            x.summary = "No subject was recognised, so the piece is shown as one section."
            continue
        names = [f"{voice_name(e.voice)} on {e.first.pitch_class}" for e in x.entries]
        if x.kind == "exposition":
            text = f"The subject enters in this order: {', '.join(names)}."
        elif x.entries:
            forms = [
                name if e.transform == "original" else f"{name} ({e.transform})"
                for name, e in zip(names, x.entries)
            ]
            text = f"Statements: {', '.join(forms)}."
        elif x.kind == "episode":
            length = duration(score, x.start, x.end - x.start)
            text = f"No complete statement of the subject for {length}."
        else:
            text = "After the last complete statement of the subject."
        cadences = [e.title for e in events if e.kind == "cadence" and x.start <= e.t < x.end]
        if cadences:
            text += f" {cadences[-1][0]}{lower_first(cadences[-1])[1:]}."
        x.summary = text
