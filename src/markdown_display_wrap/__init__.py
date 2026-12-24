"""Check and reflow Markdown source by display width."""

from .checker import Config, Diagnostic, check
from .formatter import FormatResult, format_text

__all__ = ["Config", "Diagnostic", "FormatResult", "check", "format_text"]
