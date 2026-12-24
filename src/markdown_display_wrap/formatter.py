"""Reflow Markdown at verified space and softbreak boundaries."""

from __future__ import annotations

import unicodedata
from bisect import bisect_left
from copy import copy
from dataclasses import dataclass, replace

from marko.block import Paragraph
from marko.element import Element
from marko.inline import LineBreak, RawText

from .checker import (
  _DEFAULT_CONFIG,
  Config,
  Diagnostic,
  Span,
  _check_document,
  _paragraph_span,
  _parse,
  _ParsedMarkdown,
)
from .width import UnsupportedCharacter

_CJK_NAME_PREFIXES = ("CJK", "HIRAGANA", "KATAKANA", "BOPOMOFO")
_CLOSING_PUNCTUATION = frozenset(",.:;!?…、。，．：；！？")


@dataclass(frozen=True)
class FormatResult:
  text: str
  diagnostics: tuple[Diagnostic, ...]
  changed: bool
  validated: bool


def _can_break(source: str, offset: int, start: int, end: int) -> bool:
  if not start < offset < end - 1:
    return False
  left, right = source[offset - 1], source[offset + 1]
  if left.isspace() or right.isspace():
    return False
  left_category = unicodedata.category(left)
  right_category = unicodedata.category(right)
  if (
    left_category.startswith("M")
    or right_category.startswith("M")
    or "Cf" in (left_category, right_category)
    or left_category in {"Ps", "Pi"}
    or right_category in {"Pe", "Pf"}
    or right in _CLOSING_PUNCTUATION
  ):
    return False
  if source[offset] == "\n":
    # A source newline can already be used to wrap unspaced CJK text.
    return not all(
      unicodedata.name(character, "").startswith(_CJK_NAME_PREFIXES)
      for character in (left, right)
    )
  return True


def _breakpoints(
  source: str, paragraph: Paragraph, start: int, end: int
) -> set[int]:
  points: set[int] = set()
  previous = start
  for child in paragraph.children:
    span = child.source_span
    if span is None or not previous <= span[0] < span[1] <= end:
      return set()
    left, right = span
    previous = right
    original = source[left:right]
    if (
      isinstance(child, RawText)
      and child.children == original
      and "\n" not in original
    ):
      points.update(
        offset
        for offset in range(left, right)
        if source[offset] == " " and _can_break(source, offset, start, end)
      )
    elif isinstance(child, LineBreak) and child.soft and original == "\n":
      if _can_break(source, left, start, end):
        points.add(left)
    elif "\n" in original and not isinstance(child, LineBreak):
      # A protected inline spanning multiple physical lines is left intact.
      return set()
  return points


def _plan_paragraph(
  source: str, paragraph: Paragraph, config: Config
) -> dict[int, str]:
  start, end = _paragraph_span(paragraph, source)
  if "\t" in source[start:end]:
    return {}
  points = _breakpoints(source, paragraph, start, end)
  if not points:
    return {}

  edits: dict[int, str] = {}
  line_width = 0
  atom_start = start
  separator: int | None = None
  for offset in range(start, end + 1):
    if offset != end and offset not in points and source[offset] != "\n":
      continue
    atom_width = config._measure(source[atom_start:offset])
    if separator is None:
      line_width = atom_width
    else:
      combined = line_width + 1 + atom_width
      if combined <= config.width:
        line_width = combined
        replacement = " "
      else:
        line_width = atom_width
        replacement = "\n"
      if source[separator] != replacement:
        edits[separator] = replacement
    separator = offset if offset in points else None
    atom_start = offset + 1
  return edits


@dataclass(frozen=True)
class _SemanticView:
  blocks: tuple[tuple[type[Element], Span | None], ...]
  protected_inlines: tuple[tuple[type[Element], Span | None], ...]
  references: dict[str, tuple[str, str]]
  html: str


def _semantic_view(
  parsed: _ParsedMarkdown, offsets: list[int]
) -> _SemanticView | None:
  """Treat only edited prose spaces and softbreaks as equivalent."""
  document = copy(parsed.document)
  children = list(parsed.document.children)
  document.children = children
  blocks: list[tuple[type[Element], Span | None]] = []
  protected_inlines: list[tuple[type[Element], Span | None]] = []
  covered: set[int] = set()
  for index, block in enumerate(parsed.document.children):
    blocks.append((type(block), block.source_span))
    if not isinstance(block, Paragraph):
      continue
    paragraph = copy(block)
    inlines = list(block.children)
    paragraph.children = inlines
    children[index] = paragraph
    for child_index, child in enumerate(block.children):
      span = child.source_span
      if span is None:
        protected_inlines.append((type(child), span))
        continue
      start, end = span
      first = bisect_left(offsets, start)
      stop = bisect_left(offsets, end)
      if isinstance(child, RawText):
        if first != stop and (
          child.children != parsed.source[start:end]
          or any(
            parsed.source[offset] != " " for offset in offsets[first:stop]
          )
        ):
          return None
      elif first == stop:
        protected_inlines.append((type(child), span))
      elif (
        isinstance(child, LineBreak)
        and child.soft
        and end == start + 1
        and parsed.source[start:end] == "\n"
      ):
        inlines[child_index] = RawText(" ")
      else:
        return None
      covered.update(offsets[first:stop])
  if len(covered) != len(offsets):
    return None
  return _SemanticView(
    tuple(blocks),
    tuple(protected_inlines),
    document.link_ref_defs,
    parsed.markdown.render(document),
  )


def _remaining(diagnostics: tuple[Diagnostic, ...]) -> tuple[Diagnostic, ...]:
  return tuple(
    replace(
      diagnostic,
      code="MDW003",
      message=f"{diagnostic.message}; no safe wrap within the limit",
    )
    if diagnostic.code == "MDW001"
    else diagnostic
    for diagnostic in diagnostics
  )


def format_text(
  text: str, *, config: Config = _DEFAULT_CONFIG
) -> FormatResult:
  """Reflow overlong top-level LF prose and validate the entire result."""
  before = _parse(text)
  diagnostics = _check_document(before, config)
  overflowing = {item.line for item in diagnostics if item.code == "MDW001"}
  if not overflowing:
    return FormatResult(text, diagnostics, changed=False, validated=True)

  edits: dict[int, str] = {}
  for paragraph in before.document.children:
    if not isinstance(paragraph, Paragraph) or not any(
      before.first_line_offset + index + 1 in overflowing
      for index in before.paragraph_lines(paragraph)
    ):
      continue
    try:
      edits.update(_plan_paragraph(before.source, paragraph, config))
    except UnsupportedCharacter:
      # Check already reports the unmeasurable line.
      continue
  if not edits:
    return FormatResult(
      text, _remaining(diagnostics), changed=False, validated=True
    )

  offsets = sorted(edits)
  candidate_source = list(before.source)
  for offset, replacement in edits.items():
    candidate_source[offset] = replacement
  prefix_length = len(text) - len(before.source)
  candidate = text[:prefix_length] + "".join(candidate_source)
  after = _parse(candidate)
  original_view = _semantic_view(before, offsets)
  if (
    len(before.source) != len(after.source)
    or original_view is None
    or original_view != _semantic_view(after, offsets)
  ):
    failed = next(item for item in diagnostics if item.code == "MDW001")
    diagnostics = (
      replace(
        failed,
        code="MDW004",
        message="reflow would change Markdown structure or meaning",
      ),
      *diagnostics,
    )
    return FormatResult(text, diagnostics, changed=False, validated=False)
  return FormatResult(
    candidate,
    _remaining(_check_document(after, config)),
    changed=True,
    validated=True,
  )
