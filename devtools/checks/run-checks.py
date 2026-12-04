#!/usr/bin/env python3
"""
Run several checks in one Python process, in order, stopping at the first that fails.

    python devtools/checks/run-checks.py check-book.py -- check-private-data.py --staged -- check-rules.py --check

Each check is a script beside this one, with its arguments; `--` separates them. Each runs as `__main__`, as it
would on its own, and its exit status is the run's when it is not 0. The pre-commit hook runs its checks this way:
starting Python once per check cost seconds on every commit on Windows, more than most checks take.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def split(argv: list[str]) -> list[list[str]]:
    """The checks named on the command line, each with its arguments."""
    runs, current = [], []
    for arg in argv:
        if arg == "--":
            if current:
                runs.append(current)
            current = []
        else:
            current.append(arg)
    if current:
        runs.append(current)
    return runs


def run_one(script: str, args: list[str]) -> int:
    """One check as `__main__`: its exit status, with sys.argv and sys.path as they were before it."""
    path = HERE / script
    if not path.is_file() or path.parent != HERE:
        print(f"run-checks: no check {script!r} beside this script", file=sys.stderr)
        return 2
    saved_argv, saved_path = sys.argv[:], sys.path[:]
    sys.argv = [str(path), *args]
    sys.path.insert(0, str(HERE))
    try:
        runpy.run_path(str(path), run_name="__main__")
        return 0
    except SystemExit as done:
        code = done.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        print(code, file=sys.stderr)
        return 1
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        sys.argv, sys.path[:] = saved_argv, saved_path


def main(argv: list[str] | None = None) -> int:
    runs = split(sys.argv[1:] if argv is None else argv)
    if not runs:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    for script, *args in runs:
        code = run_one(script, args)
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    # UTF-8 out, so an em dash prints on a Windows console's code page too (Book D45).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
