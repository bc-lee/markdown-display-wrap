"""Logical display cells for one Markdown source line."""

import unicodedata

_ZERO_WIDTH_FORMATS = frozenset("\u200b\u200c\u200d\u2060")


class UnsupportedCharacter(ValueError):
  def __init__(self, character: str) -> None:
    self.character = character
    super().__init__(f"cannot measure U+{ord(character):04X}")


def display_width(line: str, *, tab_width: int, ambiguous_width: int) -> int:
  width = 0
  for character in unicodedata.normalize("NFC", line):
    if character == "\t":
      width += tab_width - width % tab_width
      continue
    category = unicodedata.category(character)
    if category in {"Me", "Mn"} or character in _ZERO_WIDTH_FORMATS:
      continue
    if category in {"Cc", "Cf", "Cn", "Cs"}:
      raise UnsupportedCharacter(character)
    east_asian_width = unicodedata.east_asian_width(character)
    if east_asian_width in {"F", "W"}:
      width += 2
    elif east_asian_width == "A":
      width += ambiguous_width
    else:
      width += 1
  return width
