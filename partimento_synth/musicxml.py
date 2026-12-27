"""Reads MusicXML (.musicxml, .xml, .mxl) into a Score."""

import re
import xml.etree.ElementTree as ET
import zipfile
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from .model import EXTRA_VOICES, SEMITONES, STEPS, VOICE_IDS, Bar, Note, Score, nearest_alter
from .voices import separate

# Parts count as single voices when at most this share of their notes overlap.
MAX_OVERLAP = 0.12


class InputError(Exception):
    """The file cannot be used; the message says why."""


@dataclass
class _Part:
    notes: list = field(default_factory=list)
    bars: list = field(default_factory=list)
    key: tuple | None = None  # fifths, mode
    tempo: float | None = None

    @property
    def mean_pitch(self):
        return sum(n.midi * n.dur for n in self.notes) / sum(n.dur for n in self.notes)

    @property
    def overlap(self):
        notes = sorted(self.notes, key=lambda n: n.on)
        end, count = Fraction(0), 0
        for n in notes:
            count += n.on < end
            end = max(end, n.end)
        return count / len(notes)


def load(path, voice_count=None):
    """Read a score. ``voice_count`` rebuilds that many voices, whatever parts the file has."""
    path = Path(path)
    root = _read_root(path)
    warnings = set()
    parts = [_PartReader(p, warnings).read() for p in root.findall("part")]
    parts = [p for p in parts if p.notes]
    if not parts:
        raise InputError("no pitched notes found")
    _align_bars(parts)

    if 1 < len(parts) <= 6 and not voice_count and all(p.overlap < MAX_OVERLAP for p in parts):
        if not all(a.mean_pitch >= b.mean_pitch - 2 for a, b in zip(parts, parts[1:])):
            parts.sort(key=lambda p: p.mean_pitch, reverse=True)
        lines, voicing = [p.notes for p in parts], "one part per voice"
    else:
        for i, part in enumerate(parts):
            for n in part.notes:
                n.layout = (i, *n.layout)
        lines = separate([n for p in parts for n in p.notes], voice_count)
        voicing = "rebuilt from a keyboard layout"
        warnings.add(
            f"the {len(lines)} voices were rebuilt from a keyboard layout; "
            "check places where voices cross"
        )

    voices = _single_lines(lines, warnings)
    keys = Counter(p.key for p in parts if p.key)
    fifths, mode = keys.most_common(1)[0][0] if keys else (0, None)
    score = Score(
        voices=voices,
        bars=max(parts, key=lambda p: len(p.bars)).bars,
        fifths=fifths,
        tempo=next((p.tempo for p in parts if p.tempo), None),
        meta={**_read_meta(root, path), "voicing": voicing},
        warnings=sorted(warnings),
    )
    _find_tonic(score, mode)
    _repair_spelling(score)
    return score


# --- XML -------------------------------------------------------------------------------------


def _read_root(path):
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                data = archive.read(_score_in_archive(archive))
        else:
            data = path.read_bytes()
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise InputError(f"not readable as XML: {e}") from e
    for e in root.iter():  # namespaces do not matter here
        if isinstance(e.tag, str):
            e.tag = e.tag.split("}")[-1]
    if root.tag == "score-timewise":
        raise InputError("time-wise MusicXML is not supported; export part-wise")
    if root.tag != "score-partwise":
        raise InputError(f"not a MusicXML score (root element <{root.tag}>)")
    return root


def _score_in_archive(archive):
    names = archive.namelist()
    if "META-INF/container.xml" in names:
        for e in ET.fromstring(archive.read("META-INF/container.xml")).iter():
            if e.tag.split("}")[-1] == "rootfile" and e.get("full-path"):
                return e.get("full-path")
    for name in names:
        if name.endswith((".xml", ".musicxml")) and not name.startswith("META"):
            return name
    raise InputError("the .mxl archive holds no score")


def _read_meta(root, path):
    def text(tag):
        return (root.findtext(tag) or "").strip()

    composer = [c for c in root.findall("identification/creator") if c.get("type") == "composer"]
    rights = root.findall("identification/rights")
    return {
        "title": text("movement-title") or text("work/work-title") or path.stem,
        "composer": (composer[-1].text or "").strip() if composer else "",
        "rights": "; ".join((r.text or "").strip() for r in rights),
        "encoder": text("identification/encoding/encoder"),
        "source": text("identification/source"),
        "file": path.name,
    }


class _PartReader:
    """Walks through one <part>, keeping track of time, metre, transposition and open ties."""

    def __init__(self, element, warnings):
        self.element = element
        self.warnings = warnings
        self.part = _Part()
        self.divisions = Fraction(1)
        self.meter = (4, 4)
        self.transpose = (0, 0)  # semitones, staff steps
        self.open_ties = {}  # (midi, end) -> note

    def read(self):
        start = Fraction(0)
        for measure in self.element.findall("measure"):
            start += self._measure(measure, start)
        return self.part

    def _measure(self, measure, start):
        self.now = self.furthest = self.chord_onset = start
        for e in measure:
            if e.tag == "attributes":
                self._attributes(e, measure.get("number"))
            elif e.tag == "backup":
                self.now -= self._duration(e)
            elif e.tag == "forward":
                self._advance(self._duration(e))
            elif e.tag in ("sound", "direction"):
                sound = e if e.tag == "sound" else e.find("sound")
                if sound is not None and sound.get("tempo") and self.part.tempo is None:
                    self.part.tempo = float(sound.get("tempo"))
            elif e.tag == "barline" and e.find("repeat") is not None:
                self.warnings.add("repeat signs are ignored: every measure is played once")
            elif e.tag == "note":
                self._note(e)
        length = self.furthest - start
        if length <= 0:
            length = Fraction(4 * self.meter[0], self.meter[1])
        printed = re.match(r"\d+", measure.get("number") or "")
        bars = self.part.bars
        number = int(printed[0]) if printed else bars[-1].number if bars else 1
        bars.append(Bar(start, length, number, *self.meter))
        return length

    def _duration(self, e):
        return Fraction(e.findtext("duration") or 0) / self.divisions

    def _advance(self, duration):
        self.now += duration
        self.furthest = max(self.furthest, self.now)

    def _attributes(self, e, measure_number):
        if e.find("divisions") is not None:
            self.divisions = Fraction(e.findtext("divisions").strip())
        if e.findtext("key/fifths") is not None:
            fifths = int(e.findtext("key/fifths"))
            if self.part.key is None:
                self.part.key = (fifths, e.findtext("key/mode"))
            elif fifths != self.part.key[0]:
                self.warnings.add(
                    f"key signature changes in measure {measure_number}; "
                    "figures use the first signature"
                )
        if e.findtext("time/beats"):
            beats = sum(int(x) for x in re.findall(r"\d+", e.findtext("time/beats")))
            self.meter = (beats, int(e.findtext("time/beat-type")))
        if e.find("transpose") is not None:
            chromatic = int(e.findtext("transpose/chromatic") or 0)
            octaves = int(e.findtext("transpose/octave-change") or 0)
            steps = int(e.findtext("transpose/diatonic") or round(chromatic * 7 / 12))
            self.transpose = (chromatic + 12 * octaves, steps + 7 * octaves)

    def _note(self, e):
        if e.find("grace") is not None:
            self.warnings.add("grace notes are left out")
            return
        duration = self._duration(e)
        if e.find("cue") is not None:
            self._advance(duration)
            return
        if e.find("chord") is None:
            self.chord_onset = self.now
            self._advance(duration)
        if e.find("pitch") is None or duration <= 0:
            return
        layout = (e.findtext("staff") or "1", e.findtext("voice") or "1", e.findtext("stem") or "")
        note = Note(self.chord_onset, duration, *self._pitch(e.find("pitch")), layout=layout)
        ties = {t.get("type") for t in e.findall("tie")}
        tied_from = self.open_ties.pop((note.midi, note.on), None) if "stop" in ties else None
        if tied_from:
            tied_from.dur += duration
            note = tied_from
        else:
            self.part.notes.append(note)
        if e.find("notations/fermata") is not None:
            note.fermata = True
        if "start" in ties:
            self.open_ties[note.midi, note.end] = note

    def _pitch(self, p):
        """Sounding step, alter and octave."""
        step = STEPS.index(p.findtext("step").strip())
        alter = round(float(p.findtext("alter") or 0))
        octave = int(p.findtext("octave"))
        if self.transpose != (0, 0):
            midi = 12 * (octave + 1) + SEMITONES[step] + alter + self.transpose[0]
            octave, step = divmod(step + 7 * octave + self.transpose[1], 7)
            alter = midi - (12 * (octave + 1) + SEMITONES[step])
        return step, alter, octave


def _align_bars(parts):
    """Parts may leave out trailing time: the longest reading of each measure counts for all."""
    count = max(len(p.bars) for p in parts)
    lengths = [max(p.bars[i].length for p in parts if i < len(p.bars)) for i in range(count)]
    starts = [Fraction(0)]
    for length in lengths:
        starts.append(starts[-1] + length)
    for part in parts:
        old = [b.start for b in part.bars]
        for n in part.notes:
            i = bisect_right(old, n.on) - 1
            n.on += starts[i] - old[i]
        for i, bar in enumerate(part.bars):
            bar.start, bar.length = starts[i], lengths[i]


# --- voices, key and spelling ----------------------------------------------------------------


def _single_lines(lines, warnings):
    """Make every voice one line. Further notes of a chord are kept apart, not dropped."""
    voices, extra = {}, []
    for voice, notes in zip(VOICE_IDS[len(lines)], lines):
        notes.sort(key=lambda n: (n.on, n.midi if voice == "B" else -n.midi))
        line = []
        for n in notes:
            if line and n.on < line[-1].end:
                extra.append(n)
            else:
                line.append(n)
        voices[voice] = line
    for voice in EXTRA_VOICES:
        line, rest = [], []
        for n in sorted(extra, key=lambda n: (n.on, n.midi)):
            (rest if line and n.on < line[-1].end else line).append(n)
        if line:
            voices[voice] = line
        extra = rest
    for voice, line in voices.items():
        for n in line:
            n.voice = voice
    if extra:
        warnings.add(f"{len(extra)} notes of very thick chords could not be shown")
    added = sum(len(voices.get(v, [])) for v in EXTRA_VOICES)
    if added:
        warnings.add(f'{added} chord notes beyond one line per voice are kept as "Added notes"')
    return voices


def _find_tonic(score, printed_mode):
    """A signature allows a major and a minor key: the last bass note decides, then the file."""
    major = (4 * score.fifths) % 7
    tonics = {
        mode: (step, score.key_alter(step))
        for mode, step in (("major", major), ("minor", (major + 5) % 7))
    }
    final = [n for n in score.all_notes() if n.end >= score.end - Fraction(1, 4)]
    final = final or [max(score.all_notes(), key=lambda n: n.end)]
    lowest = min(final, key=lambda n: n.midi)
    by_bass = [m for m, tonic in tonics.items() if tonic == (lowest.step, lowest.alter)]
    if by_bass:
        score.mode = by_bass[0]
    else:
        score.mode = printed_mode if printed_mode in tonics else "major"
    score.tonic = tonics[score.mode]
    if not by_bass:
        score.warnings.append(
            f"the last bass note is {lowest.name}, "
            f"so the key {score.key_name()} is taken from the signature"
        )


def _repair_spelling(score):
    """Rename notes that are spelled against the line.

    Files made from MIDI often write a leading note as the lowered form of its goal: G Gb G for
    G F# G. A note is renamed only where the line proves it, that is, where it lies a semitone below
    a neighbour with the same letter and is foreign to the key. If a file never uses the right name,
    the other notes with that wrong name are corrected too.
    """

    def on_line_of_fifths(step, alter):
        return (0, 2, 4, -1, 1, 3, 5)[step] + 7 * alter

    tonic = on_line_of_fifths(*score.tonic)
    proven = {}  # wrong (step, alter) -> ids of the notes where the line shows it
    for line in score.voices.values():
        for i, n in enumerate(line):
            distance = on_line_of_fifths(n.step, n.alter) - tonic
            if n.alter == score.key_alter(n.step) or not -8 <= distance <= -6:
                continue
            neighbours = line[max(0, i - 1) : i] + line[i + 1 : i + 2]
            if any(x.diatonic == n.diatonic and x.midi == n.midi + 1 for x in neighbours):
                proven.setdefault((n.step, n.alter), set()).add(id(n))

    spelled = {}
    for n in score.all_notes():
        spelled.setdefault((n.step, n.alter), []).append(n)
    renamed = 0
    for (step, alter), ids in proven.items():
        notes = spelled[step, alter]
        below = (step - 1) % 7
        right_name = (below, nearest_alter(SEMITONES[step] + alter, below))
        always_wrong = right_name not in spelled and len(ids) >= 0.25 * len(notes)
        for n in notes:
            if always_wrong or id(n) in ids:
                octave, new_step = divmod(n.diatonic - 1, 7)
                new_alter = n.midi - (12 * (octave + 1) + SEMITONES[new_step])
                if abs(new_alter) <= 2:
                    n.step, n.octave, n.alter = new_step, octave, new_alter
                    renamed += 1
    if renamed:
        score.warnings.append(
            f"{renamed} notes were renamed to fit the key (such as Gb to F# in C minor); "
            "the sounding pitch is unchanged"
        )
