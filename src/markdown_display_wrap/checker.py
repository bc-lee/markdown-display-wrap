"""Check physical LF lines belonging to top-level Markdown paragraphs."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from itertools import accumulate

from marko import Markdown
from marko.block import Document, Paragraph
from marko.inline import AutoLink, Image, Link

from .width import UnsupportedCharacter, display_width

Span = tuple[int, int]
_FRONT_MATTER_END = re.compile(r"^(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.MULTILINE)


@dataclass(frozen=True)
class Config:
  width: int = 80
  tab_width: int = 4
  ambiguous_width: int = 1
  strict: bool = False

  def __post_init__(self) -> None:
    if self.width < 1 or self.tab_width < 1:
      raise ValueError("width and tab width must be positive")
    if self.ambiguous_width not in (1, 2):
      raise ValueError("ambiguous width must be 1 or 2")

  def _measure(self, text: str) -> int:
    return display_width(
      text, tab_width=self.tab_width, ambiguous_width=self.ambiguous_width
    )


_DEFAULT_CONFIG = Config()


@dataclass(frozen=True)
class Diagnostic:
  line: int
  column: int
  code: str
  message: str
  width: int | None
  limit: int


@dataclass(frozen=True)
class _ParsedMarkdown:
  source: str
  first_line_offset: int
  lines: list[str]
  line_starts: list[int]
  markdown: Markdown
  document: Document

  def paragraph_lines(self, paragraph: Paragraph) -> range:
    start, end = _paragraph_span(paragraph, self.source)
    first = bisect_right(self.line_starts, start) - 1
    stop = bisect_left(self.line_starts, end)
    return range(first, stop)


def _skip_front_matter(source: str) -> tuple[str, int]:
  first, lf, _ = source.partition("\n")
  if lf and first.rstrip(" \t") == "---":
    closing = _FRONT_MATTER_END.search(source, len(first) + 1)
    if closing is not None:
      end = closing.end()
      return source[end:], source.count("\n", 0, end)
  return source, 0


def _url_atoms(paragraph: Paragraph) -> dict[Span, Span]:
  """Map recognized HTTP(S) inline spans to their destination spans."""
  atoms: dict[Span, Span] = {}
  for node in paragraph.children:
    if isinstance(node, AutoLink):
      destination = node.source_span
    elif isinstance(node, (Image, Link)):
      destination = node.dest_span
    else:
      continue
    span = node.source_span
    if (
      span is not None
      and destination is not None
      and span[0] <= destination[0] < destination[1] <= span[1]
      and node.dest.lower().startswith(("https://", "http://"))
    ):
      atoms[span] = destination
  return atoms


def _isolated_url_overflow(
  line: str, start: int, atoms: dict[Span, Span], config: Config
) -> bool:
  leading = len(line) - len(line.lstrip(" \t"))
  end = len(line.rstrip(" \t"))
  destination = atoms.get((start + leading, start + end))
  if destination is None:
    return False
  url_start, url_end = destination
  # The protected atom must already exceed the limit without trailing padding.
  # An independently overlong label or title still counts as a violation.
  return (
    config._measure(line[:end]) > config.width
    and config._measure(line[: url_start - start] + line[url_end - start :])
    <= config.width
  )


def _parse(text: str) -> _ParsedMarkdown:
  if "\r" in text:
    raise ValueError("expected LF line endings")
  source, first_line_offset = _skip_front_matter(text.removeprefix("\ufeff"))
  lines = source.split("\n")
  line_starts = list(accumulate((len(line) + 1 for line in lines), initial=0))
  markdown = Markdown(extensions=["gfm", "footnote"])
  return _ParsedMarkdown(
    source,
    first_line_offset,
    lines,
    line_starts,
    markdown,
    markdown.parse(source),
  )


def _paragraph_span(paragraph: Paragraph, source: str) -> Span:
  span = paragraph.source_span
  if span is None or not 0 <= span[0] < span[1] <= len(source):
    raise ValueError("Marko paragraph has no usable source span")
  return span


def _check_document(
  parsed: _ParsedMarkdown, config: Config
) -> tuple[Diagnostic, ...]:
  diagnostics: list[Diagnostic] = []
  for paragraph in parsed.document.children:
    if not isinstance(paragraph, Paragraph):
      continue
    atoms = _url_atoms(paragraph)
    for index in parsed.paragraph_lines(paragraph):
      line = parsed.lines[index]
      line_number = parsed.first_line_offset + index + 1
      try:
        width = config._measure(line)
      except UnsupportedCharacter as error:
        diagnostics.append(
          Diagnostic(
            line_number,
            max(1, line.find(error.character) + 1),
            "MDW005",
            str(error),
            None,
            config.width,
          )
        )
        continue
      if width <= config.width:
        continue
      isolated_url = _isolated_url_overflow(
        line, parsed.line_starts[index], atoms, config
      )
      if isolated_url and not config.strict:
        continue
      detail = " (isolated URL)" if isolated_url else ""
      diagnostics.append(
        Diagnostic(
          line_number,
          1,
          "MDW006" if isolated_url else "MDW001",
          f"display width {width} exceeds {config.width}{detail}",
          width,
          config.width,
        )
      )
  return tuple(diagnostics)


def check(
  text: str, *, config: Config = _DEFAULT_CONFIG
) -> tuple[Diagnostic, ...]:
  """Return diagnostics for UTF-8-decoded Markdown with LF line endings."""
  return _check_document(_parse(text), config)
