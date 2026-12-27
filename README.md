# partimento-synth

**Turn a MusicXML score into an animated, playable partimento.**

You give it a fugue or a chorale. It writes one HTML page that plays the piece as an 18th-century musician might have reduced it: a figured bass with the subject entries above it, chord symbols, Roman numerals, and the names of the patterns as they go by.

![The E major fugue, with a stepwise Romanesca marked as it plays](docs/demo.gif)

- **By rule.** No language model, no training data, no network connection. The same score always gives the same page.
- **Self-contained.** One HTML file with notation, piano roll, sound and MIDI export. It works offline and can be sent by e-mail.
- **Honest.** Every page comes with a list of the places where the rules were unsure.

## Quick start

Python 3.10 or newer.

```bash
git clone https://github.com/lest161c/partimento-synth
cd partimento-synth
pip install .

partimento-synth examples/bwv878-fugue.musicxml -o fugue.html --title "Fugue in E major"
```

Open `fugue.html` in a browser and press <kbd>Space</kbd>.

## What it finds

| | |
|---|---|
| **Partimento** | the lowest active voice, with figures: suspensions, 9-8, 5/4-3, alterations |
| **Fugue** | subject, real or tonal answer, countersubjects, strettos; entries that are varied, halved, doubled or inverted; episodes and coda |
| **Chorale** | phrases by their fermatas, repeated lines, the cadence of every phrase |
| **Chord symbols** | `G/E`-style slash chords, `F♯m7♭5`, `G7sus4` |
| **Roman numerals** | `I64`, `V65/V`, `vii°7`, `N6`, in the local key, with modulations |
| **Bass motions** | Romanesca (leaping and stepwise), circle of fifths, Monte principale, rising fifths, falling thirds, 7-6 and 5-6 sequences, parallel sixths, Rule of the Octave, lament bass |
| **Galant schemata** | Fonte, Monte, Prinner, Do-Re-Mi, Meyer, Sol-Fa-Mi, Quiescenza |
| **Cadences** | cadenza semplice, composta and doppia; deceptive, Phrygian and half cadences; clausulae in chorales |

## How well does it work?

| Test | Result |
|---|---|
| Chords and keys against expert analyses of 8 Bach chorales that were not used for tuning | root 94%, root and inversion 91%, local key 80%, all three 72% |
| Figures against a hand-edited analysis of the E major fugue | 230 of 264 identical |
| Subject entries in the same fugue | 26 of 28 found, 1 extra |
| All 48 fugues of the Well-Tempered Clavier | every one gives a page; 160 of 166 voices have their first entry recognised |

The figures and entries were tuned on that E major fugue, so expect somewhat less elsewhere. The schemata have been tested on miniatures and spot-checked in Bach, but not measured against an expert's list. They show where a pattern *is*, not what the composer had in mind.

It works best on fugues, chorales and other strict counterpoint for up to six voices, from files with one part per voice. Keyboard scores are divided into voices automatically, with some mistakes. Grace notes and repeat signs are ignored.

## Options

| Option | |
|---|---|
| `--title`, `--subtitle`, `--credit` | texts on the page |
| `--density half\|beat\|bar` | how often a figure may be set |
| `--voices N` | rebuild N voices when the file divides them badly |
| `--subject-notes N` | length of the subject, if it is misjudged |
| `--tempo N` | beats per minute |
| `--edits FILE` | your corrections |

### Correcting a page

Next to the page you get `….review.md` with the doubtful places and `….json` with all data. Put corrections in a file of your own:

```json
{
  "drop_entries": ["S245"],
  "add_entries": ["A222"],
  "figures": {"28": "7", "96": "6/5"},
  "drop_events": ["Episode"]
}
```

Entries are named by voice and starting time, figures by time, both in quarter notes from the beginning as in the JSON file. The figure `"-"` stands for a plain triad.

## How it works

```
MusicXML ─► voices ─► bass and figures ─► chords and keys ─► schemata ─┐
                └───► subject and entries ─► events and sections ◄─────┘
                                                     │
                            notation (verovio) + template ─► one HTML page
```

| Module | |
|---|---|
| `musicxml.py`, `voices.py` | reading, key, spelling; voice separation after Chew and Wu |
| `figures.py` | bass line and figured bass |
| `harmony.py` | chords and local keys by Viterbi search; symbols and numerals |
| `schemata.py`, `cadences.py` | the patterns, written as tables of scale steps |
| `subject.py`, `chorale.py` | entries of a fugue, phrases of a chorale |
| `events.py`, `sections.py`, `wording.py` | what is said, and where |
| `engrave.py`, `drawing.py`, `page.py`, `template.html` | notation and page |
| `pipeline.py`, `cli.py` | the steps in order, and the command line |

**Adding a schema** often takes one entry in `MOTIONS` in `schemata.py`:

```python
Motion("Romanesca", "The bass falls a fourth and rises a step, …", steps=(-3, 1), stages=4)
```

## Development

```bash
pip install -e ".[test,browser]"
playwright install chromium
pytest
ruff check . && ruff format --check .
```

Each schema has a test with a miniature of a few bars, written as text. That is the easiest place to start for a new one.

## Sources

- Giorgio Sanguinetti, *The Art of Partimento* (2012); Robert Gjerdingen, *Music in the Galant Style* (2007)
- Elaine Chew and Xiaodan Wu, "Separating Voices in Polyphonic Music: A Contig Mapping Approach" (2004)
- Notation by [Verovio](https://www.verovio.org/)
- Accuracy was measured with the chorale analyses in the [music21](https://github.com/cuthbertLab/music21) corpus and the fugues of the [Multitrack Contrapuntal Music Archive](https://gitlab.com/skalo/mcma). Neither is included here.

## Licence

The program is under the [MIT licence](LICENSE). The example score, its page and the pictures derive from a Mutopia edition and are under CC BY-SA 3.0, see [examples](examples/README.md). Pages that you make are subject to the licence of the score you use.
