#!/usr/bin/env python3
"""
Close a fixed defect: move its row from docs/defects.md's *Open* table into the archive's table, and add the
one-line *Fixed* entry - without a session reading the whole archive (/book:raise, *Close a fixed defect*).

    python devtools/skills/close_defect.py D<n> --fixed-in "fix/D<n>-short-slug" --summary "what it was"
    python devtools/skills/close_defect.py D<n> --fixed-in "PR #<n>" --summary "what it was" --apply

Without --apply it prints the row as it will be archived and the *Fixed* line, and writes nothing. The row keeps
its words; it is mapped onto the archive table's own columns by their headers: Status becomes `Fixed`, Source goes
to *Found by* where the archive has that column instead, and *Fixed in* goes to its column, else to the end of the
Note. A run that finds the row already archived (an earlier run stopped between the two files) adds no second
archive row. Each file keeps its own line endings. Exit 1 when the id is not an open row; 2 when the files cannot
be read, a table is missing, or the row holds a pipe the table would split on.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ beside the Book's loader from a skill's run
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "factory"))
from book_config import table_cells as cells  # noqa: E402 - every tool splits a Book table row the same way

LEDGER = Path("docs/defects.md")
ARCHIVE = Path("docs/archive/defects-closed.md")


def code_span_pipe(line: str) -> bool:
    r"""Whether a pipe no backslash escapes sits inside backticks: the table splits on it when it renders, so the
    row's columns are not what its writer meant (escape it as `\|`)."""
    code, escaped = False, False
    for char in line:
        if char == "`" and not escaped:
            code = not code
        elif char == "|" and code and not escaped:
            return True
        escaped = char == "\\" and not escaped
    return False


def row_id(cell: str) -> str:
    """A row's id as written, with any bold or link around it taken off: `**D12**`, `[D12](#d12)`."""
    return re.sub(r"^\[(.*)\]\(.*\)$", r"\1", cell.strip().strip("*").strip()).strip("*").strip().upper()


def table_at(lines: list[str], header: int) -> tuple[list[str], int]:
    """The header's cells and the index of the table's last row."""
    end = header + 1
    while end + 1 < len(lines) and lines[end + 1].lstrip().startswith("|"):
        end += 1
    return cells(lines[header]), end


def first_table(lines: list[str], after: int = 0) -> int | None:
    """The first table headed `| Id |` from `after`, or None."""
    return next((i for i in range(after, len(lines)) if re.match(r"\s*\|\s*Id\s*\|", lines[i])), None)


def archived(row: dict[str, str], columns: list[str], fixed_in: str) -> str:
    out = []
    for column in columns:
        key = column.lower()
        if key == "status":
            out.append("Fixed")
        elif key == "fixed in":
            out.append(fixed_in)
        elif key == "found by":
            out.append(row.get("found by") or row.get("source") or "")
        elif key == "note" and "fixed in" not in [c.lower() for c in columns]:
            note = row.get("note", "").rstrip()
            if note and not note.endswith("."):
                note += "."
            out.append(f"{note} Fixed in {fixed_in}.".strip())
        else:
            out.append(row.get(key, ""))
    return "| " + " | ".join(out) + " |"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("id")
    parser.add_argument("--fixed-in", required=True, help="the fix's branch, PR or release")
    parser.add_argument("--summary", required=True, help="the Fixed line: what it was, in a few words")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    root, wanted = Path(args.root), args.id.strip().upper()
    try:
        ledger_raw = (root / LEDGER).read_bytes().decode("utf-8")
        archive_raw = (root / ARCHIVE).read_bytes().decode("utf-8")
    except OSError as error:
        print(f"close_defect: could not read the ledgers: {error}", file=sys.stderr)
        return 2
    ledger_crlf, archive_crlf = "\r\n" in ledger_raw, "\r\n" in archive_raw
    ledger = ledger_raw.replace("\r\n", "\n").split("\n")
    archive = archive_raw.replace("\r\n", "\n").split("\n")

    open_at = next((i for i, line in enumerate(ledger) if line.strip().lower() == "## open"), None)
    if open_at is None:
        print("close_defect: docs/defects.md has no `## Open` heading", file=sys.stderr)
        return 2
    # The Open section runs to the next `## ` heading, and may hold several tables: a ledger grouped by who
    # holds each defect has one per holder, under its own `### ` heading (Book D173).
    open_end = next((i for i in range(open_at + 1, len(ledger)) if ledger[i].startswith("## ")), len(ledger))
    header = first_table(ledger, open_at)
    if header is None or header >= open_end:
        print("close_defect: docs/defects.md has no `| Id |` table under `## Open`", file=sys.stderr)
        return 2
    found = None
    while header is not None and header < open_end:
        columns, end = table_at(ledger, header)
        found = next((i for i in range(header + 2, end + 1)
                      if [row_id(c) for c in cells(ledger[i])[:1]] == [wanted]), None)
        if found is not None:
            break
        header = first_table(ledger, end + 1)
    if found is None:
        print(f"close_defect: {wanted} is not a row in any of docs/defects.md's Open tables", file=sys.stderr)
        return 1
    if code_span_pipe(ledger[found]):
        print(f"close_defect: {wanted}'s row has a `|` inside backticks that no backslash escapes, so the table "
              "splits it into an extra column: write it as `\\|`, then run again", file=sys.stderr)
        return 2
    row = {c.lower(): v for c, v in zip(columns, cells(ledger[found]))}

    fixed_at = next((i for i, line in enumerate(archive) if line.strip().lower().startswith("## fixed")), 0)
    archive_header = first_table(archive, fixed_at)
    if archive_header is None:
        print("close_defect: docs/archive/defects-closed.md has no `| Id |` table", file=sys.stderr)
        return 2
    archive_columns, archive_end = table_at(archive, archive_header)
    # An earlier run that stopped after the archive was written: the row is there, and is not added twice.
    already = any([row_id(c) for c in cells(archive[i])[:1]] == [wanted]
                  for i in range(archive_header + 2, archive_end + 1))
    new_row = archived(row, archive_columns, args.fixed_in)
    fixed_line = f"- **{wanted}** — {args.summary.rstrip('.')}. Fixed in {args.fixed_in}."

    print(f"Archived row{' (already in the archive: not added again)' if already else ''}:\n{new_row}\n\n"
          f"Fixed line in docs/defects.md:\n{fixed_line}")
    if not args.apply:
        print("\nNothing written: run again with --apply.")
        return 0

    if not already:
        archive.insert(archive_end + 1, new_row)
    del ledger[found]
    if not any(ledger[i].lstrip().startswith("|") for i in range(header + 2, min(end, len(ledger)))):
        # The table keeps one row, so it stays a table.
        ledger.insert(header + 2, "| " + " | ".join(["*None open*"] + [""] * (len(columns) - 1)) + " |")
    number = int(re.sub(r"\D", "", wanted) or 0)
    fixed_heading = next((i for i, line in enumerate(ledger) if line.strip().lower() == "## fixed"), None)
    if fixed_heading is None:
        ledger += ["", "## Fixed", "", fixed_line]
    else:
        place = len(ledger)
        last_entry = fixed_heading
        for i in range(fixed_heading + 1, len(ledger)):
            if ledger[i].startswith("## "):
                place = i
                break
            match = re.match(r"- \*\*D(\d+)\*\*", ledger[i])
            if match:
                last_entry = i
                if int(match.group(1)) > number:
                    place = i
                    break
        else:
            place = last_entry + 1
        if place == len(ledger) or ledger[place].startswith("## "):
            place = last_entry + 1
        ledger.insert(place, fixed_line)

    def write(path: Path, lines: list[str], crlf: bool) -> None:
        text = "\n".join(lines)
        (root / path).write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    # The archive first: stopped between the two, the defect is archived and still open, never lost.
    write(ARCHIVE, archive, archive_crlf)
    write(LEDGER, ledger, ledger_crlf)
    print("\nWritten. Run `python devtools/checks/check-book.py`.")
    return 0


if __name__ == "__main__":
    # UTF-8 out, so an em dash prints on a Windows console's code page too (Book D45).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
