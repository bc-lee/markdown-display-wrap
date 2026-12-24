import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def run_cli(*args: str, source: str = "") -> subprocess.CompletedProcess[str]:
  return subprocess.run(
    [sys.executable, "-m", "markdown_display_wrap", *args],
    input=source,
    capture_output=True,
    text=True,
    encoding="utf-8",
    check=False,
  )


class CliTests(unittest.TestCase):
  def test_stdin_reports_display_width_and_configured_filename(self) -> None:
    result = run_cli(
      "check",
      "--width",
      "3",
      "--stdin-filename",
      "guide.md",
      "-",
      source="한글",
    )
    self.assertEqual(result.returncode, 1)
    self.assertEqual(
      result.stdout, "guide.md:1:1: MDW001 display width 4 exceeds 3\n"
    )
    self.assertEqual(result.stderr, "")
    self.assertEqual(
      run_cli("check", "--width", "4", "-", source="한글").returncode, 0
    )

  def test_file_errors_take_precedence_and_remaining_files_are_checked(
    self,
  ) -> None:
    with tempfile.TemporaryDirectory() as directory:
      root = Path(directory)
      invalid = root / "a-invalid.md"
      invalid.write_bytes(b"\xff")
      crlf = root / "b-crlf.md"
      crlf.write_bytes(b"abc\r\n")
      valid = root / "c-valid.md"
      valid.write_text("한글", encoding="utf-8")

      result = run_cli(
        "check", "--width", "3", str(valid), str(crlf), str(invalid)
      )
      self.assertEqual(result.returncode, 2)
      self.assertIn(f"{invalid}:", result.stderr)
      self.assertIn(f"{crlf}: expected LF line endings", result.stderr)
      self.assertEqual(
        result.stdout, f"{valid}:1:1: MDW001 display width 4 exceeds 3\n"
      )
      self.assertEqual(valid.read_bytes(), "한글".encode())

  def test_invalid_width_is_a_usage_error(self) -> None:
    result = run_cli("check", "--width", "0", "-", source="한글")
    self.assertEqual(result.returncode, 2)
    self.assertIn("expected a positive integer", result.stderr)
