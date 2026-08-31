"""EditScript CLI: parse, apply, and later peek/ingest/render."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from editscript.ast import script_to_json
from editscript.errors import EditError
from editscript.format import format_oe
from editscript.lower import lower
from editscript.parse import parse_oe
from editscript.project import journal_to_jsonable, load_project, save_project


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

    sub.add_parser("peek")
    sub.add_parser("ingest")
    sub.add_parser("render")
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    command = args.command
    if command == "parse":
        return _cmd_parse(args.file)
    if command == "apply":
        return _cmd_apply(args.file, args.project, args.dry_run)
    if command in {"peek", "ingest", "render"}:
        raise EditError("NOT_READY", f"{command} is not implemented")
    raise EditError("PARSE", f"unknown command: {command}")


def _cmd_parse(path: Path) -> int:
    script = parse_oe(_read_text(path))
    print(json.dumps(script_to_json(script), indent=2))
    return 0


def _cmd_apply(path: Path, project_dir: Path, dry_run: bool) -> int:
    project = load_project(project_dir)
    script = parse_oe(_read_text(path), fps=project.timeline.fps)
    timeline, journal = lower(script, project.timeline, project.index)
    printable = journal_to_jsonable(journal)
    print(json.dumps(printable, indent=2))
    if dry_run:
        return 0
    project.timeline = timeline
    project.journal.append(printable)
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
