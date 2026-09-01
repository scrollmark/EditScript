"""EditScript CLI: parse, ingest, peek, diff, apply, and render."""

from __future__ import annotations

import argparse
import json
import sys
from fractions import Fraction
from pathlib import Path

from editscript.ast import Script, Selector, script_to_json
from editscript.captions import cues_from_index, write_srt
from editscript.diff import diff_scripts
from editscript.errors import EditError
from editscript.format import format_oe
from editscript.ingest import ingest
from editscript.lower import lower
from editscript.parse import parse_oe
from editscript.peek import apply_peek_cli_clock, peek
from editscript.project import journal_to_jsonable, load_project, resolve_baseline, save_project
from editscript.render import render


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args)
    except EditError as err:
        print(json.dumps(err.to_dict()), file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oe")
    sub = parser.add_subparsers(dest="command", required=True)

    parse_cmd = sub.add_parser("parse")
    parse_cmd.add_argument("file", type=Path)

    apply_cmd = sub.add_parser("apply")
    apply_cmd.add_argument("file", type=Path)
    apply_cmd.add_argument("--project", type=Path, required=True)
    apply_cmd.add_argument("--dry-run", action="store_true")

    peek_cmd = sub.add_parser("peek")
    peek_cmd.add_argument("selector")
    peek_cmd.add_argument("--project", type=Path, required=True)
    peek_cmd.add_argument("--out", type=Path, default=None)

    ingest_cmd = sub.add_parser("ingest")
    ingest_cmd.add_argument("media", type=Path)
    ingest_cmd.add_argument("--project", type=Path, required=True)
    ingest_cmd.add_argument("--transcript", type=Path, default=None)

    render_cmd = sub.add_parser("render")
    render_cmd.add_argument("--project", type=Path, required=True)
    render_cmd.add_argument("-o", type=Path, required=True, dest="output")

    diff_cmd = sub.add_parser("diff")
    diff_cmd.add_argument("ours", type=Path)
    diff_cmd.add_argument("theirs", nargs="?", type=Path, default=None)
    diff_cmd.add_argument("--project", type=Path, required=True)
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    command = args.command
    if command == "parse":
        return _cmd_parse(args.file)
    if command == "apply":
        return _cmd_apply(args.file, args.project, args.dry_run)
    if command == "ingest":
        return _cmd_ingest(args.project, args.media, args.transcript)
    if command == "peek":
        return _cmd_peek(args.selector, args.project, args.out)
    if command == "render":
        return _cmd_render(args.project, args.output)
    if command == "diff":
        return _cmd_diff(args.ours, args.theirs, args.project)
    raise EditError("PARSE", f"unknown command: {command}")


def _cmd_parse(path: Path) -> int:
    script = parse_oe(_read_text(path))
    print(json.dumps(script_to_json(script), indent=2))
    return 0


def _cmd_ingest(project_dir: Path, media: Path, transcript: Path | None) -> int:
    ingest(project_dir, media, transcript)
    return 0


def _cmd_peek(selector_text: str, project_dir: Path, out: Path | None) -> int:
    project = load_project(project_dir)
    selector = _selector_from_cli(selector_text, project.timeline.fps)
    dest = out if out is not None else project_dir / "reviews"
    peek(project, selector, dest)
    return 0


def _selector_from_cli(text: str, fps: Fraction) -> Selector:
    script = parse_oe(f"/peek {text}", fps=fps)
    if not script.ops or script.ops[0].selector is None:
        raise EditError("PARSE", "peek requires a selector")
    return apply_peek_cli_clock(script.ops[0].selector)


def _cmd_render(project_dir: Path, out: Path) -> int:
    warning = render(project_dir, out)
    if warning is not None:
        print(json.dumps(warning), file=sys.stderr)
    return 0


def _cmd_diff(ours_path: Path, theirs_path: Path | None, project_dir: Path) -> int:
    project = load_project(project_dir)
    ours = parse_oe(_read_text(ours_path), fps=project.timeline.fps)
    theirs: Script | None
    if theirs_path is None:
        theirs = None
    else:
        theirs = parse_oe(_read_text(theirs_path), fps=project.timeline.fps)
    payload = diff_scripts(project, ours, theirs)
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_apply(path: Path, project_dir: Path, dry_run: bool) -> int:
    project = load_project(project_dir)
    baseline = resolve_baseline(project, persist=not dry_run)
    script = parse_oe(_read_text(path), fps=baseline.fps)
    timeline, journal = lower(script, baseline, project.index)
    printable = journal_to_jsonable(journal)
    print(json.dumps(printable, indent=2))
    if dry_run:
        return 0
    if any(step.get("op") == "caption" for step in journal):
        write_srt(cues_from_index(project.index, timeline), project_dir / "captions.srt")
    project.timeline = timeline
    project.journal = [printable]
    project.script = format_oe(script)
    save_project(project)
    return 0


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EditError("PARSE", f"cannot read {path}: {exc}") from exc


if __name__ == "__main__":
    raise SystemExit(main())
