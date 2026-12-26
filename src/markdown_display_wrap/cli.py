"""Command-line entry point for checking and reflowing Markdown."""

from __future__ import annotations

import argparse
import os
import stat
import sys
import tempfile
import unicodedata
from difflib import unified_diff
from importlib.metadata import version
from pathlib import Path

from .checker import Config, Diagnostic, check
from .formatter import format_text


def _positive_int(value: str) -> int:
  number = int(value)
  if number <= 0:
    raise argparse.ArgumentTypeError("expected a positive integer")
  return number


def _read(path: str) -> tuple[str, os.stat_result | None]:
  if path == "-":
    return sys.stdin.buffer.read().decode("utf-8"), None
  file = Path(path)
  info = file.stat(follow_symlinks=False)
  if not stat.S_ISREG(info.st_mode):
    raise ValueError("expected a regular file")
  return file.read_bytes().decode("utf-8"), info


def _file_version(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
  return (
    info.st_dev,
    info.st_ino,
    info.st_mode,
    info.st_size,
    info.st_mtime_ns,
    info.st_ctime_ns,
  )


def _replace_file(path: Path, text: str, original: os.stat_result) -> None:
  temporary: Path | None = None
  try:
    with tempfile.NamedTemporaryFile(
      prefix=".markdown-display-wrap-", dir=path.parent, delete=False
    ) as stream:
      temporary = Path(stream.name)
      stream.write(text.encode("utf-8"))
    temporary.chmod(stat.S_IMODE(original.st_mode))
    if _file_version(path.stat(follow_symlinks=False)) != _file_version(
      original
    ):
      raise ValueError("file changed while being formatted")
    os.replace(temporary, path)
    temporary = None
  finally:
    if temporary is not None:
      temporary.unlink(missing_ok=True)


def _diff_lines(text: str) -> list[str]:
  *lines, last = text.split("\n")
  return [line + "\n" for line in lines] + ([last] if last else [])


def _print_diff(original: str, candidate: str, name: str) -> None:
  for line in unified_diff(
    _diff_lines(original), _diff_lines(candidate), name, name
  ):
    sys.stdout.write(line)
    if not line.endswith("\n"):
      sys.stdout.write("\n\\ No newline at end of file\n")


def _report(diagnostic: Diagnostic, name: str, *, fix: bool) -> None:
  severity = "warning " if diagnostic.severity == "warning" else ""
  print(
    f"{name}:{diagnostic.line}:{diagnostic.column}: "
    f"{severity}{diagnostic.code} {diagnostic.message}",
    file=sys.stderr if fix else sys.stdout,
  )


def _add_common_arguments(command: argparse.ArgumentParser) -> None:
  command.add_argument(
    "paths", nargs="+", help="Markdown files or - for stdin"
  )
  command.add_argument("--width", type=_positive_int, default=80)
  command.add_argument("--tab-width", type=_positive_int, default=4)
  command.add_argument(
    "--ambiguous-width", type=int, choices=(1, 2), default=1
  )
  command.add_argument(
    "--strict",
    action="store_true",
    help="treat URL overflow exceptions as errors",
  )
  command.add_argument("--stdin-filename", default="<stdin>")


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
  _add_common_arguments(
    commands.add_parser("check", help="check prose in paragraphs and lists")
  )
  fix = commands.add_parser(
    "fix", help="reflow overlong prose in paragraphs and lists"
  )
  _add_common_arguments(fix)
  fix.add_argument(
    "--diff", action="store_true", help="show changes without writing files"
  )
  args = parser.parse_args(argv)

  config = Config(
    width=args.width,
    tab_width=args.tab_width,
    ambiguous_width=args.ambiguous_width,
    strict=args.strict,
  )
  status = 0
  is_fix = args.command == "fix"
  show_diff = is_fix and args.diff
  for path in sorted(set(args.paths)):
    name = args.stdin_filename if path == "-" else path
    try:
      original, info = _read(path)
      if is_fix:
        result = format_text(original, config=config)
        diagnostics = result.diagnostics
        if show_diff:
          if result.changed:
            _print_diff(original, result.text, name)
            status = max(status, 1)
        elif info is None:
          sys.stdout.buffer.write(result.text.encode("utf-8"))
        elif result.changed:
          _replace_file(Path(path), result.text, info)
      else:
        diagnostics = check(original, config=config)
    except (OSError, ValueError) as error:
      print(f"{name}: {error}", file=sys.stderr)
      status = 2
      continue
    for diagnostic in diagnostics:
      _report(diagnostic, name, fix=is_fix)
    if any(diagnostic.severity == "error" for diagnostic in diagnostics):
      status = max(status, 1)
  return status
