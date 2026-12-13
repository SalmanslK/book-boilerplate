#!/usr/bin/env python3
"""
Every job of the Book's GitHub Actions workflow has a time limit, and it does not run on every push.

A job with no `timeout-minutes` waits out GitHub's six-hour limit when it stalls, and a runner billed by the
minute bills all of it. A bare `push:` trigger runs the whole workflow on every push to every branch; the Book's
workflow runs on a pull request, and a branch is checked before it with `devtools/checks/ci-local.sh`. So each
workflow file this holds to it must have:

- every job names `timeout-minutes`, at most 120;
- no `push:` trigger without a `branches:` or `tags:` filter beneath it.

    python devtools/checks/check-workflow.py [path ...]

With no path it reads `[checks] workflow_files` (default: `.github/workflows/book.yml`, the Book's own). A project's
own workflow (a `ci.yml` that runs on push, a deploy workflow) is the project's: it is read only when it is listed there.

The files are read as text: the checks use the standard library only, and PyYAML is not in it. A job whose
shape this cannot read fails, rather than passing unread.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAX_MINUTES = 120
DEFAULT_FILES = [".github/workflows/book.yml"]


def workflow_files(root: Path) -> list[Path]:
    """`[checks] workflow_files`, merged over the Book's defaults; the Book's own workflow when it cannot be read."""
    factory = root / "devtools" / "factory"
    listed: list[str] = list(DEFAULT_FILES)
    if (factory / "book_config.py").is_file():
        sys.path.insert(0, str(factory))
        try:
            import book_config
            listed = [str(f) for f in (book_config.load(root).get("checks") or {}).get("workflow_files", listed)]
        except (ImportError, OSError, ValueError):
            pass
    return [root / rel for rel in listed if (root / rel).is_file()]


def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def problems(text: str, name: str = "workflow") -> list[str]:
    lines = text.replace("\r\n", "\n").split("\n")
    found: list[str] = []
    jobs_at = next((i for i, l in enumerate(lines) if re.match(r"jobs:\s*$", l)), None)
    if jobs_at is None:
        return [f"{name}: no `jobs:` block, so nothing can be checked"]
    # Triggers: `on:` is a key at column 0 (YAML 1.1 reads a bare `on` as true, which GitHub accepts too).
    on_at = next((i for i, l in enumerate(lines) if re.match(r"(on|\"on\"|'on'|true):", l)), None)
    if on_at is not None:
        end = next((i for i in range(on_at + 1, len(lines)) if lines[i].strip() and indent(lines[i]) == 0), len(lines))
        block = [l for l in lines[on_at:end] if l.strip() and not l.lstrip().startswith("#")]
        for i, line in enumerate(block):
            if re.match(r"\s*push:\s*$", line) or re.match(r"\s*push:\s*\{\s*\}\s*$", line) \
                    or re.match(r"on:\s*\[?.*\bpush\b", line):
                below = [b for b in block[i + 1:] if indent(b) > indent(line)] if line.strip().endswith(":") else []
                if not any(re.match(r"\s*(branches|tags)(-ignore)?:", b) for b in below):
                    found.append(f"{name}: a `push` trigger with no branches or tags filter runs on every push")
    jobs = []
    for i in range(jobs_at + 1, len(lines)):
        line = lines[i]
        if line.strip() and indent(line) == 0 and not line.lstrip().startswith("#"):
            break
        match = re.match(r"  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            jobs.append((match.group(1), i))
    if not jobs:
        found.append(f"{name}: `jobs:` holds no job this check can read")
    for position, (job, start) in enumerate(jobs):
        stop = jobs[position + 1][1] if position + 1 < len(jobs) else len(lines)
        body = [l for l in lines[start + 1:stop] if indent(l) == 4]
        limit = next((re.match(r"    timeout-minutes:\s*(\d+)\s*(#.*)?$", l) for l in body
                      if l.strip().startswith("timeout-minutes:")), None)
        if limit is None:
            found.append(f"{name}: job `{job}` has no `timeout-minutes`")
        elif int(limit.group(1)) > MAX_MINUTES:
            found.append(f"{name}: job `{job}` allows {limit.group(1)} minutes; the most is {MAX_MINUTES}")
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    paths = [Path(a) for a in args] or workflow_files(ROOT)
    if not paths:
        print("check-workflow: no workflow file in [checks] workflow_files, so there is nothing to check.")
        return 0
    failures = []
    for path in paths:
        try:
            failures += problems(path.read_text(encoding="utf-8"), path.name)
        except OSError as error:
            failures.append(f"{path}: could not be read ({error})")
    if failures:
        print("check-workflow: " + str(len(failures)) + " problem(s)")
        print("\n".join(f"  {line}" for line in failures))
        return 1
    print(f"check-workflow: {len(paths)} workflow file(s): every job has a time limit and none runs on every push.")
    return 0


if __name__ == "__main__":
    # UTF-8 out, so a non-ASCII name prints on a Windows console's code page too (Book D45).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
