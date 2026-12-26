import unicodedata
import unittest

from markdown_display_wrap import Config, check


class CheckerTests(unittest.TestCase):
  def test_only_lines_above_the_limit_are_reported(self) -> None:
    lines = ["a" * 79, "한" * 40, "한" * 40 + "a"]
    (diagnostic,) = check("\n".join(lines))
    self.assertEqual(
      (diagnostic.line, diagnostic.column, diagnostic.width, diagnostic.limit),
      (3, 1, 81, 80),
    )
    self.assertEqual(diagnostic.code, "MDW001")

  def test_width_uses_the_original_line_and_nfc_for_measurement(self) -> None:
    source = "  **한글** e\u0301 👩\u200d💻\tX"
    (diagnostic,) = check(source, config=Config(width=20))
    self.assertEqual(diagnostic.width, 21)
    self.assertEqual(check(source, config=Config(width=21)), ())
    self.assertEqual(
      check(unicodedata.normalize("NFD", "한글"), config=Config(width=4)), ()
    )

  def test_tab_stops_and_ambiguous_characters_are_configurable(self) -> None:
    self.assertEqual(check("한\tx", config=Config(width=5)), ())
    (tab,) = check("한\tx", config=Config(width=5, tab_width=8))
    self.assertEqual(tab.width, 9)
    self.assertEqual(check("·", config=Config(width=1)), ())
    (ambiguous,) = check("·", config=Config(width=1, ambiguous_width=2))
    self.assertEqual(ambiguous.width, 2)

  def test_non_prose_blocks_and_quotes_are_skipped(self) -> None:
    blocks = (
      "# long heading line",
      "> long quoted text",
      "\x60\x60\x60text\nlong fenced code line\n\x60\x60\x60",
      "    long indented code line",
      "| long table header |\n| --- |\n| long table body |",
      "<div>\nlong HTML block line\n</div>",
      '[ref]: https://example.org/long/reference "long title"',
      "[^note]: long footnote body",
      "> [!NOTE]\n> long alert body",
    )
    source = "\n\n".join((*blocks, "final top-level paragraph"))
    (diagnostic,) = check(source, config=Config(width=8))
    self.assertEqual(diagnostic.line, source.count("\n") + 1)
    self.assertEqual(diagnostic.width, 25)

  def test_list_lines_include_markers_and_continuation_indents(self) -> None:
    source = "- abcd\n  efgh\n\n  10. ijkl\n      mnop\n\n      qrst\n"
    diagnostics = check(source, config=Config(width=5))
    self.assertEqual(
      [(item.line, item.width) for item in diagnostics],
      [(1, 6), (2, 6), (4, 10), (5, 10), (7, 10)],
    )

  def test_isolated_list_url_uses_the_same_overflow_policy(self) -> None:
    url = "https://example.org/" + "a" * 36
    source = f"12) <{url}>\n"
    self.assertEqual(check(source, config=Config(width=8)), ())
    (strict,) = check(source, config=Config(width=8, strict=True))
    self.assertEqual((strict.code, strict.width), ("MDW006", len(url) + 6))
    (overflow,) = check(source, config=Config(width=3))
    self.assertEqual(overflow.code, "MDW001")

  def test_front_matter_and_bom_preserve_source_line_numbers(self) -> None:
    source = (
      "\ufeff---\ntitle: long title\n\nowner: a long team name\n...\n\n한글"
    )
    (diagnostic,) = check(source, config=Config(width=3))
    self.assertEqual((diagnostic.line, diagnostic.width), (7, 4))

  def test_line_numbers_survive_a_hard_break_and_blank_line(self) -> None:
    source = "short  \n한글 긴 문장\n\n또 한 줄\n"
    diagnostics = check(source, config=Config(width=8))
    self.assertEqual(
      [(item.line, item.width) for item in diagnostics], [(2, 12)]
    )

  def test_unmeasurable_character_column_uses_the_original_text(self) -> None:
    (diagnostic,) = check("e\u0301\u0085뒤")
    self.assertEqual((diagnostic.line, diagnostic.column), (1, 3))
    self.assertEqual((diagnostic.code, diagnostic.width), ("MDW005", None))
    self.assertIn("U+0085", diagnostic.message)

  def test_crlf_is_an_input_error(self) -> None:
    with self.assertRaisesRegex(ValueError, "LF line endings"):
      check("line\r\n")

  def test_only_isolated_url_atoms_are_exempt(self) -> None:
    url = "https://example.org/" + "a" * 36
    isolated = [url, f"  <{url}>", f'[짧은 제목](<{url}> "제목")']
    for source in isolated:
      with self.subTest(source=source):
        self.assertEqual(check(source, config=Config(width=30)), ())
        (strict,) = check(source, config=Config(width=30, strict=True))
        self.assertEqual(strict.code, "MDW006")
    for source in (
      f"{url} ordinary prose",
      f"prose {url}",
      f"[{'한' * 30}]({url})",
      f"{url} ",
      "한" * 30,
    ):
      with self.subTest(source=source):
        config = (
          Config(width=len(url)) if source.endswith(" ") else Config(width=30)
        )
        (diagnostic,) = check(source, config=config)
        self.assertEqual(diagnostic.code, "MDW001")

  def test_isolated_http_link_with_attached_korean_particle_warns(
    self,
  ) -> None:
    # The link itself fits exactly. The attached particle adds two cells.
    url = "https://example.org/" + "a" * 43
    link = f"[제품 요구사항]({url})"
    self.assertEqual(check(link), ())
    for particle in ("을", "에게서", unicodedata.normalize("NFD", "으로")):
      with self.subTest(particle=particle):
        (warning,) = check(link + particle)
        (strict,) = check(link + particle, config=Config(strict=True))
        self.assertEqual(
          (warning.code, warning.severity), ("MDW006", "warning")
        )
        self.assertEqual((strict.code, strict.severity), ("MDW006", "error"))
        self.assertEqual(warning.width, strict.width)
    self.assertEqual(check(link + "을")[0].width, 82)

  def test_attached_particle_does_not_exempt_other_overflow(self) -> None:
    url = "https://example.org/" + "a" * 43
    link = f"[제품 요구사항]({url})"
    long_label = "한" * 40
    for source in (
      f"본문 {link}을",
      f"{link}을 확인합니다.",
      f"{link} 을",
      f"{link}을기준으로",
      f"{link}입니다",
      f"!{link}을",
      f"[{long_label}]({url})을",
      f'[제품 요구사항]({url} "{long_label}")을',
      f"[제품 요구사항](docs/{'a' * 80})을",
    ):
      with self.subTest(source=source):
        (diagnostic,) = check(source)
        self.assertEqual(
          (diagnostic.code, diagnostic.severity), ("MDW001", "error")
        )
    (reference,) = check(
      f"[제품 요구사항][ref]을\n\n[ref]: {url}", config=Config(width=20)
    )
    self.assertEqual((reference.code, reference.severity), ("MDW001", "error"))
    (padding,) = check(link + "을  ", config=Config(width=82))
    self.assertEqual((padding.code, padding.severity), ("MDW001", "error"))
