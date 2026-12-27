"""The steps from a score file to a finished page."""

from dataclasses import dataclass, field

from . import chorale, events, figures, harmony, schemata, sections, subject
from .drawing import draw
from .model import BassNote, Entry, Event, Figure, Harmony, Section, Subject, as_number
from .musicxml import load
from .page import page_data, write_page
from .wording import voice_name


@dataclass
class Options:
    title: str | None = None
    subtitle: str | None = None
    full_name: str | None = None  # what the button for the complete version says
    credit: str | None = None
    density: str | None = None  # half, beat or bar
    voices: int | None = None
    subject_notes: int | None = None
    tempo: int | None = None
    edits: dict = field(default_factory=dict)


@dataclass
class Doubt:
    """A place that a reader should check. ``rank`` 1 is the most important."""

    t: object
    rank: int
    text: str
    code: str = ""  # for "add_entries" in an edits file


@dataclass
class Analysis:
    kind: str  # fugue, chorale or other
    bass: list[BassNote]
    figures: list[Figure]
    harmonies: list[Harmony]
    subject: Subject | None
    entries: list[Entry]
    events: list[Event]
    sections: list[Section]
    review: list[Doubt]
    messages: list[str]  # corrections that could not be applied


def make_page(path, out, options=None):
    """Read a score, analyse it and write the page. Returns score, analysis and page data."""
    options = options or Options()
    score = load(path, options.voices)
    analysis = analyse(score, options)
    drawing = draw(score, analysis.bass, analysis.entries, analysis.figures, analysis.harmonies)
    data = page_data(score, analysis)
    write_page(out, score, analysis, data, drawing, options)
    return score, analysis, data


def analyse(score, options=None):
    options = options or Options()
    edits, messages = options.edits, []
    bass, crossings = figures.bass_line(score)
    theme, entries, near = None, [], []
    if len(score.main) > 1:
        theme = subject.find_subject(score, options.subject_notes)
    phrases = None if theme else chorale.find_phrases(score)
    kind = "fugue" if theme else "chorale" if phrases else "other"
    if theme:
        entries, near = subject.find_entries(score, theme)
        if len(entries) < 2:
            score.warnings.append(
                "no subject with an answer was recognised; the piece is shown without entries"
            )
            kind, theme, entries, near = "other", None, [], []
        entries = _edit_entries(score, theme, entries, near, edits, messages)

    # a chorale changes its harmony with the beat
    density = options.density or ("beat" if phrases else "half")
    chords = figures.figure_bass(score, bass, density)
    _edit_figures(chords, edits, messages)

    harmonies = harmony.find_harmonies(score, bass)
    patterns = schemata.find_schemata(score, bass, harmonies)
    doubtful_cadences = []
    if phrases:
        entries = chorale.phrase_entries(phrases)
        found, parts = chorale.describe(score, bass, entries, patterns)
    else:
        expo_end = sections.exposition_end(score, theme, entries) if theme else 0
        parts = sections.find_sections(score, theme, entries, expo_end)
        found, doubtful_cadences = events.find_events(
            score, bass, theme, entries, parts, expo_end, patterns
        )
        sections.summarize(score, parts, found)
    dropped = {str(k) for k in edits.get("drop_events", [])}
    found = [e for e in found if not {e.title, str(as_number(e.t))} & dropped]

    review = _review(score, crossings, entries, near, doubtful_cadences, chords)
    return Analysis(kind, bass, chords, harmonies, theme, entries, found, parts, review, messages)


# --- corrections ------------------------------------------------------------------------------


def _edit_entries(score, theme, entries, near, edits, messages):
    dropped = set(edits.get("drop_entries", []))
    entries = [e for e in entries if e.code not in dropped]
    for code in edits.get("add_entries", []):
        entry = next((e for e in near if e.code == code), None)
        if entry:
            near.remove(entry)
        elif theme and code[:1] in score.main:
            entry = _search_at(score, theme, entries, code)
        if entry:
            entries = subject.describe(score, theme, [*entries, entry])
        else:
            messages.append(
                f"add_entries: {code} does not resemble the subject, "
                "or its notes belong to another entry"
            )
    return entries


def _search_at(score, theme, entries, code):
    """Look again, less strictly, for a statement at exactly this place."""
    used = {id(h) for e in entries for h in e.found}
    found = [
        m
        for ratio in subject.RATIOS
        for m in subject.find_matches(score, code[0], theme.pattern, ratio)
        if m.code == code and not {id(h) for h in m.found} & used
    ]
    return max(found, key=lambda m: m.score, default=None)


def _edit_figures(chords, edits, messages):
    for t, signs in edits.get("figures", {}).items():
        figure = next((f for f in chords if as_number(f.t) == float(t)), None)
        if figure:
            figure.signs = [s for s in signs.split("/") if s and s != "-"]
            figure.doubt = ""
        else:
            messages.append(f"figures: nothing is figured at {t}")


# --- review -----------------------------------------------------------------------------------


def _review(score, crossings, entries, near, cadences, chords):
    doubts = []

    def add(t, rank, text, code=""):
        doubts.append(Doubt(t, rank, f"Bar {score.place(t)}: {text}.", code))

    for bass, other in crossings:
        low, high = voice_name(bass.voice), voice_name(other.voice)
        add(
            bass.on,
            2,
            f"the {high} ({other.name}) goes below the {low} ({bass.name}). "
            f"The figures count from the {low}",
        )
    for e in entries:
        if e.score < 0.9 or e.partial:
            text = f"the {voice_name(e.voice)} entry matches {len(e.found)} of the "
            text += f"subject's {e.size} notes"
            text += " and is counted as an incomplete entry" if e.partial else ""
            add(e.start, 1, text)
    for e in near:
        if e.score >= (0.75 if e.size < 8 else 0.68) and e.exact >= 0.6 * e.size:
            text = (
                f"the {voice_name(e.voice)} from {e.first.name} resembles the subject "
                f"({len(e.found)} of {e.size} notes, not all in place) and is not counted"
            )
            add(e.start, 3, text, e.code)
    for t, text in cadences:
        add(t, 3, text)
    for f in chords:
        if f.doubt:
            add(f.t, 4, f"figure {'/'.join(f.signs) or '5/3'} over {f.bass.name}: {f.doubt}")
    return sorted(doubts, key=lambda d: (d.rank, d.t))
