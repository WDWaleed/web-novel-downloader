"""Run the local WNDownloader quality gate.

The CI workflow runs the same commands individually so failures are attributed
to one step. This wrapper keeps local runs to one command.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

COMMANDS = (
    ("compileall", "-m", "compileall", "-q", "-x", "desktop", "."),
    ("ruff", "-m", "ruff", "check", "."),
    ("mypy", "-m", "mypy", "."),
    ("unittest", "-m", "unittest"),
)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    for label, *arguments in COMMANDS:
        print(f"==> {label}", flush=True)
        result = subprocess.run(
            [sys.executable, *arguments],
            cwd=root,
        )
        if result.returncode != 0:
            print(f"quality gate failed at {label}", file=sys.stderr)
            return result.returncode
    print("quality gate passed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
