import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from markdown_display_wrap.cli import _replace_file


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

  def test_fix_diff_and_file_replacement_preserve_bom_and_permissions(
    self,
  ) -> None:
    with tempfile.TemporaryDirectory() as directory:
      file = Path(directory) / "guide.md"
      original = "\ufeffalpha beta gamma delta".encode()
      fixed = "\ufeffalpha beta\ngamma delta".encode()
      file.write_bytes(original)
      file.chmod(0o640)
      mode = file.stat().st_mode

      preview = run_cli("fix", "--width", "12", "--diff", str(file))
      self.assertEqual(preview.returncode, 1)
      self.assertIn(
        "-\ufeffalpha beta gamma delta\n\\ No newline at end of file",
        preview.stdout,
      )
      self.assertIn(
        "+gamma delta\n\\ No newline at end of file", preview.stdout
      )
      self.assertEqual(file.read_bytes(), original)

      applied = run_cli("fix", "--width", "12", str(file))
      self.assertEqual(
        (applied.returncode, applied.stdout, applied.stderr), (0, "", "")
      )
      self.assertEqual(file.read_bytes(), fixed)
      self.assertEqual(file.stat().st_mode, mode)
      modified = file.stat().st_mtime_ns
      repeated = run_cli("fix", "--width", "12", str(file))
      self.assertEqual(repeated.returncode, 0)
      self.assertEqual(file.read_bytes(), fixed)
      self.assertEqual(file.stat().st_mtime_ns, modified)
      self.assertEqual(
        run_cli("check", "--width", "12", str(file)).returncode, 0
      )

  def test_fix_stdin_keeps_diagnostics_off_markdown_stdout(self) -> None:
    result = run_cli(
      "fix",
      "--width",
      "4",
      "--stdin-filename",
      "guide.md",
      "-",
      source="몇 자 매우긴한국어어절 다음",
    )
    self.assertEqual(result.returncode, 1)
    self.assertEqual(result.stdout, "몇\n자\n매우긴한국어어절\n다음")
    self.assertIn("guide.md:3:1: MDW003 ", result.stderr)

  def test_check_and_fix_fail_on_an_attached_particle_only_in_strict_mode(
    self,
  ) -> None:
    url = "https://example.org/" + "a" * 43
    source = f"[제품 요구사항]({url})을\n"
    for command in ("check", "fix"):
      with self.subTest(command=command):
        for strict in (False, True):
          flags = ("--strict",) if strict else ()
          result = run_cli(command, *flags, "-", source=source)
          messages = result.stdout if command == "check" else result.stderr
          if command == "fix":
            self.assertEqual(result.stdout, source)
          self.assertEqual(result.returncode, int(strict))
          self.assertIn("MDW006 display width 82 exceeds 80", messages)
          self.assertEqual("warning MDW006" in messages, not strict)

  def test_file_replacement_rejects_a_concurrent_edit(self) -> None:
    with tempfile.TemporaryDirectory() as directory:
      file = Path(directory) / "guide.md"
      file.write_bytes(b"original")
      snapshot = file.stat()
      file.write_bytes(b"concurrent edit")
      with self.assertRaisesRegex(ValueError, "file changed"):
        _replace_file(file, "formatted", snapshot)
      self.assertEqual(file.read_bytes(), b"concurrent edit")
      self.assertEqual(list(file.parent.iterdir()), [file])
