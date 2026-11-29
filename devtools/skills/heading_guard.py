"""Prove that no markdown heading was renamed or removed since a git ref.

Usage:
    python heading_guard.py [--since HEAD] [--claims] [paths...]

Compares every heading in the working-tree copy of each changed .md file with
the same file at --since. A heading that disappeared is an anchor that inbound
links may still use — check-book.py catches the links that break today, this
catches the heading change itself, so a deliberate rename is a decision rather
than an accident. New headings are fine and are not reported.

--claims also proves that every id (`D12`, `Q4`, `PROJ-310`, `FSD-ACCEPT-R01`), link
target and number in the changed files survived, counted across all of them
together, so a passage moved or merged from one changed file into another is not
a loss. It cannot tell that a reworded sentence still means the same: a passage
whose claim changed is still read by a person.

Exits 1 if any heading (or, with --claims, any id, link target or number) was lost, and 2 when it could not
check: --since names no commit, or a git command failed. Paths are read from the repository's root.
"""
import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HEADING = re.compile(r"^#{1,6}\s+.*$", re.M)
CLAIMS = {
    "id": re.compile(r"\b(?:[DQ]\d+|[A-Z][A-Z0-9]{1,9}-\d+|FSD-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b"),
    "link": re.compile(r"\]\(([^)\s]+)\)"),
    "number": re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w])"),
}


def headings(text: str) -> list:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return [h.strip() for h in HEADING.findall(text)]


def claims(text: str) -> Counter:
    """Every id, link target and number in a text, as (kind, token) counts."""
    found = Counter()
    for kind, pattern in CLAIMS.items():
        found.update((kind, token) for token in pattern.findall(text))
    return found


def lost_claims(before: dict, after: dict) -> list:
    """
    (kind, token, times lost, the files it was in) for each claim the changed files held before and
    hold fewer times after, all files counted together. `after` lacks a file that was deleted.
    """
    was, now, where = Counter(), Counter(), {}
    for path, text in before.items():
        for claim, n in claims(text).items():
            was[claim] += n
            where.setdefault(claim, []).append(path)
    for text in after.values():
        now.update(claims(text))
    return [(kind, token, n, where[(kind, token)]) for (kind, token), n in sorted((was - now).items())]


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    """git in `cwd`, names unquoted (`core.quotePath=false`), as UTF-8."""
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def could_not(why: str) -> int:
    print(f"heading_guard: could not check — {why}", file=sys.stderr)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="HEAD")
    parser.add_argument("--claims", action="store_true", help="also ids, link targets and numbers")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    # Every git answer is checked: a ref that does not exist must not read as "nothing changed" and pass.
    top_done = git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top_done.returncode != 0:
        return could_not(f"not inside a git repository ({top_done.stderr.strip()})")
    top = Path(top_done.stdout.strip())
    # `--end-of-options`: a --since of `--output=<file>` is a revision git refuses, never an option that writes.
    verified = git(top, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{args.since}^{{commit}}")
    if verified.returncode != 0:
        return could_not(f"--since {args.since!r} names no commit (fetch it, or name another)")
    since = verified.stdout.strip()
    if args.paths:
        changed = [Path(os.path.relpath(Path(path).resolve(), top)).as_posix() for path in args.paths]
    else:
        listed = git(top, "diff", "--name-only", "-z", since, "--", "*.md")
        if listed.returncode != 0:
            return could_not(f"git diff failed ({listed.stderr.strip()})")
        changed = [path for path in listed.stdout.split("\0") if path]

    lost = 0
    before_texts, after_texts = {}, {}
    for path in changed:
        held = git(top, "ls-tree", "--name-only", "-z", since, "--", path)
        if held.returncode != 0:
            return could_not(f"git ls-tree failed for {path} ({held.stderr.strip()})")
        before = git(top, "show", f"{since}:{path}") if held.stdout.strip("\0") else None
        if before is not None and before.returncode != 0:
            return could_not(f"git show failed for {path} ({before.stderr.strip()})")
        try:
            after = (top / path).read_text(encoding="utf-8")
        except FileNotFoundError:
            after = None
        if after is not None:
            after_texts[path] = after
        if before is None:
            continue  # new file
        before_texts[path] = before.stdout
        if after is None:
            print(f"DELETED FILE  {path}")
            lost += 1
            continue
        remaining = headings(after)
        for heading in headings(before.stdout):
            if heading in remaining:
                remaining.remove(heading)
            else:
                lost += 1
                print(f"LOST  {path}  {heading}")
    print(f"{len(changed)} files checked, {lost} headings lost")
    if args.claims:
        gone = lost_claims(before_texts, after_texts)
        for kind, token, n, paths in gone:
            print(f"LOST {kind}  {token}  x{n}  (was in {', '.join(paths)})")
        print(f"{sum(n for _, _, n, _ in gone)} ids, link targets and numbers lost")
        lost += len(gone)
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main())
