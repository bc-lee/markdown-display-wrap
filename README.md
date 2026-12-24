# markdown-display-wrap

A tool for checking and fixing Markdown display width.

`check` reports overlong Markdown lines. `fix` reflows them. Both commands use
Unicode display width (80 cells by default) and operate on top-level
paragraphs. Input must be UTF-8 with LF line endings.

```sh
uv run --locked markdown-display-wrap check README.md
uv run --locked markdown-display-wrap fix README.md
```

Use `--diff` to preview fixes and `--strict` to fail on URL overflow.
