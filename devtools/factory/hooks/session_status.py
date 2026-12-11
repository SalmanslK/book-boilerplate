#!/usr/bin/env python3
"""
Claude Code SessionStart hook: puts the project's status into every session (Book D179).

A session loads the CLAUDE.md files and the rules they import, never docs/project.md, which is long. The rules
say "what is left" comes from the Book, so a session that runs no skill would otherwise not know what exists or
how far each feature has got. This adds project.md's two generated tables — Task progress (one line per plan)
and Open tasks — with their links stripped, capped at `[book] session_status_chars` characters (0 turns it
off), and points at project.md and the plans for the detail.

The tables are written by devtools/checks/gen-task-rollup.py, and pre-commit and CI fail when they are stale,
so what the session reads is what the plans say. It never blocks a session: anything it cannot read, it leaves
out silently. Python 3, standard library only; test_session_status.py is its self-test.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CHARS = 6000
TABLES = (("Task progress", "task-rollup"), ("Open tasks", "open-tasks"))
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
HEADER = ("Project status, generated from the plans (docs/project.md; pre-commit and CI keep it current). What is "
          "left comes from here and the plans, not the conversation: open docs/project.md and the feature's plan "
          "in docs/plans/ for the detail.")


def setting(root: Path) -> int:
    """`[book] session_status_chars`, or the default when it cannot be read."""
    try:
        sys.path.insert(0, str(root / "devtools" / "factory"))
        import book_config
        value = (book_config.load(root).get("book") or {}).get("session_status_chars", DEFAULT_CHARS)
        return max(0, int(value))
    except Exception:  # noqa: BLE001 — a settings problem is check-book's to name, never a blocked session
        return DEFAULT_CHARS


def table(text: str, marker: str) -> list[str]:
    """The rows between a generated table's markers, links shown as their text."""
    match = re.search(rf"<!-- {re.escape(marker)}:begin[^\n]*-->\n(.*?)\n<!-- {re.escape(marker)}:end -->", text, re.S)
    if not match:
        return []
    return [LINK.sub(r"\1", line).rstrip() for line in match.group(1).splitlines() if line.strip()]


def summary(root: Path, limit: int) -> str:
    """The status to add, at most `limit` characters; "" when there is none or it is turned off."""
    project = root / "docs" / "project.md"
    if limit <= 0 or not project.is_file():
        return ""
    text = project.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    parts = [HEADER]
    for title, marker in TABLES:
        rows = table(text, marker)
        if rows:
            parts.append(f"\n{title}:\n" + "\n".join(rows))
    if len(parts) == 1:
        return ""
    out = "\n".join(parts)
    if len(out) <= limit:
        return out
    lines = out.splitlines()

    def footer(left: int) -> str:
        return f"\n… {left} more line(s) in docs/project.md (cut at {limit} characters: [book] session_status_chars)."
    kept, size = [], 0
    for line in lines:
        grown = size + len(line) + (1 if kept else 0)
        if grown + len(footer(len(lines))) > limit:
            break
        kept.append(line)
        size = grown
    return "\n".join(kept) + footer(len(lines) - len(kept))


def main() -> int:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or HERE.parents[2])
    try:
        context = summary(root, setting(root))
    except Exception:  # noqa: BLE001 — never block a session
        return 0
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
