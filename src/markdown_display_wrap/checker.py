"""Check physical LF lines belonging to Markdown prose."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from itertools import accumulate
from typing import Literal

from marko import Markdown
from marko.block import Document, List, ListItem, Paragraph
from marko.element import Element
from marko.inline import AutoLink, Image, Link

from .width import UnsupportedCharacter, display_width

Span = tuple[int, int]
_FRONT_MATTER_END = re.compile(r"^(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.MULTILINE)
_KOREAN_PARTICLES = frozenset(
  [
    "가",
    "과",
    "까지",
    "께",
    "께서",
    "나",
    "는",
    "대로",
    "도",
    "라고",
    "라도",
    "랑",
    "로",
    "로부터",
    "로서",
    "로써",
    "를",
    "마다",
    "마저",
    "만",
    "만큼",
    "밖에",
    "보다",
    "부터",
    "에",
    "에게",
    "에게서",
    "에서",
    "에서부터",
    "와",
    "으로",
    "으로부터",
    "으로서",
    "으로써",
    "은",
    "을",
    "의",
    "이",
    "이나",
    "이라고",
    "이라도",
    "이랑",
    "조차",
    "처럼",
    "하고",
    "한테",
    "한테서",
  ]
)


class _UrlOverflow(Enum):
  ISOLATED = "isolated URL"
  ATTACHED_PARTICLE = "URL link with attached Korean particle"


@dataclass(frozen=True)
class _UrlAtom:
  destination: Span
  is_link: bool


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
  severity: Literal["error", "warning"] = "error"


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


def _paragraphs(
  block: Element, indent: int = 0
) -> Iterator[tuple[Paragraph, int]]:
  if isinstance(block, Paragraph):
    yield block, indent
  elif isinstance(block, (Document, List, ListItem)):
    if isinstance(block, ListItem):
      # Marko stores the spaces required after the marker's first line.
      indent += len(block._second_prefix)
    for child in block.children:
      yield from _paragraphs(child, indent)


def _skip_front_matter(source: str) -> tuple[str, int]:
  first, lf, _ = source.partition("\n")
  if lf and first.rstrip(" \t") == "---":
    closing = _FRONT_MATTER_END.search(source, len(first) + 1)
    if closing is not None:
      end = closing.end()
      return source[end:], source.count("\n", 0, end)
  return source, 0


def _url_atoms(paragraph: Paragraph) -> dict[Span, _UrlAtom]:
  """Map recognized HTTP(S) inline spans to their destinations and kind."""
  atoms: dict[Span, _UrlAtom] = {}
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
      atoms[span] = _UrlAtom(destination, is_link=isinstance(node, Link))
  return atoms


def _url_overflow(
  line: str,
  start: int,
  prefix: int,
  atoms: dict[Span, _UrlAtom],
  config: Config,
) -> _UrlOverflow | None:
  if not atoms:
    return None
  leading = len(line) - len(line[prefix:].lstrip(" \t"))
  end = len(line.rstrip(" \t"))
  atom = atoms.get((start + leading, start + end))
  kind = _UrlOverflow.ISOLATED
  if atom is None:
    _, closing, particle = line[leading:end].rpartition(")")
    if (
      not closing
      or unicodedata.normalize("NFC", particle) not in _KOREAN_PARTICLES
    ):
      return None
    atom = atoms.get((start + leading, start + end - len(particle)))
    if atom is None or not atom.is_link:
      return None
    kind = _UrlOverflow.ATTACHED_PARTICLE
  url_start, url_end = atom.destination
  # Padding alone cannot cause the overflow. The label, title, and attached
  # particle must fit once the URL destination is removed.
  if (
    config._measure(line[:end]) > config.width
    and config._measure(line[: url_start - start] + line[url_end - start :])
    <= config.width
  ):
    return kind
  return None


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
  for paragraph, _ in _paragraphs(parsed.document):
    start, _ = _paragraph_span(paragraph, parsed.source)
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
      line_start = parsed.line_starts[index]
      url_overflow = _url_overflow(
        line, line_start, max(0, start - line_start), atoms, config
      )
      if url_overflow is _UrlOverflow.ISOLATED and not config.strict:
        continue
      detail = f" ({url_overflow.value})" if url_overflow else ""
      warning = (
        url_overflow is _UrlOverflow.ATTACHED_PARTICLE and not config.strict
      )
      diagnostics.append(
        Diagnostic(
          line_number,
          1,
          "MDW006" if url_overflow else "MDW001",
          f"display width {width} exceeds {config.width}{detail}",
          width,
          config.width,
          severity="warning" if warning else "error",
        )
      )
  return tuple(diagnostics)


def check(
  text: str, *, config: Config = _DEFAULT_CONFIG
) -> tuple[Diagnostic, ...]:
  """Return diagnostics for UTF-8-decoded Markdown with LF line endings."""
  return _check_document(_parse(text), config)
