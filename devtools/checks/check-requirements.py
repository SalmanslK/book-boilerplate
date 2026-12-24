#!/usr/bin/env python3
r"""
The requirements register against the source, without running anything: CI's, ci-local.sh's and `book verify`'s.

check-book holds the register's shape at every commit (requirements_register.problems). This holds what the shape
cannot show:

- **Each VERIFIED row's tests exist.** Every name in its Tests cell is found in a tracked file outside docs/ and
  requirements/: a test's name as a whole word (the part after `::`, or after the last `.` of `Class.Method`), a
  path as a file. A renamed or deleted test leaves the row claiming a proof that is gone.
- **Every id a test tag names is a row.** `[requirements] test_tags` are regular expressions whose first group is
  a requirement id, read in the `test_tag_files` globs; the dotnet pack sets `[Trait("Requirement", "<id>")]` over
  tests/**/*.cs. A tag naming no row traces a test to nothing.
- **Every id a plan or a defect names is a row.** An id is `[requirements] id_prefix` followed by a word holding a
  digit (`FSD-ACC-01`), in docs/plans/*.md and docs/defects.md.

A register converted from an old audit (requirements_register.CONVERTED) warns rather than fails for its own rows,
as check-book does. No register yet (no docs/requirements/*.md): nothing to check, said so, exit 0.

    python devtools/checks/check-requirements.py

Exits 1 on a finding, or when it could not check (a git command failed, a tag pattern that is not a valid
expression). Python 3.11+, standard library only.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import requirements_register as register  # noqa: E402  (it puts devtools/factory on the path)
import book_config  # noqa: E402

NAME = "check-requirements"
NOT_SOURCE = ("docs/", "requirements/")
EMPTY = ("", "—", "-", "–")
SPLIT = re.compile(r"\s*(?:,|;|<br\s*/?>)\s*")
# A Tests cell's name is a file when it ends in a source file's extension; `ThingTests.Run` is a class and a method.
EXTENSIONS = {"py", "cs", "fs", "vb", "ts", "tsx", "js", "jsx", "mjs", "java", "kt", "go", "rb", "php", "rs", "swift",
              "feature", "sql", "sh", "ps1"}
WORD = re.compile(r"^[A-Za-z_]\w*$")
ID_DOCS = ("docs/defects.md",)
ID_GLOB = "docs/plans/*.md"


class CouldNotCheck(Exception):
    pass


def tracked(root: Path) -> list[str]:
    done = subprocess.run(["git", "-c", "core.quotePath=false", "ls-files", "-z"], cwd=root, capture_output=True)
    if done.returncode != 0:
        raise CouldNotCheck("git ls-files failed: " + done.stderr.decode("utf-8", "replace").strip())
    return [p for p in done.stdout.decode("utf-8").split("\0") if p]


def glob_regex(glob: str) -> re.Pattern:
    """A glob over a repository path: `**/` any folders (none included), `*` within one name, `?` one character."""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def test_names(cell: str) -> list[str]:
    """The names a Tests cell gives: `a.py::test_x, ThingTests.Create` → ["a.py::test_x", "ThingTests.Create"]."""
    names = []
    for part in SPLIT.split(cell.strip()):
        part = part.strip().strip("`*").strip()
        if part and part not in EMPTY:
            names.append(part)
    return names


def is_file(name: str) -> bool:
    return "." in name and name.rsplit(".", 1)[1].lower() in EXTENSIONS and not name.endswith(".")


def found(name: str, paths: set[str], words: set[str], names: set[str] | None = None) -> bool:
    """
    Whether a test the register names is in the source: a path as a tracked file (a bare file name as any tracked
    file's name, in `names`), a test's name as a whole word.
    """
    if "::" in name:
        path, _, rest = name.partition("::")
        if path and path not in paths:
            return False
        name = rest.split("::")[-1]
    name = name.split("(")[0].strip()
    if is_file(name):
        return name in paths if "/" in name else name in (names or {p.rsplit("/", 1)[-1] for p in paths})
    last = name.rsplit(".", 1)[-1] if "." in name else name
    if WORD.match(last):
        return last in words
    return name in paths


def id_pattern(prefix: str) -> re.Pattern | None:
    """An id as plans and defects write it: the prefix, then a word with a digit in it."""
    if not prefix:
        return None
    return re.compile(rf"(?<![\w-]){re.escape(prefix)}[\w.-]*\d[\w.-]*")


def check(root: Path, config: dict | None = None) -> tuple[list[str], list[str], str]:
    """(failures, warnings, what was checked); `config` is the merged settings, read from `root` when not given."""
    files = register.files(root)
    if not files:
        return [], [], "no register (docs/requirements/*.md) yet - nothing to check"
    reg = register.read(root)
    rows = [r for r in reg.rows if not r.untraced]
    ids = {r.cells["Id"].strip("*` ") for r in rows}
    config = book_config.load(root) if config is None else config
    settings = config.get("requirements") or {}
    prefix = str(settings.get("id_prefix") or "")
    paths = tracked(root)
    pathset = set(paths)
    filenames = {p.rsplit("/", 1)[-1] for p in paths}
    failures: list[str] = []
    warnings: list[str] = []

    # The words of the source: every identifier in a tracked text file outside the documents.
    words: set[str] = set()
    for rel in paths:
        if rel.startswith(NOT_SOURCE) or rel.endswith(".md"):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        words.update(re.findall(r"[A-Za-z_]\w*", text))

    verified = 0
    for row in rows:
        if register.status_word(row.cells["Status"]) != "VERIFIED":
            continue
        verified += 1
        ident = row.cells["Id"].strip("*` ")
        missing = [n for n in test_names(row.cells.get("Tests", "")) if not found(n, pathset, words, filenames)]
        if missing:
            message = (f"{row.file}:{row.line}: {ident} is VERIFIED by {', '.join(missing)}, which no tracked "
                       "file outside docs/ holds - renamed or deleted? Name the test that proves it, or set the "
                       "row back to BUILT")
            (warnings if row.file in reg.converted else failures).append(message)

    tagged = 0
    patterns = settings.get("test_tags") or []
    globs = [glob_regex(g) for g in settings.get("test_tag_files") or []]
    if patterns and globs:
        try:
            compiled = [re.compile(p) for p in patterns]
        except re.error as error:
            raise CouldNotCheck(f"[requirements] test_tags holds a pattern that is not valid: {error}") from error
        for rel in paths:
            if not any(g.match(rel) for g in globs):
                continue
            try:
                lines = (root / rel).read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(lines, 1):
                for pattern in compiled:
                    for match in pattern.finditer(line):
                        tagged += 1
                        ident = (match.group(1) if pattern.groups else match.group(0)).strip()
                        if ident not in ids:
                            failures.append(f"{rel}:{number}: a test is tagged with requirement {ident}, which "
                                            "no register row has")

    named = 0
    pattern = id_pattern(prefix)
    if pattern is not None:
        sources = sorted(p.relative_to(root).as_posix() for p in root.glob(ID_GLOB))
        sources += [rel for rel in ID_DOCS if (root / rel).is_file()]
        for rel in sources:
            for number, line in enumerate((root / rel).read_text(encoding="utf-8").splitlines(), 1):
                for match in pattern.finditer(line):
                    ident = match.group(0).rstrip(".-")
                    named += 1
                    if ident not in ids:
                        failures.append(f"{rel}:{number}: names requirement {ident}, which no register row has")

    said = (f"{len(rows)} row(s) in {len(files)} register file(s): {verified} VERIFIED, {tagged} test tag(s), "
            f"{named} id(s) named in plans and defects")
    return failures, warnings, said


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # an em dash in a finding on a Windows console (Book D45)
        sys.stderr.reconfigure(encoding="utf-8")
    if argv:
        print(__doc__.strip().split("\n\n")[0])
        print("Usage: python devtools/checks/check-requirements.py")
        return 2
    root = HERE.parents[1]
    try:
        failures, warnings, said = check(root)
    except (CouldNotCheck, book_config.ConfigError) as error:
        print(f"{NAME}: could not check - {error}")
        return 1
    for warning in warnings:
        print(f"{NAME} (a warning, not a failure): {warning}")
    for failure in failures:
        print(failure)
    if failures:
        print(f"{NAME}: {len(failures)} finding(s) in {said}.")
        return 1
    print(f"{NAME}: {said}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
