# markdown-display-wrap

A tool for checking and fixing Markdown display width.

`check` reports overlong Markdown lines. `fix` reflows them. Both commands use
Unicode display width (80 cells by default) and operate on paragraphs at the
top level and in lists, including nested lists. List markers and indentation
count toward the line limit. Input must be UTF-8 with LF line endings.

```sh
uv run --locked markdown-display-wrap check README.md
uv run --locked markdown-display-wrap fix README.md
```

Use `--diff` to preview fixes and `--strict` to fail on URL overflow.

## pre-commit

Choose check only, fix only, or both. Set the fix hook's `stages` to `[manual]`
for on-demand fixes or `[pre-commit]` to fix at commit time.

The hooks require pre-commit 4.4.0 or later. Put uv 0.13.5 or later and
`python3` on PATH.

For example, this configuration checks at commit time and fixes on demand.

```yaml
repos:
  - repo: https://github.com/bc-lee/markdown-display-wrap
    rev: v0.1.0
    hooks:
      - id: markdown-display-wrap
      - id: markdown-display-wrap-fix
        stages: [manual]
```

Then you can run the fix hook manually.

```sh
pre-commit run markdown-display-wrap-fix --hook-stage manual --all-files
```
