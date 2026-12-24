#!/usr/bin/env python3
"""
Holds a commit message to CLAUDE.md's rules, from `.githooks/commit-msg`:

- **No trailer lines** (CLAUDE.md, Git), but the attribution a person's own AI tool adds, which is theirs to keep
  or switch off. A project that wants none sets `[commits] attribution = "refuse"` in factory.toml; then, anywhere in the message,
  no `Co-Authored-By:` naming an AI or a bot, no "Generated with" line, no robot emoji — and no git
  trailer (`Signed-off-by:`, `Reviewed-by:`, `Change-Id:`, `X-Foo-Bar:` …), wherever it sits. Prose
  that happens to open with a word and a colon (`Note: this is prose.`, `Self-tests: 32 pass`) is not
  a trailer.
- **A fix names what it fixes** (CLAUDE.md, Features): on a `fix/*` branch the message carries the
  defect or question id, or the Jira key — `D379`, `Q201`, `PROJ-333`. The id pattern is `[checks]
  fix_id` in devtools/factory/factory.toml, plus `[jira] project`'s key when one is set. Merges and
  reverts are exempt.
- **The defect it names exists** (docs/CLAUDE.md, Defects): on a `fix/*` branch every D id the message
  names heads a row, a Fixed entry or an archived heading of docs/defects.md or its archive, as the commit
  holds them — the row is written the day the defect is confirmed, so it is there before its fix.

Everything below git's scissors line (`git commit -v` puts the diff there) is not the message, and
neither are `#` comment lines, except for attribution: `git commit -m` records them.

    python devtools/checks/check-commit-msg.py <message-file>

Exits 1 with the reason; git then refuses the commit, for a person and an AI session alike (the guard
refuses `--no-verify`, so the hook cannot be skipped).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
# The settings: factory.toml merged over the Book's defaults (devtools/factory/book_config.py).
_FACTORY = next((p / "devtools" / "factory" for p in Path(__file__).resolve().parents
                 if (p / "devtools" / "factory" / "book_config.py").is_file()), None)
if _FACTORY is not None:
    sys.path.insert(0, str(_FACTORY))
import book_config  # noqa: E402

SCISSORS = re.compile(r"^# -+ >8 -+$")
TOOLS = r"(claude|anthropic|copilot|chatgpt|gpt|openai|cursor|gemini|codex|devin|opencode|coderabbit|\bai\b|bot\b|\[bot\])"
# An address only a tool commits with, whatever name stands beside it (a model's, or none).
TOOL_ADDRESS = r"noreply@anthropic\.com"
# How a credit opens: a footer ("Generated with …"), or a trailer's key, which its colon tells from prose
# ("created-by columns hold the cursor").
CREDIT_VERB = r"(generated|assisted|written|authored|created|made)"
CREDIT_KEY = rf"(co-authored-by|{CREDIT_VERB}-(with|by))"
# A line that credits a tool: a co-author, or a "Generated with …" footer. Prose that mentions one
# mid-sentence ("the commit carried a Co-Authored-By: Claude trailer") is not attribution.
ATTRIBUTION = re.compile(
    rf"^\W*({CREDIT_VERB} (with|by)\b.*{TOOLS}"
    rf"|{CREDIT_KEY}\s*:.*{TOOLS})"
    rf"|🤖|{TOOL_ADDRESS}", re.I | re.M)
# Trailer keys git and the usual tools write. Matched case-insensitively.
KNOWN_TRAILERS = {
    "co-authored-by", "signed-off-by", "reviewed-by", "acked-by", "tested-by", "reported-by",
    "suggested-by", "helped-by", "requested-by", "cc", "change-id", "fixes", "closes",
    "refs", "see-also", "generated-by", "assisted-by", "on-behalf-of",
}
# The trailers an AI tool credits itself with, beside one whose key names the tool (`Claude-Session:`).
ATTRIBUTION_KEY = re.compile(CREDIT_KEY, re.I)
KEY = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):(\s|$)")
# A key of capitalised hyphenated words (`X-Foo-Bar`, `Change-Id`) is trailer-shaped whatever it says;
# a lower-case one (`Self-tests:`, `best-effort:`) is prose unless an identity follows it.
CAPITALISED_KEY = re.compile(r"^[A-Z][A-Za-z0-9]*(-[A-Z][A-Za-z0-9]*)+$")
HYPHENATED_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9]*(-[A-Za-z][A-Za-z0-9]*)+$")
IDENTITY = re.compile(r"<[^<>\s]+@[^<>\s]+>")
def fix_id_pattern(root: Path | None = None) -> re.Pattern:
    """`[checks] fix_id` (a defect or question id by default) or the `[jira] project` key's issue id."""
    config = {}
    try:
        config = book_config.load(root or Path(__file__).resolve().parents[2])
    except (OSError, ValueError):
        config = {}
    ids = str((config.get("checks") or {}).get("fix_id") or r"\b[DQ]\d+\b")
    key = str((config.get("jira") or {}).get("project") or "")
    if key:
        ids = rf"(?:{ids})|\b{re.escape(key)}-\d+\b"
    return re.compile(ids)


FIX_ID = fix_id_pattern()


def refuses_attribution(root: Path | None = None) -> bool:
    """`[commits] attribution`: "allow" (the default: the person's own tool settings decide) or "refuse". A setting
    that cannot be read, or is neither word, stops the check rather than pick one."""
    try:
        config = book_config.load(root or Path(__file__).resolve().parents[2])
    except (OSError, ValueError) as error:
        raise SystemExit(f"commit-msg: the settings could not be read: {error}")
    value = str((config.get("commits") or {}).get("attribution") or "allow")
    if value not in ("allow", "refuse"):
        raise SystemExit(f'commit-msg: [commits] attribution is {value!r}, not "allow" or "refuse"')
    return value == "refuse"


def credits_a_tool(line: str) -> bool:
    """An AI tool's own trailer: an attribution key crediting a tool by name (`Co-Authored-By: Claude ...`), or a
    key that names one (`Claude-Session: ...`). An address counts only when no person has it: one may work at
    openai.com."""
    match = KEY.match(line)
    if not match:
        return False
    key, value = match.group(1), line[match.end():]
    if not ATTRIBUTION_KEY.fullmatch(key):
        return bool(re.search(TOOLS, key, re.I))
    name = re.sub(r"<[^>]*>", "", value)
    return bool(re.search(TOOLS, name, re.I) or re.search(TOOL_ADDRESS, value, re.I))


def branch() -> str:
    """The branch being committed on; "" on a detached HEAD. A git that fails stops the check: read as "", the
    fix-branch id rule would quietly switch off. symbolic-ref answers before the first commit too."""
    out = subprocess.run(["git", "symbolic-ref", "--short", "-q", "HEAD"], capture_output=True, text=True)
    if out.returncode > 1:
        raise SystemExit(f"commit-msg: could not read the branch: {out.stderr.strip()}")
    return out.stdout.strip()


def message_lines(message: str, keep_comments: bool = False) -> list[str]:
    """The message as git will record it: cut at the scissors line, `#` comment lines dropped unless kept."""
    lines = []
    for line in message.splitlines():
        if SCISSORS.match(line):
            break
        if keep_comments or not line.startswith("#"):
            lines.append(line)
    return lines


def is_trailer(line: str) -> bool:
    match = KEY.match(line)
    if not match:
        return False
    key, value = match.group(1), line[match.end():]
    if key.lower() in KNOWN_TRAILERS or CAPITALISED_KEY.match(key):
        return True
    return bool(HYPHENATED_KEY.match(key) and IDENTITY.search(value))


LEDGERS = ("docs/defects.md", "docs/archive/defects-closed.md")
NAMED_DEFECT = re.compile(r"\bD(\d+)\b")
# Where a defect id is defined: the head of a ledger row, a Fixed entry, or an archived heading.
DEFINED_DEFECT = re.compile(r"^(?:\|\s*\*{0,2}D(\d+)\*{0,2}\s*\||- \*\*D(\d+)\*\*|#{2,4} D(\d+)\b)", re.M)


def ledger_ids(read) -> set[str] | None:
    """The D ids the ledger defines; `read(path)` gives a file's text or None. None when there is no ledger."""
    texts = [text for text in (read(rel) for rel in LEDGERS) if text is not None]
    if not texts:
        return None
    return {next(group for group in match.groups() if group) for text in texts for match in DEFINED_DEFECT.finditer(text)}


def git_text(revision: str, rel: str) -> str | None:
    """
    A file at a commit ("" for the index), or None when that commit does not hold it. A git that fails —
    a shallow clone without the object, a bad sha — stops the check: read as "no ledger", it would let
    every made-up id through.
    """
    listing = (["ls-tree", "--name-only", revision, "--", rel] if revision
               else ["ls-files", "--cached", "--", rel])
    listed = subprocess.run(["git", *listing], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if listed.returncode != 0:
        raise SystemExit(f"commit-msg: could not check the defect ids — `git {' '.join(listing)}` failed: "
                         f"{listed.stderr.strip()}")
    if not listed.stdout.strip():
        return None
    done = subprocess.run(["git", "show", f"{revision}:{rel}"], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    if done.returncode != 0:
        raise SystemExit(f"commit-msg: could not check the defect ids — `git show {revision}:{rel}` failed: "
                         f"{done.stderr.strip()}")
    return done.stdout


def staged_or_working(rel: str) -> str | None:
    """A ledger as this commit will hold it: staged, else the working copy."""
    staged = git_text("", rel)
    if staged is not None:
        return staged
    path = Path(__file__).resolve().parents[2] / rel
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


def problems(message: str, current_branch: str, defined: set[str] | None = None,
             refuse_attribution: bool = True) -> list[str]:
    """
    The message's breaches. `defined` is the D ids the ledger holds as the commit has it: on a fix branch
    every D id the message names must be one of them (docs/CLAUDE.md, Defects), so a typo or a row never
    written is found at the commit. None (no ledger) leaves that leg out. `refuse_attribution` is the project's
    `[commits] attribution`.
    """
    lines = message_lines(message)
    text = "\n".join(lines).strip()
    found = []
    # Attribution is read on the `#` lines too: `git commit -m` keeps them (its cleanup is "whitespace").
    if refuse_attribution and ATTRIBUTION.search("\n".join(message_lines(message, keep_comments=True))):
        found.append("it carries AI or tooling attribution — this project's commit messages name no tool "
                     "([commits] attribution)")
    trailers = [line for line in lines if is_trailer(line) and (refuse_attribution or not credits_a_tool(line))]
    if trailers:
        keys = ", ".join(sorted({line.split(":", 1)[0] for line in trailers}))
        found.append(f"it carries trailer lines ({keys}) — commit messages carry none (CLAUDE.md, Git)")
    subject = next((line for line in lines if line.strip()), "")
    exempt = subject.startswith(("Merge ", "Revert "))
    if current_branch.startswith("fix/") and not exempt and not FIX_ID.search(text):
        found.append(f"{current_branch} is a fix branch: name the D or Q id, or the Jira key, it fixes "
                     "(CLAUDE.md, Features)")
    if current_branch.startswith("fix/") and not exempt and defined is not None:
        missing = sorted({f"D{number}" for number in NAMED_DEFECT.findall(text)} - {f"D{n}" for n in defined},
                         key=lambda ident: int(ident[1:]))
        if missing:
            found.append(f"it names {', '.join(missing)}, which docs/defects.md and its archive do not hold — write "
                         "the defect's row first, the day it is confirmed (docs/CLAUDE.md, Defects)")
    return found


def commits_to_judge(revisions: str) -> list[str]:
    """
    The non-merge commits in a range that were made with this check in their tree: the hook would have
    run for them. Older ones came before the rule and are history, never rewritten (CLAUDE.md, Git).
    """
    listed = subprocess.run(["git", "rev-list", "--no-merges", revisions], capture_output=True, text=True)
    if listed.returncode != 0:
        raise SystemExit(f"commit-msg: could not list {revisions}: {listed.stderr.strip()}")
    rule = "devtools/checks/check-commit-msg.py"

    def held(sha: str) -> bool:
        # Missing only when git lists nothing; a git that cannot read the tree stops, never skips the commit.
        tree = subprocess.run(["git", "ls-tree", "--name-only", sha, "--", rule], capture_output=True, text=True)
        if tree.returncode != 0:
            raise SystemExit(f"commit-msg: could not read {sha[:10]}'s tree: {tree.stderr.strip()}")
        return bool(tree.stdout.strip())
    return [sha for sha in listed.stdout.split() if held(sha)]


def main() -> int:
    """
    `check-commit-msg.py <message-file>` — the commit-msg hook. `check-commit-msg.py --commits <range>` —
    CI, over a pull request's commits, so a clone without the hook (or without Python) is still held to it.
    """
    sys.stderr.reconfigure(encoding="utf-8")
    if len(sys.argv) == 3 and sys.argv[1] == "--commits":
        # A pull request build is a detached checkout on both hosts: its branch is in the host's own variable
        # (Bitbucket's BITBUCKET_BRANCH, GitHub's GITHUB_HEAD_REF), or the fix-branch id rule would quietly switch off.
        current = os.environ.get("BITBUCKET_BRANCH") or os.environ.get("GITHUB_HEAD_REF") or branch()
        failed = 0
        refuse = refuses_attribution()
        for sha in commits_to_judge(sys.argv[2]):
            logged = subprocess.run(["git", "log", "-1", "--format=%B", sha], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace")
            if logged.returncode != 0:
                raise SystemExit(f"commit-msg: could not read {sha[:10]}'s message: {logged.stderr.strip()}")
            message = logged.stdout
            defined = ledger_ids(lambda rel: git_text(sha, rel))
            for problem in problems(message, current, defined, refuse):
                failed += 1
                print(f"commit-msg: {sha[:10]} — {problem}", file=sys.stderr)
        return 1 if failed else 0
    if len(sys.argv) != 2:
        print("usage: check-commit-msg.py <message-file> | --commits <range>", file=sys.stderr)
        return 2
    message = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
    found = problems(message, branch(), ledger_ids(staged_or_working), refuses_attribution())
    for problem in found:
        print(f"commit-msg: refused — {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    # UTF-8 out, so an em dash prints on a Windows console's code page too (Book D45).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
