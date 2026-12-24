#!/usr/bin/env python3
"""Run the pinned hook project from the consuming repository."""

import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
  project = Path(__file__).resolve().parents[1]
  env = os.environ.copy()
  env.pop("VIRTUAL_ENV", None)
  env["UV_PROJECT_ENVIRONMENT"] = str(project / ".venv")
  try:
    return subprocess.run(
      [
        "uv",
        "run",
        "--project",
        str(project),
        "--locked",
        "--no-dev",
        "--exclude-newer",
        "7 days",
        "markdown-display-wrap",
        *sys.argv[1:],
      ],
      env=env,
      check=False,
    ).returncode
  except FileNotFoundError:
    print("markdown-display-wrap hooks require uv on PATH", file=sys.stderr)
    return 2


if __name__ == "__main__":
  raise SystemExit(main())
