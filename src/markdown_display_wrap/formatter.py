"""Reflow Markdown at verified space and softbreak boundaries."""

from __future__ import annotations

import unicodedata
from bisect import bisect_left, bisect_right
from copy import copy
from dataclasses import dataclass, replace
from itertools import accumulate

from marko.block import Document, List, ListItem, Paragraph
from marko.element import Element
from marko.inline import LineBreak, RawText

from .checker import (
  _DEFAULT_CONFIG,
  Config,
  Diagnostic,
  Span,
  _check_document,
  _paragraph_span,
  _paragraphs,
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


@dataclass(frozen=True)
class _Edit:
  span: Span
  replacement: str


def _can_break(
  source: str, left_edge: int, right_edge: int, start: int, end: int
) -> bool:
  if not start < left_edge < right_edge < end:
    return False
  left, right = source[left_edge - 1], source[right_edge]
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
  if source[left_edge] == "\n":
    # A source newline can already be used to wrap unspaced CJK text.
    return not all(
      unicodedata.name(character, "").startswith(_CJK_NAME_PREFIXES)
      for character in (left, right)
    )
  return True


def _breakpoints(
  source: str, paragraph: Paragraph, start: int, end: int, indent: int
) -> dict[int, int]:
  points: dict[int, int] = {}
  previous = start
  for child in paragraph.children:
    span = child.source_span
    if span is None or not previous <= span[0] < span[1] <= end:
      return {}
    left, right = span
    previous = right
    original = source[left:right]
    if (
      isinstance(child, RawText)
      and child.children == original
      and "\n" not in original
    ):
      for offset in range(left, right):
        if source[offset] == " " and _can_break(
          source, offset, offset + 1, start, end
        ):
          points[offset] = offset + 1
    elif isinstance(child, LineBreak) and child.soft and original == "\n":
      if indent:
        while right < end and source[right] == " ":
          right += 1
      if _can_break(source, left, right, start, end):
        points[left] = right
    elif "\n" in original and not isinstance(child, LineBreak):
      # A protected inline spanning multiple physical lines is left intact.
      return {}
  return points


def _plan_paragraph(
  parsed: _ParsedMarkdown, paragraph: Paragraph, indent: int, config: Config
) -> list[_Edit]:
  source = parsed.source
  start, end = _paragraph_span(paragraph, source)
  line_start = parsed.line_starts[parsed.paragraph_lines(paragraph).start]
  if "\t" in source[line_start:end]:
    return []
  points = _breakpoints(source, paragraph, start, end, indent)
  if not points:
    return []

  edits: list[_Edit] = []
  line_width = 0
  atom_start = line_start
  separator: Span | None = None
  continuation = "\n" + " " * indent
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
        line_width = indent + atom_width
        replacement = continuation
      left, right = separator
      if source[left:right] != replacement:
        edits.append(_Edit(separator, replacement))
    atom_start = points.get(offset, offset + 1)
    separator = (offset, atom_start) if offset in points else None
  return edits


@dataclass(frozen=True)
class _SemanticView:
  blocks: tuple[tuple[type[Element], Span | None, int], ...]
  protected_inlines: tuple[tuple[type[Element], Span | None], ...]
  references: dict[str, tuple[str, str]]
  html: str


def _semantic_view(
  parsed: _ParsedMarkdown, separators: list[Span]
) -> _SemanticView | None:
  """Treat only edited prose spaces and softbreaks as equivalent."""
  starts = [start for start, _ in separators]
  ends = [end for _, end in separators]
  padding = list(
    accumulate((end - start - 1 for start, end in separators), initial=0)
  )
  blocks: list[tuple[type[Element], Span | None, int]] = []
  protected_inlines: list[tuple[type[Element], Span | None]] = []
  covered = 0

  def canonical_span(span: Span | None) -> Span | None:
    # Leave one character per edited separator when comparing source spans.
    if span is None:
      return None
    start, end = span
    return (
      start - padding[bisect_right(ends, start)],
      end - padding[bisect_right(ends, end)],
    )

  def normalize(block: Element, depth: int) -> Element | None:
    nonlocal covered
    if not isinstance(block, Document):
      blocks.append((type(block), canonical_span(block.source_span), depth))
    if isinstance(block, (Document, List, ListItem)):
      container = copy(block)
      children = []
      for child in block.children:
        normalized = normalize(child, depth + 1)
        if normalized is None:
          return None
        children.append(normalized)
      container.children = children
      return container
    if not isinstance(block, Paragraph):
      return block
    paragraph = copy(block)
    inlines = list(block.children)
    paragraph.children = inlines
    for child_index, child in enumerate(block.children):
      span = child.source_span
      if span is None:
        protected_inlines.append((type(child), span))
        continue
      start, end = span
      first = bisect_left(starts, start)
      stop = bisect_left(starts, end)
      if isinstance(child, RawText):
        if first != stop and (
          child.children != parsed.source[start:end]
          or any(
            parsed.source[left:right] != " "
            for left, right in separators[first:stop]
          )
        ):
          return None
      elif first == stop:
        protected_inlines.append((type(child), canonical_span(span)))
      elif (
        isinstance(child, LineBreak)
        and child.soft
        and stop == first + 1
        and starts[first] == start
        and end == start + 1
        and parsed.source[start:end] == "\n"
        and parsed.source[end : ends[first]] == " " * (ends[first] - end)
      ):
        inlines[child_index] = RawText(" ")
      else:
        return None
      covered += stop - first
    return paragraph

  document = normalize(parsed.document, 0)
  if not isinstance(document, Document) or covered != len(separators):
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
  """Reflow overlong LF prose and validate the entire result."""
  before = _parse(text)
  diagnostics = _check_document(before, config)
  overflowing = {item.line for item in diagnostics if item.code == "MDW001"}
  if not overflowing:
    return FormatResult(text, diagnostics, changed=False, validated=True)

  edits: list[_Edit] = []
  for paragraph, indent in _paragraphs(before.document):
    if not any(
      before.first_line_offset + index + 1 in overflowing
      for index in before.paragraph_lines(paragraph)
    ):
      continue
    try:
      edits.extend(_plan_paragraph(before, paragraph, indent, config))
    except UnsupportedCharacter:
      # Check already reports the unmeasurable line.
      continue
  if not edits:
    return FormatResult(
      text, _remaining(diagnostics), changed=False, validated=True
    )

  candidate_source: list[str] = []
  candidate_separators: list[Span] = []
  cursor = shift = 0
  for edit in edits:
    start, end = edit.span
    candidate_source.extend((before.source[cursor:start], edit.replacement))
    new_start = start + shift
    new_end = new_start + len(edit.replacement)
    candidate_separators.append((new_start, new_end))
    shift = new_end - end
    cursor = end
  candidate_source.append(before.source[cursor:])
  prefix_length = len(text) - len(before.source)
  candidate = text[:prefix_length] + "".join(candidate_source)
  after = _parse(candidate)
  original_view = _semantic_view(before, [edit.span for edit in edits])
  if original_view is None or original_view != _semantic_view(
    after, candidate_separators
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
