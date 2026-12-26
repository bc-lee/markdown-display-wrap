import unittest

from markdown_display_wrap import Config, check, format_text


class FormatterTests(unittest.TestCase):
  def test_korean_reflow_uses_display_width_and_keeps_words(self) -> None:
    source = "이 도구는 한국어 문장을 표시 폭에 맞춰 줄바꿈합니다.\n"
    config = Config(width=32)
    result = format_text(source, config=config)
    self.assertTrue(result.validated)
    self.assertEqual(
      result.text, "이 도구는 한국어 문장을 표시\n폭에 맞춰 줄바꿈합니다.\n"
    )
    self.assertEqual(check(result.text, config=config), ())
    repeated = format_text(result.text, config=config)
    self.assertFalse(repeated.changed)
    self.assertEqual(repeated.text, result.text)

  def test_reflows_existing_softbreaks_in_overlong_paragraphs(self) -> None:
    source = "one\nshort line\n\nalpha\nbeta gamma delta epsilon\n"
    result = format_text(source, config=Config(width=14))
    self.assertTrue(result.validated)
    self.assertEqual(
      result.text, "one\nshort line\n\nalpha beta\ngamma delta\nepsilon\n"
    )

  def test_preserves_front_matter_excluded_blocks_and_missing_final_lf(
    self,
  ) -> None:
    prefix = (
      "\ufeff---\ntitle: an intentionally long front matter line\n---\n\n"
      "# an intentionally long heading\n\n"
      "> an intentionally long quote\n\n"
      "```text\nintentionally  spaced code\n```\n\n"
    )
    result = format_text(
      prefix + "alpha beta gamma delta", config=Config(width=12)
    )
    self.assertTrue(result.validated)
    self.assertEqual(result.text, prefix + "alpha beta\ngamma delta")

  def test_reflows_list_items_with_their_own_marker_indentation(self) -> None:
    config = Config(width=15)
    for marker, indent in (("- ", 2), ("+ ", 2), ("* ", 2), ("12. ", 4)):
      with self.subTest(marker=marker):
        result = format_text(f"{marker}alpha beta gamma delta", config=config)
        self.assertTrue(result.validated)
        self.assertEqual(
          result.text, f"{marker}alpha beta\n{' ' * indent}gamma delta"
        )
        self.assertEqual(result.diagnostics, ())

  def test_reflows_nested_lists_and_loose_item_paragraphs(self) -> None:
    source = (
      "12) alpha beta\n"
      "    gamma delta epsilon\n\n"
      "    - one two three four five\n"
      "      six seven\n\n"
      "    alpha beta gamma delta\n"
      "13) next item\n\n"
      "trailing paragraph\n"
    )
    config = Config(width=18)
    result = format_text(source, config=config)
    self.assertTrue(result.validated)
    self.assertEqual(
      result.text,
      "12) alpha beta\n"
      "    gamma delta\n"
      "    epsilon\n\n"
      "    - one two\n"
      "      three four\n"
      "      five six\n"
      "      seven\n\n"
      "    alpha beta\n"
      "    gamma delta\n"
      "13) next item\n\n"
      "trailing paragraph\n",
    )
    self.assertEqual(check(result.text, config=config), ())
    self.assertFalse(format_text(result.text, config=config).changed)

  def test_reflows_task_prose_without_moving_checkbox_or_hardbreak(
    self,
  ) -> None:
    result = format_text(
      "- [x] alpha beta\x20\x20\n  gamma delta epsilon\n",
      config=Config(width=18),
    )
    self.assertTrue(result.validated)
    self.assertEqual(
      result.text, "- [x] alpha beta\x20\x20\n  gamma delta\n  epsilon\n"
    )
    self.assertEqual(result.diagnostics, ())

  def test_rejects_reflow_that_creates_a_nested_list(self) -> None:
    source = "- alpha beta 1. gamma delta\n"
    result = format_text(source, config=Config(width=12))
    self.assertFalse(result.validated)
    self.assertEqual(result.text, source)
    self.assertEqual(result.diagnostics[0].code, "MDW004")

  def test_protects_inline_whitespace_and_hardbreaks(self) -> None:
    source = (
      "alpha  beta gamma **strong words** and `code  here`  \n"
      'delta epsilon link [link label](https://example.org/ "two words")\\\n'
      "one two three four five\n"
    )
    result = format_text(source, config=Config(width=35))
    self.assertTrue(result.validated)
    self.assertTrue(result.changed)
    self.assertIn("alpha  beta", result.text)
    self.assertIn("**strong words**", result.text)
    self.assertIn("`code  here`  \n", result.text)
    self.assertIn(
      '[link label](https://example.org/ "two words")\\\n', result.text
    )

  def test_preserves_unspaced_cjk_softbreaks(self) -> None:
    source = "日本語\n中国語 あいう えお\n"
    result = format_text(source, config=Config(width=9))
    self.assertTrue(result.validated)
    self.assertEqual(result.text, "日本語\n中国語\nあいう\nえお\n")

  def test_isolates_an_overlong_url(self) -> None:
    url = "https://example.org/" + "a" * 50
    source = f"ordinary prose {url} further prose\n"
    result = format_text(source, config=Config(width=20))
    self.assertTrue(result.validated)
    self.assertEqual(result.text, f"ordinary prose\n{url}\nfurther prose\n")
    self.assertEqual(check(result.text, config=Config(width=20)), ())
    (diagnostic,) = check(result.text, config=Config(width=20, strict=True))
    self.assertEqual(diagnostic.code, "MDW006")

  def test_unbreakable_link_particle_pair_remains_a_warning_and_stable(
    self,
  ) -> None:
    link = "[제품 요구사항](https://example.org/" + "a" * 55 + ")을"
    config = Config(width=30)
    result = format_text(f"문서는 {link} 참고 자료로 씁니다.\n", config=config)
    self.assertTrue(result.validated)
    self.assertEqual(result.text, f"문서는\n{link}\n참고 자료로 씁니다.\n")
    (diagnostic,) = result.diagnostics
    self.assertEqual(
      (diagnostic.code, diagnostic.line, diagnostic.severity),
      ("MDW006", 2, "warning"),
    )
    self.assertEqual(result.diagnostics, check(result.text, config=config))
    self.assertFalse(format_text(result.text, config=config).changed)
    strict = format_text(result.text, config=Config(width=30, strict=True))
    self.assertFalse(strict.changed)
    self.assertEqual(strict.diagnostics[0].severity, "error")

  def test_rejects_the_entire_edit_if_reflow_creates_a_list(self) -> None:
    source = "one two three four\n\nalpha beta 1. gamma delta\n"
    result = format_text(source, config=Config(width=10))
    self.assertFalse(result.validated)
    self.assertFalse(result.changed)
    self.assertEqual(result.text, source)
    self.assertEqual(result.diagnostics[0].code, "MDW004")

  def test_leaves_multiline_protected_inline_and_tabbed_paragraphs(
    self,
  ) -> None:
    source = "alpha beta `a\nb` gamma delta\n\none\ttwo three four\n"
    result = format_text(source, config=Config(width=10))
    self.assertTrue(result.validated)
    self.assertEqual(result.text, source)
    self.assertTrue(result.diagnostics)
    self.assertEqual(
      {diagnostic.code for diagnostic in result.diagnostics}, {"MDW003"}
    )
