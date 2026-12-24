# markdown-display-wrap

A tool for checking Markdown display width.

`check` reports overlong lines in top-level paragraphs using Unicode display
width (80 cells by default). Input must be UTF-8 with LF line endings.

```sh
uv run --locked markdown-display-wrap check README.md
```
