"""Command line: MusicXML in, animated partimento page out."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .musicxml import InputError
from .pipeline import Options, make_page

MARKER = b"data-generator="


def parse_arguments(arguments=None):
    parser = argparse.ArgumentParser(
        prog="partimento-synth",
        description="Turns a MusicXML score into an animated, playable partimento page.",
    )
    add = parser.add_argument
    add("score", type=Path, help="a .musicxml, .xml or .mxl file")
    add("-o", "--out", type=Path, help="the HTML file to write (default: next to the score)")
    add("--title", help="heading of the page")
    add("--subtitle", help="line below the heading")
    add("--full", dest="full_name", help='name of the complete version, e.g. "Bach’s fugue"')
    add("--credit", help="source or licence line for the page")
    add(
        "--density",
        choices=["half", "beat", "bar"],
        help="how often a figure may be set (default: half beat, in chorales every beat)",
    )
    add("--voices", type=int, metavar="N", help="rebuild N voices when the file divides them badly")
    add("--subject-notes", type=int, metavar="N", help="length of the subject, if it is misjudged")
    add("--tempo", type=int, help="beats per minute")
    add("--edits", type=Path, help="JSON file with corrections, see the README")
    add("--force", action="store_true", help="overwrite a file that this program did not write")
    add("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(arguments)


def main(arguments=None):
    args = parse_arguments(arguments)
    out = args.out or args.score.with_suffix(".partimento.html")
    if out.exists() and not args.force and MARKER not in out.read_bytes()[:400]:
        sys.exit(f"{out} was not made by this program; choose another name or use --force")
    options = Options(
        title=args.title,
        subtitle=args.subtitle,
        full_name=args.full_name,
        credit=args.credit,
        density=args.density,
        voices=args.voices,
        subject_notes=args.subject_notes,
        tempo=args.tempo,
    )
    try:
        if args.edits:
            options.edits = json.loads(args.edits.read_text(encoding="utf8"))
        score, analysis, data = make_page(args.score, out, options)
    except (InputError, OSError) as e:
        sys.exit(f"cannot read {args.score}: {e}")
    except json.JSONDecodeError as e:
        sys.exit(f"cannot read {args.edits}: {e}")
    out.with_suffix(".json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8"
    )
    review = out.with_suffix(".review.md")
    review.write_text(review_file(out.name, analysis), encoding="utf8")
    print(report(score, analysis))
    print(f"wrote {out} and {review.name}")


def review_file(name, analysis):
    lines = [f"- {d.text}{f' [{d.code}]' if d.code else ''}\n" for d in analysis.review]
    return (
        f"# Places to review: {name}\n\n"
        "Most important first. A code in brackets can be used under "
        f'"add_entries" in an edits file.\n\n{"".join(lines)}'
    )


def report(score, analysis):
    lines = [
        f"{score.key_name()}, {len(score.main)} voices ({score.meta['voicing']}), "
        f"{len(score.bars)} bars"
    ]
    if analysis.kind == "chorale":
        lines.append(f"chorale: {len(analysis.entries)} phrases, cut at the fermatas")
    if analysis.subject:
        s = analysis.subject
        lines.append(
            f"subject: {len(s.notes)} notes in the {s.voice} voice ({s.ended_by}); "
            f"{len(analysis.entries)} entries"
        )
    figures = sum(bool(f.signs) for f in analysis.figures)
    lines.append(
        f"{figures} figures, {len(analysis.events)} events, {len(analysis.sections)} sections, "
        f"{len(analysis.review)} places to review"
    )
    return "\n".join(lines + [f"note: {w}" for w in score.warnings + analysis.messages])
