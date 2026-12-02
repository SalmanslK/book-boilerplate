"""
Requirements deltas: every change to a live requirements Doc between two weekly captures, kept inside
the source's own folder, for `book requirements delta` and `book requirements reconcile`.

Why: `requirements/` is read-only and a source is captured as a new `V<n>` at most once a week
(requirements/read-me.txt, Cadence). The client's Doc moves more often than that. A delta records one
move — the text that changed since the last capture or delta, and the comment threads new or replied to —
so the Book can follow it the same day, without a new version. The weekly capture then reconciles: the new
`V<n>` against the last delta, so what the week's deltas missed, or what the BA undid, is seen.

Layout, under a source's folder (requirements/fsd/ by default):

    deltas/<YYYY>-W<ww>/<YYYY-MM-DD HHMM> - delta.md                     what moved, and when (UTC)
    deltas/<YYYY>-W<ww>/<YYYY-MM-DD HHMM> - text.txt                     the Doc's text then, when it moved
    deltas/<YYYY>-W<ww>/<YYYY-MM-DD HHMM> - reconciled into V<n>.md      the weekly capture, against the deltas

Every file is written once and never edited, like a `V<n>`; no move, no file. A delta's text is the base
the next delta is compared with, so each delta holds only what is new since the one before. None of these
is a capture (snapshots.is_snapshot): they never take the week's capture.

Standard library only.
"""
from __future__ import annotations

import datetime
import difflib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

FOLDER = "deltas"
STAMP_FORMAT = "%Y-%m-%d %H%M"
STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{4}) - ")
DELTA_SUFFIX = " - delta.md"
TEXT_SUFFIX = " - text.txt"
RECONCILED = re.compile(r" - reconciled into V(\d+)\.md$")
REVISION = re.compile(r" - V(\d+)\.pdf$")
HEADING = re.compile(r"^(\d+(?:\.\d+)+)\.?\s+(\S.*)$")
PAGE_NUMBER = re.compile(r"^\s*(?:page\s+)?\d+(?:\s+of\s+\d+)?\s*$", re.IGNORECASE)
COMPARED_WITH = re.compile(r"^- \*\*Compared with:\*\* V(\d+)\b", re.MULTILINE)
THREADS_THROUGH = re.compile(r"^- \*\*Threads read through:\*\* (\S+)", re.MULTILINE)
PDFTOTEXT_SECONDS = 120
# On PATH first; Git for Windows ships one where PATH often does not reach.
GIT_PDFTOTEXT = r"C:\Program Files\Git\mingw64\bin\pdftotext.exe"


class DeltaError(Exception):
    """A delta could not be worked out — never a reason to report "no change"."""


@dataclass(frozen=True)
class Delta:
    path: Path  # the delta.md
    stamp: str  # "YYYY-MM-DD HHMM", UTC
    base: int  # the V<n> it was compared with: the newest capture when it was taken
    threads_through: str  # the newest comment-thread time it read, "" when it read none
    text: Path | None  # its text.txt, when the text moved


def stamp_of(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime(STAMP_FORMAT)


def week_folder(moment: datetime.datetime) -> str:
    """The ISO week, Monday to Sunday — the weekly rule's week: `2026-W49`."""
    year, week, _ = moment.astimezone(datetime.timezone.utc).date().isocalendar()
    return f"{year}-W{week:02d}"


def revisions(folder: Path) -> list[tuple[int, Path]]:
    """Every `… - V<n>.pdf` in the folder, oldest first, compared as numbers (V9 below V13)."""
    found = [(int(m.group(1)), path) for path in folder.glob("*.pdf") if (m := REVISION.search(path.name))]
    return sorted(found)


def all_deltas(folder: Path) -> list[Delta]:
    """Every delta under `folder/deltas/`, oldest first."""
    found = []
    for path in sorted((folder / FOLDER).glob(f"*/*{DELTA_SUFFIX}")):
        match = STAMP.match(path.name)
        if not match:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        base = COMPARED_WITH.search(text)
        through = THREADS_THROUGH.search(text)
        text_file = path.with_name(match.group(1) + TEXT_SUFFIX)
        found.append(Delta(path, match.group(1), int(base.group(1)) if base else -1,
                           through.group(1) if through and through.group(1) != "none" else "",
                           text_file if text_file.is_file() else None))
    return sorted(found, key=lambda d: d.stamp)


def reconciled(folder: Path) -> set[int]:
    """The versions a reconcile record exists for."""
    return {int(m.group(1)) for path in (folder / FOLDER).glob("*/*.md") if (m := RECONCILED.search(path.name))}


def pending(folder: Path, version: int) -> list[Delta]:
    """The deltas taken against `version`: the moves since that capture, not yet in a newer one."""
    return [delta for delta in all_deltas(folder) if delta.base == version]


def pdftotext() -> str:
    tool = shutil.which("pdftotext") or (GIT_PDFTOTEXT if os.path.isfile(GIT_PDFTOTEXT) else "")
    if not tool:
        raise DeltaError("pdftotext is not installed (Git for Windows ships one; poppler-utils elsewhere): "
                         "the standard library cannot read the FSD's text.")
    return tool


def pdf_text(pdf: Path) -> list[str]:
    """The PDF's text as `fsd_diff.py` reads it (`pdftotext -raw`), normalised by `normalise`."""
    try:
        done = subprocess.run([pdftotext(), "-raw", "-enc", "UTF-8", str(pdf), "-"], capture_output=True,
                              timeout=PDFTOTEXT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DeltaError(f"pdftotext could not read {pdf.name}: {error}") from None
    if done.returncode != 0:
        raise DeltaError(f"pdftotext could not read {pdf.name}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return normalise(done.stdout.decode("utf-8", "replace"))


def normalise(text: str) -> list[str]:
    """
    The lines worth comparing: page breaks, blank lines and bare page numbers dropped, spaces collapsed.
    Two exports of the same Doc text then compare equal, whatever page a paragraph fell on.
    """
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\f", "\n").split("\n"):
        line = " ".join(raw.split())
        if line and not PAGE_NUMBER.match(line):
            lines.append(line)
    return lines


def read_text(path: Path) -> list[str]:
    return normalise(path.read_text(encoding="utf-8", errors="replace"))


@dataclass(frozen=True)
class TextChange:
    diff: list[str]  # a unified diff, old → new
    added: int
    removed: int
    sections: list[str]  # the headings the changes fall under, in the new text's order


def compare(old: list[str], new: list[str], old_name: str, new_name: str) -> TextChange | None:
    """What changed from `old` to `new`; None when the text is the same."""
    if old == new:
        return None
    diff = list(difflib.unified_diff(old, new, old_name, new_name, n=2, lineterm=""))
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    added = removed = 0
    sections: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        added += j2 - j1
        removed += i2 - i1
        heading = (section_at(new, j1) if j2 > j1 else "") or section_at(old, i1)
        if heading not in sections:
            sections.append(heading)
    return TextChange(diff, added, removed, sections)


def section_at(lines: list[str], index: int) -> str:
    """The numbered heading a line falls under ("2.3 Login"); "(before the first numbered heading)" else."""
    for line in reversed(lines[:min(index, len(lines) - 1) + 1] if lines else []):
        match = HEADING.match(line)
        if match:
            return f"{match.group(1)} {match.group(2)}"[:100]
    return "(before the first numbered heading)"


# ------------------------------------------------------------------ comment threads


def from_connector(data: dict) -> list[dict]:
    """
    The Drive connector's `read_file_content(includeComments=true)` JSON
    (`{commentThreads: [{commentId, status, headPost, replies}]}`) in the Drive API's shape, which
    `render_threads` reads.
    """
    threads = []
    for thread in data.get("commentThreads") or []:
        head = thread.get("headPost") or {}
        replies = [{"author": {"displayName": r.get("authorName", "?")}, "content": r.get("content", ""),
                    "modifiedTime": r.get("modifiedTime", "")} for r in thread.get("replies") or []]
        touched = max([head.get("modifiedTime", ""), *[r["modifiedTime"] for r in replies]])
        threads.append({"id": thread.get("commentId", ""), "resolved": thread.get("status") == "RESOLVED",
                        "createdTime": head.get("createdTime") or head.get("modifiedTime", ""),
                        "modifiedTime": touched, "author": {"displayName": head.get("authorName", "?")},
                        "content": head.get("content", ""),
                        "quotedFileContent": {"value": head.get("quotedText") or head.get("anchorText") or ""},
                        "replies": replies})
    return threads


def threads_since(threads: list[dict], through: str) -> list[dict]:
    """The threads created or replied to after `through` (an RFC 3339 time); all of them when it is ""."""
    return sorted((t for t in threads if not through or t.get("modifiedTime", "") > through),
                  key=lambda t: t.get("modifiedTime", ""))


def render_threads(threads: list[dict]) -> list[str]:
    lines = []
    for thread in threads:
        state = "Resolved" if thread.get("resolved") else "Open"
        lines.append(f"### {state} · {thread.get('modifiedTime', '')} · `{thread.get('id', '')}`")
        quoted = ((thread.get("quotedFileContent") or {}).get("value") or "").strip()
        if quoted:
            lines.append("> " + quoted.replace("\n", "\n> "))
        lines.append(f"\n**{(thread.get('author') or {}).get('displayName', '?')}:** {thread.get('content', '').strip()}")
        for reply in thread.get("replies") or []:
            body = reply.get("content", "").strip() or f"*({reply.get('action', 'no text')})*"
            lines.append(f"- **{(reply.get('author') or {}).get('displayName', '?')}** "
                         f"({reply.get('modifiedTime', '')}): {body}")
        lines.append("")
    return lines


# ------------------------------------------------------------------ the files


def render_delta(stamp: str, source: str, base: int, base_name: str, modified: str, change: TextChange | None,
                 text_checked: bool, threads: list[dict] | None, threads_through: str) -> str:
    """The delta record: what moved since `base_name` (the V<n>, or the delta before), and the threads."""
    lines = [f"# {source} delta — {stamp} UTC", "",
             "> Written once by `book requirements delta --save`; never edited. The client's Doc moved after our "
             "newest capture: this records the move, so the Book can follow it before the weekly capture "
             "reconciles it. Where a comment and the text disagree, the text wins and the difference is a question.",
             "",
             f"- **Compared with:** V{base} — the text as of {base_name}",
             f"- **Doc modifiedTime:** {modified or 'not read'}",
             f"- **Text:** " + ("not checked" if not text_checked else "unchanged" if change is None else
                                f"changed — +{change.added} / -{change.removed} lines; the Doc's text now is "
                                f"`{stamp}{TEXT_SUFFIX}`"),
             f"- **Threads read through:** {threads_through or 'none'}",
             f"- **Threads new or replied to:** " + ("not checked" if threads is None else str(len(threads))), ""]
    if change is not None:
        lines += ["## Sections the text changed in", "", *[f"- {s}" for s in change.sections], "",
                  "## Text diff", "", "```diff", *change.diff, "```", ""]
    if threads:
        lines += ["## Comment threads new or replied to", "", *render_threads(threads)]
    return "\n".join(lines).rstrip() + "\n"


def render_reconcile(stamp: str, source: str, previous: int, version: int, deltas: list[Delta],
                     commits: dict[str, list[str]], residual: TextChange | None, last_name: str) -> str:
    lines = [f"# {source} V{version} reconciled with the deltas since V{previous} — {stamp} UTC", "",
             "> Written once by `book requirements reconcile --save` after the weekly capture; never edited.", "",
             f"- **Captured:** V{version}", f"- **Deltas since V{previous}:** {len(deltas)}",
             f"- **V{version} against the last delta's text ({last_name}):** "
             + ("the same — every change in it was seen mid-week" if residual is None else
                f"differs — +{residual.added} / -{residual.removed} lines, below"), "",
             "## The deltas, and the commits that carried them", ""]
    for delta in deltas:
        rel = f"{delta.path.parent.name}/{delta.path.name}"
        lines.append(f"- `{rel}`")
        lines += [f"  - {commit}" for commit in commits.get(delta.stamp, [])] or \
                 ["  - no commit on the base branch names this delta's stamp — check by hand what carried it"]
    lines.append("")
    if residual is not None:
        lines += [f"## In V{version} but not in the last delta — missed mid-week, or undone by the BA", "",
                  *[f"- {s}" for s in residual.sections], "", "```diff", *residual.diff, "```", ""]
    return "\n".join(lines).rstrip() + "\n"


def write_once(path: Path, text: str) -> None:
    """A new file only: a requirements record is never overwritten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        raise DeltaError(f"{path.name} already exists — a requirements record is never overwritten.") from None
