"""Command-line entry point for the Markdown display-width checker."""

from __future__ import annotations

import argparse
import sys
import unicodedata
from importlib.metadata import version
from pathlib import Path

from .checker import Config, check


def _positive_int(value: str) -> int:
  number = int(value)
  if number <= 0:
    raise argparse.ArgumentTypeError("expected a positive integer")
  return number


def _read(path: str) -> str:
  if path == "-":
    data = sys.stdin.buffer.read()
  else:
    file = Path(path)
    if file.is_symlink() or not file.is_file():
      raise ValueError("expected a regular file")
    data = file.read_bytes()
  return data.decode("utf-8")


def main(argv: list[str] | None = None) -> int:
  parser = argparse.ArgumentParser(prog="markdown-display-wrap")
  parser.add_argument(
    "--version",
    action="version",
    version=(
      f"%(prog)s {version('markdown-display-wrap')} "
      f"(EAW, Unicode {unicodedata.unidata_version})"
    ),
  )
  commands = parser.add_subparsers(dest="command", required=True)
  command = commands.add_parser("check", help="check top-level LF paragraphs")
  command.add_argument(
    "paths", nargs="+", help="Markdown files or - for stdin"
  )
  command.add_argument("--width", type=_positive_int, default=80)
  command.add_argument("--tab-width", type=_positive_int, default=4)
  command.add_argument(
    "--ambiguous-width", type=int, choices=(1, 2), default=1
  )
  command.add_argument(
    "--strict", action="store_true", help="report isolated URL overflow"
  )
  command.add_argument("--stdin-filename", default="<stdin>")
  args = parser.parse_args(argv)

  config = Config(
    width=args.width,
    tab_width=args.tab_width,
    ambiguous_width=args.ambiguous_width,
    strict=args.strict,
  )
  status = 0
  for path in sorted(set(args.paths)):
    name = args.stdin_filename if path == "-" else path
    try:
      diagnostics = check(_read(path), config=config)
    except (OSError, ValueError) as error:
      print(f"{name}: {error}", file=sys.stderr)
      status = 2
      continue
    for diagnostic in diagnostics:
      print(
        f"{name}:{diagnostic.line}:{diagnostic.column}: "
        f"{diagnostic.code} {diagnostic.message}"
      )
    if diagnostics:
      status = max(status, 1)
  return status
