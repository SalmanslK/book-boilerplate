"""
Self-tests for the scripts the book plugin's skills run (the Book's own from 1.7.0): /book:sync-sources' heading_guard.py and id_status.py,
/book:raise's next_id.py.

    python devtools/checks/run-self-tests.py devtools/skills

The scripts read the project they run in, so each test builds a throwaway project with this Book's own
devtools/checks/ledger_ids.py. They came from the plugin in 1.7.0, which since its 1.0.0 ships no script. Standard library only; no network. Git runs with
no global or system config, so the developer's own identity, hooks and settings never reach a result.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LEDGER_IDS = ROOT / "devtools" / "checks" / "ledger_ids.py"
HEADING_GUARD = HERE / "heading_guard.py"
ID_STATUS = HERE / "id_status.py"
NEXT_ID = HERE / "next_id.py"
_saved_env: dict[str, str | None] = {}
_empty_config = tempfile.NamedTemporaryFile(delete=False)
_empty_config.close()


def setUpModule() -> None:
    open(_empty_config.name, "a").close()
    isolated = {"GIT_CONFIG_GLOBAL": _empty_config.name, "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CEILING_DIRECTORIES": str(Path(tempfile.gettempdir()).resolve()),
                "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}
    for key, value in isolated.items():
        _saved_env[key] = os.environ.get(key)
        os.environ[key] = value


def tearDownModule() -> None:
    for key, value in _saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    with contextlib.suppress(FileNotFoundError):
        os.unlink(_empty_config.name)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Repo:
    """A throwaway git repository."""

    def __init__(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        if done.returncode != 0:
            raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
        return done.stdout

    def write(self, rel: str, content: str | bytes, add: bool = True) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
        if add:
            self.git("add", "--", rel)
        return path

    def add_ledger_ids(self) -> None:
        self.write("devtools/checks/ledger_ids.py", LEDGER_IDS.read_bytes())

    def commit(self, message: str = "Change") -> None:
        self.git("commit", "-q", "--no-verify", "-m", message)

    def close(self) -> None:
        self._dir.cleanup()


class RepoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.close)


def run_main(function, *args, **kwargs) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = function(*args, **kwargs)
    return code, out.getvalue()


@contextlib.contextmanager
def working_directory(path: Path):
    before = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(before)


# ---------------------------------------------------------------- heading_guard

heading_guard = load("heading_guard", HEADING_GUARD)


class CloseDefectTests(unittest.TestCase):
    """close_defect.py moves an open row into the archive's own columns and adds the Fixed line in id order."""

    LEDGER = ("# Defects\n\n## Open\n\n| Id | Sev | Status | Type | Source | Defect | Where | Note |\n"
              "|---|---|---|---|---|---|---|---|\n"
              "| D7 | 🟡 | Open | bug | qa: T-1 | The total is wrong | `src/a.py` | found 2026-12-01 |\n\n"
              "## Fixed\n\n- **D3** — an old one. Fixed in v1.\n- **D9** — a later one. Fixed in v2.\n")
    ARCHIVE = ("# Closed\n\n## Fixed\n\n| Id | Sev | Status | Defect | Where | Found by | Note |\n"
               "|---|---|---|---|---|---|---|\n| D3 | 🔵 | Fixed | Old | `x` | dev | Fixed in v1. |\n")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "docs/archive").mkdir(parents=True)
        (self.root / "docs/defects.md").write_text(self.LEDGER, encoding="utf-8")
        (self.root / "docs/archive/defects-closed.md").write_text(self.ARCHIVE, encoding="utf-8")

    def close(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HERE / "close_defect.py"), "D7", "--fixed-in", "fix/D7-total",
                               "--summary", "the total was wrong", "--root", str(self.root), *extra],
                              capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    def test_without_apply_nothing_is_written(self):
        done = self.close()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("| D7 | 🟡 | Fixed | The total is wrong | `src/a.py` | qa: T-1 |", done.stdout)
        self.assertEqual((self.root / "docs/defects.md").read_text(encoding="utf-8"), self.LEDGER)

    def test_apply_moves_the_row_and_adds_the_line_in_id_order(self):
        self.assertEqual(self.close("--apply").returncode, 0)
        ledger = (self.root / "docs/defects.md").read_text(encoding="utf-8")
        archive = (self.root / "docs/archive/defects-closed.md").read_text(encoding="utf-8")
        self.assertNotIn("| D7 |", ledger)
        self.assertIn("*None open*", ledger)
        self.assertLess(ledger.index("**D3**"), ledger.index("**D7**"))
        self.assertLess(ledger.index("**D7**"), ledger.index("**D9**"))
        self.assertIn("found 2026-12-01. Fixed in fix/D7-total. |", archive)

    def test_an_id_that_is_not_open_is_refused(self):
        done = subprocess.run([sys.executable, str(HERE / "close_defect.py"), "D3", "--fixed-in", "x", "--summary", "y",
                               "--root", str(self.root)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 1)

    def test_a_bold_id_and_an_escaped_pipe_keep_the_columns(self):
        # Book D150: `\|` split a cell, and a bolded id was "not an open row".
        ledger = self.LEDGER.replace("| D7 |", "| **D7** |").replace("The total is wrong", r"The total a \| b is wrong")
        (self.root / "docs/defects.md").write_text(ledger, encoding="utf-8")
        done = self.close("--apply")
        self.assertEqual(done.returncode, 0, done.stderr)
        archive = (self.root / "docs/archive/defects-closed.md").read_text(encoding="utf-8")
        self.assertIn(r"| Fixed | The total a \| b is wrong | `src/a.py` | qa: T-1 |", archive)

    def test_a_pipe_inside_backticks_is_refused_not_shifted(self):
        # Book D161: the table splits on it when it renders, so the archived row's columns would move.
        ledger = self.LEDGER.replace("`src/a.py`", "`a | b`")
        (self.root / "docs/defects.md").write_text(ledger, encoding="utf-8")
        done = self.close("--apply")
        self.assertEqual(done.returncode, 2)
        self.assertIn("inside backticks", done.stderr)
        self.assertEqual((self.root / "docs/archive/defects-closed.md").read_text(encoding="utf-8"), self.ARCHIVE)

    def test_a_rerun_after_the_archive_was_written_adds_no_second_row(self):
        # Book D161: a run stopped between the two files left the row in both; the next one archived it again.
        archive = self.ARCHIVE + "| D7 | 🟡 | Fixed | The total is wrong | `src/a.py` | qa: T-1 | Fixed in x. |\n"
        (self.root / "docs/archive/defects-closed.md").write_text(archive, encoding="utf-8")
        done = self.close("--apply")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("already in the archive", done.stdout)
        written = (self.root / "docs/archive/defects-closed.md").read_text(encoding="utf-8")
        self.assertEqual(written.count("| D7 |"), 1)
        self.assertNotIn("| D7 |", (self.root / "docs/defects.md").read_text(encoding="utf-8"))

    def test_each_file_keeps_its_own_line_endings(self):
        (self.root / "docs/defects.md").write_bytes(self.LEDGER.replace("\n", "\r\n").encode("utf-8"))
        (self.root / "docs/archive/defects-closed.md").write_bytes(self.ARCHIVE.encode("utf-8"))
        self.assertEqual(self.close("--apply").returncode, 0)
        self.assertNotIn(b"\r\n", (self.root / "docs/archive/defects-closed.md").read_bytes())
        ledger = (self.root / "docs/defects.md").read_bytes()
        self.assertEqual(ledger.count(b"\n"), ledger.count(b"\r\n"))

    def test_a_row_in_a_later_holder_table_is_closed_there(self):
        # Book D173: a ledger grouped by holder has one table per person; only the first was searched.
        holders = ("# Defects\n\n## Open\n\n### Asad\n\n| Id | Sev | Status | Type | Source | Defect | Where | Note |\n"
                   "|---|---|---|---|---|---|---|---|\n"
                   "| D5 | 🔵 | Open | bug | dev | Another one | `src/b.py` | found 2026-11-30 |\n\n"
                   "### Sara\n\n| Id | Sev | Status | Type | Source | Defect | Where | Note |\n"
                   "|---|---|---|---|---|---|---|---|\n"
                   "| D7 | 🟡 | Open | bug | qa: T-1 | The total is wrong | `src/a.py` | found 2026-12-01 |\n\n"
                   "## Fixed\n\n- **D3** — an old one. Fixed in v1.\n")
        (self.root / "docs/defects.md").write_text(holders, encoding="utf-8")
        done = self.close("--apply")
        self.assertEqual(done.returncode, 0, done.stderr)
        ledger = (self.root / "docs/defects.md").read_text(encoding="utf-8")
        self.assertNotIn("| D7 |", ledger)
        self.assertIn("| D5 |", ledger)
        # The emptied table keeps a row, under its own heading; the other holder's table is untouched.
        self.assertLess(ledger.index("### Sara"), ledger.index("*None open*"))
        self.assertLess(ledger.index("*None open*"), ledger.index("## Fixed"))
        self.assertIn("| D7 | 🟡 | Fixed |", (self.root / "docs/archive/defects-closed.md").read_text(encoding="utf-8"))

    def test_a_table_after_the_open_section_is_not_searched(self):
        # The Fixed section or an archive note below `## Open` holds no open row, even in a table headed `| Id |`.
        ledger = self.LEDGER.replace("| D7 |", "| D8 |") + "\n## Notes\n\n| Id | Note |\n|---|---|\n| D7 | x |\n"
        (self.root / "docs/defects.md").write_text(ledger, encoding="utf-8")
        done = self.close("--apply")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not a row in any of", done.stderr)

    def test_a_ledger_with_no_table_is_refused_with_a_message(self):
        (self.root / "docs/archive/defects-closed.md").write_text("# Closed\n\n## Fixed\n\nNone yet.\n",
                                                                   encoding="utf-8")
        done = self.close()
        self.assertEqual(done.returncode, 2)
        self.assertIn("has no `| Id |` table", done.stderr)


class HeadingGuardClaimsTests(unittest.TestCase):
    """book:trim's Phase 5 relies on --claims for passages whose claims did not change."""

    BEFORE = ("Deleted users keep their email (D27, FSD-USERS-R04); see [the plan](plans/users.md).\n"
              "Lockout after 5 tries, 15 minutes.\n")

    def test_a_compression_that_keeps_every_claim_loses_nothing(self):
        after = "Deleted users keep their email (D27, FSD-USERS-R04; [plan](plans/users.md)). Lockout: 5 tries, 15 minutes.\n"
        self.assertEqual(heading_guard.lost_claims({"a.md": self.BEFORE}, {"a.md": after}), [])

    def test_a_dropped_id_link_or_number_is_lost_with_the_file_it_was_in(self):
        after = "Deleted users keep their email. Lockout after 5 tries.\n"
        lost = {(kind, token) for kind, token, _, paths in
                heading_guard.lost_claims({"a.md": self.BEFORE}, {"a.md": after}) if paths == ["a.md"]}
        self.assertEqual(lost, {("id", "D27"), ("id", "FSD-USERS-R04"), ("link", "plans/users.md"),
                                ("number", "15")})

    def test_a_passage_moved_into_another_changed_file_is_not_lost(self):
        before = {"a.md": self.BEFORE, "b.md": "# B\n"}
        after = {"a.md": "Moved to B.\n", "b.md": "# B\n\n" + self.BEFORE}
        self.assertEqual(heading_guard.lost_claims(before, after), [])

    def test_a_deleted_file_loses_its_claims(self):
        self.assertTrue(heading_guard.lost_claims({"a.md": self.BEFORE}, {}))

    def test_a_claim_held_twice_and_kept_once_is_lost_once(self):
        lost = heading_guard.lost_claims({"a.md": "D27 and D27\n"}, {"a.md": "D27\n"})
        self.assertEqual(lost, [("id", "D27", 1, ["a.md"])])


class HeadingGuardGitTests(unittest.TestCase):
    """heading_guard run for real: a ref it cannot read fails, and it reads every changed path from the root."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="heading-guard-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.invalid"],
                     ["config", "core.autocrlf", "false"]):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "two words.md").write_text("# Title\n\n## Kept\n\n## Gone\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "Base"], cwd=self.root, check=True, capture_output=True)

    def run_guard(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HEADING_GUARD), *args], cwd=cwd or self.root, capture_output=True,
                              text=True, encoding="utf-8", env=NO_BYTECODE)

    def test_a_ref_it_cannot_read_is_no_pass(self):
        done = self.run_guard("--since", "origin/never-fetched")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("0 headings lost", done.stdout)

    def test_the_ref_is_never_an_option(self):
        written = self.root / "written.txt"
        done = self.run_guard(f"--since=--output={written}")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertFalse(written.exists())

    def test_a_path_with_a_space_is_read_from_the_root_wherever_it_runs(self):
        (self.root / "docs" / "two words.md").write_text("# Title\n\n## Kept\n", encoding="utf-8")
        done = self.run_guard(cwd=self.root / "docs")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("LOST  docs/two words.md  ## Gone", done.stdout)


# ---------------------------------------------------------------- fsd_diff, fsd_comments

fsd_diff = load("fsd_diff", HERE / "fsd_diff.py")
fsd_comments = load("fsd_comments", HERE / "fsd_comments.py")


class FsdDiffTests(unittest.TestCase):
    LINES = ["Contents", "1 Introduction ........ 3", "2.1 Users ........ 4", "\f3", "1 Introduction", "Text.",
             "2.1 Users", "a", "b", "c", "2.2 Roles", "x"]

    def test_sections_measure_the_body_not_the_contents(self):
        spans = fsd_diff.sections(self.LINES)
        self.assertEqual(spans["2.1"], ("Users", 4))
        self.assertEqual(spans["2.2"], ("Roles", 2))  # a span counts its heading line

    def test_body_starts_at_the_last_introduction_and_drops_page_numbers(self):
        body = fsd_diff.body(self.LINES + ["  7  "])
        self.assertEqual(body[0], "1 Introduction")
        self.assertNotIn("  7  ", body)

    def test_a_diff_that_failed_is_no_empty_diff(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new = Path(folder) / "old.txt", Path(folder) / "new.txt"
            old.write_text("a\nb\n", encoding="utf-8")
            new.write_text("a\nc\n", encoding="utf-8")
            self.assertIn("+c", fsd_diff.body_diff(str(old), str(new)))
            self.assertEqual(fsd_diff.body_diff(str(old), str(old)), "")
            with self.assertRaises(SystemExit):
                fsd_diff.body_diff(str(old), str(Path(folder) / "missing.txt"))


class FsdCommentsTests(unittest.TestCase):
    THREAD = {"commentId": "c1", "status": "OPEN",
              "headPost": {"authorName": "BA", "modifiedTime": "2026-01-10T09:00:00Z", "content": "Why?"},
              "replies": [{"authorName": "Dev", "modifiedTime": "2026-01-20T10:00:00Z", "content": "Because."}]}

    def test_a_thread_is_as_recent_as_its_latest_reply(self):
        self.assertEqual(fsd_comments.last_touched(self.THREAD), "2026-01-20T10:00:00Z")

    def test_render_shows_the_question_and_each_reply(self):
        text = fsd_comments.render(self.THREAD)
        self.assertIn("### c1 [OPEN] BA", text)
        self.assertIn("Q: Why?", text)
        self.assertIn("-> Dev 2026-01-20T10:00: Because.", text)


# ---------------------------------------------------------------- Publish-FeGuidesToDrive.ps1

POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")


@unittest.skipUnless(POWERSHELL, "needs PowerShell, as the publisher itself does")
class DrivePublisherTests(unittest.TestCase):
    """The publisher parses, and its links carry no credential from the origin remote."""

    SCRIPT = HERE / "Publish-FeGuidesToDrive.ps1"

    def powershell(self, body: str) -> subprocess.CompletedProcess:
        # The script runs on load, so its functions are taken from its syntax tree, never run whole.
        prelude = ("$tokens = $null; $errors = $null; "
                   "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
                   f"'{self.SCRIPT}', [ref]$tokens, [ref]$errors); "
                   "if ($errors.Count) { $errors | ForEach-Object { Write-Output \"PARSE: $_\" }; exit 3 }; "
                   "$defs = $ast.FindAll({ $args[0] -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true); "
                   "foreach ($def in $defs) { . ([scriptblock]::Create($def.Extent.Text)) }; ")
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", prelude + body],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_the_script_parses(self):
        done = self.powershell("'ok'")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_origin_loses_its_credentials_and_ssh_becomes_https(self):
        cases = {"https://person@bitbucket.org/ws/repo.git": "https://bitbucket.org/ws/repo",
                 "https://person:app-password@bitbucket.org/ws/repo.git": "https://bitbucket.org/ws/repo",
                 "git@bitbucket.org:ws/repo.git": "https://bitbucket.org/ws/repo",
                 "ssh://git@bitbucket.org:22/ws/repo.git": "https://bitbucket.org/ws/repo",
                 "https://bitbucket.org/ws/repo": "https://bitbucket.org/ws/repo"}
        for origin, expected in cases.items():
            with self.subTest(origin):
                done = self.powershell(f"ConvertTo-BrowseUrl -Origin '{origin}'")
                self.assertEqual(done.stdout.strip(), expected, done.stderr)
        done = self.powershell("ConvertTo-BrowseUrl -Origin 'C:/repos/project'")
        self.assertNotEqual(done.returncode, 0, "a local path is no web address: the publish stops")

    def test_a_title_with_a_slash_is_named_as_rclone_names_it(self):
        # A '/' in a guide's title made rclone read a folder; it lists such a Doc with U+FF0F instead.
        # Compared as code points: the console's code page would print U+FF0F back as '/'.
        def named(call: str) -> str:
            done = self.powershell(f"(({call}).ToCharArray() | ForEach-Object {{ [int]$_ }}) -join ' '")
            self.assertEqual(done.returncode, 0, done.stderr)
            return "".join(chr(int(n)) for n in done.stdout.split())
        self.assertEqual(named("ConvertTo-RcloneName -Title 'Roles / Permissions'"), "Roles ／ Permissions")
        self.assertEqual(named("ConvertTo-StageFileName -Name 'Q&A: why? <a|b>'"),
                         "Q&A： why？ ＜a｜b＞")

    def test_the_fingerprint_follows_the_text(self):
        done = self.powershell("(Get-TextFingerprint -Text 'a') + ' ' + (Get-TextFingerprint -Text 'a') + ' ' + "
                               "(Get-TextFingerprint -Text 'b')")
        first, again, other = done.stdout.split()
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertRegex(first, r"^[0-9a-f]{12}$")

    def publisher_run(self, *args: str) -> tuple[Repo, Path, subprocess.CompletedProcess]:
        """The whole script, run in a throwaway project whose origin is a local folder and whose rclone is a fake."""
        repo = Repo()
        self.addCleanup(repo.close)
        beside = tempfile.TemporaryDirectory()
        self.addCleanup(beside.cleanup)
        outside = Path(beside.name).resolve()
        repo.write("devtools/book.py", "print('origin/main')\n")
        repo.commit()
        repo.git("init", "-q", "--bare", str(outside / "origin.git"))
        repo.git("remote", "add", "origin", str(outside / "origin.git"))
        repo.git("push", "-q", "origin", "main")
        (outside / "bin").mkdir()
        (outside / "bin" / "rclone.cmd").write_text("@exit /b 1\n", encoding="utf-8")
        fake = outside / "bin" / "rclone"
        fake.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
        fake.chmod(0o755)
        (outside / "worktrees").mkdir()
        env = {**os.environ, "PATH": str(outside / "bin") + os.pathsep + os.environ["PATH"]}
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                               str(self.SCRIPT), "-FolderId", "fake", "-Worktree",
                               "-WorktreeRoot", str(outside / "worktrees"), *args],
                              cwd=repo.root, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        return repo, outside, done

    def test_an_early_failure_shows_its_own_error_and_removes_the_worktree(self):
        # Book D216: the clean-up read a variable that is set only once the guides are staged.
        repo, _, done = self.publisher_run()
        said = " ".join((done.stdout + done.stderr).split())
        self.assertNotEqual(done.returncode, 0, said)
        self.assertIn("Publishing origin/main from the worktree", said)
        self.assertIn("Cannot turn the origin remote into a web address", said)
        self.assertEqual(repo.git("worktree", "list", "--porcelain").count("worktree "), 1, said)

    def test_a_what_if_run_ends_cleanly_and_creates_nothing(self):
        _, outside, done = self.publisher_run("-WhatIf")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(list((outside / "worktrees").iterdir()), [])


# ---------------------------------------------------------------- id_status

QUESTIONS = ("# Questions\n\n## Still open\n\n| Q | What |\n|---|---|\n| [Q1](#q1) | x |\n\n"
             "#### Q1 — Is it?\n\nAsked.\n\n## Superseded\n")
DEFECTS = ("# Defects\n\n## Open\n\n| Id | Sev | Status | Defect |\n|---|---|---|---|\n"
           "| D3 | 🔵 | Open | Still wrong |\n\n## Fixed\n\n"
           "- **D21** — the save broke when the folder was open; fixed. Fixed on `fix/D21-save`.\n")
CLOSED = "# Closed defects\n\n## Fixed\n\n| Id | Sev | Defect |\n|---|---|---|\n| D7 | 🔵 | Old one |\n"


# A script run here writes no __pycache__: in a test's temporary folder one raced its cleanup (Book D120).
NO_BYTECODE = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def id_status(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ID_STATUS), *args], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd, env=NO_BYTECODE)


class IdStatusTests(unittest.TestCase):
    """The skill's stale-citation pass: a fixed defect is a one-line entry under Fixed."""

    def run_on(self, citing: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            docs = Path(directory) / "docs"
            (docs / "archive").mkdir(parents=True)
            checks = Path(directory) / "devtools" / "checks"
            checks.mkdir(parents=True)
            shutil.copy(LEDGER_IDS, checks / "ledger_ids.py")
            (docs / "open-questions.md").write_text(QUESTIONS, encoding="utf-8")
            (docs / "defects.md").write_text(DEFECTS, encoding="utf-8")
            (docs / "archive" / "defects-closed.md").write_text(CLOSED, encoding="utf-8")
            (docs / "plan.md").write_text(citing, encoding="utf-8")
            done = id_status(directory)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_a_fixed_entry_or_an_archived_row_cited_as_open_is_flagged(self):
        out = self.run_on("The upload waits on D21, still open.\nAnd D7 remains open.\n")
        self.assertIn("plan.md:1  D21  closed, cited as open", out)
        self.assertIn("plan.md:2  D7  closed, cited as open", out)
        self.assertNotIn("defects.md:", out, "a defect's own Fixed entry is not a citation")
        self.assertIn("2 candidates", out)

    def test_an_open_defect_cited_as_fixed_is_flagged_and_a_true_citation_is_not(self):
        out = self.run_on("D3 is fixed now.\nD21 was fixed.\n")
        self.assertIn("plan.md:1  D3  open, cited as closed", out)
        self.assertIn("1 candidates", out)


class IdStatusProjectRootTests(RepoTestCase):
    """id_status.py reads the project it is run in: the git top level of where it is run."""

    def setUp(self) -> None:
        super().setUp()
        self.repo.write("docs/open-questions.md", QUESTIONS)
        self.repo.write("docs/defects.md", DEFECTS)
        self.repo.write("docs/archive/defects-closed.md", CLOSED)
        self.repo.write("docs/plan.md", "D3 is fixed now.\n")

    def test_run_from_a_subfolder_it_reads_the_project_at_the_git_top_level(self):
        self.repo.add_ledger_ids()
        done = id_status(cwd=self.repo.root / "docs")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("plan.md:1  D3  open, cited as closed", done.stdout)

    def test_a_project_without_ledger_ids_could_not_be_checked(self):
        done = id_status(cwd=self.repo.root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("could not check", done.stderr)
        self.assertIn("devtools/checks/ledger_ids.py", done.stderr)

    def test_outside_a_git_repository_it_could_not_be_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            done = id_status(cwd=Path(directory))
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("could not check", done.stderr)


# ---------------------------------------------------------------- next_id

class NextIdTests(RepoTestCase):
    """book:raise's next_id.py: the next D and Q free on every branch, never only the one checked out."""

    def setUp(self) -> None:
        super().setUp()
        self.next_id = load("next_id", NEXT_ID)
        self.repo.add_ledger_ids()
        self.repo.write("devtools/factory/factory.toml", 'base_ref = "main"\n')
        self.repo.write("docs/defects.md", "## Open\n\n| Id | Sev |\n|---|---|\n| D3 | 🔵 |\n\n## Fixed\n\n- **D2** — x.\n")
        self.repo.write("docs/open-questions.md", "## Still open\n\n#### Q2 · Default?\n")
        self.repo.commit()

    def test_the_highest_id_on_any_branch_or_the_working_tree_is_taken(self):
        self.repo.git("checkout", "-q", "-b", "fix/other")
        self.repo.write("docs/archive/defects-closed.md", "| **D5** | 🔵 | Fixed |\n")
        self.repo.commit()
        self.repo.git("checkout", "-q", "main")
        self.repo.write("docs/open-questions.md", "## Still open\n\n#### Q2 · Default?\n\n#### Q7 — New?\n", add=False)
        code, out = run_main(self.next_id.main, [str(self.repo.root)])
        self.assertEqual(0, code, out)
        self.assertIn("next D: D6  (highest D5, on fix/other)", out)
        self.assertIn("next Q: Q8  (highest Q7, on working tree)", out)

    def test_an_id_mentioned_loosely_does_not_count_and_ties_go_to_the_first_source(self):
        # A text whose loose bound (`D9` in prose) is high but whose ledger rows are not must not win.
        self.repo.git("checkout", "-q", "-b", "chore/notes")
        self.repo.write("docs/defects.md", "## Open\n\nSee D9 in the notes.\n\n| Id | Sev |\n|---|---|\n| D3 | 🔵 |\n")
        self.repo.commit()
        self.repo.git("checkout", "-q", "main")
        code, out = run_main(self.next_id.main, [str(self.repo.root)])
        self.assertEqual(0, code, out)
        self.assertIn("next D: D4  (highest D3, on main)", out)

    def test_the_ledgers_of_every_branch_are_read_in_one_batch(self):
        self.repo.git("checkout", "-q", "-b", "fix/other")
        self.repo.write("docs/archive/defects-closed.md", "| **D5** | 🔵 | Fixed |\n")
        self.repo.commit()
        self.repo.git("checkout", "-q", "main")
        blobs = self.next_id.read_blobs(self.repo.root, ["main:docs/defects.md", "fix/other:docs/archive/defects-closed.md",
                                                         "main:docs/archive/defects-closed.md", "nope:docs/defects.md"])
        self.assertEqual({"main:docs/defects.md", "fix/other:docs/archive/defects-closed.md"}, set(blobs))
        self.assertIn("| D3 |", blobs["main:docs/defects.md"])
        self.assertEqual("| **D5** | 🔵 | Fixed |\n", blobs["fix/other:docs/archive/defects-closed.md"])

    def test_a_base_that_is_not_here_stops_with_could_not_check(self):
        self.repo.write("devtools/factory/factory.toml", 'base_ref = "origin/dev"\n', add=False)
        code, out = run_main(self.next_id.main, [str(self.repo.root)])
        self.assertEqual(2, code)
        self.assertIn("fetch it first", out)
        self.repo.write("devtools/factory/factory.toml", "", add=False)
        code, out = run_main(self.next_id.main, [str(self.repo.root)])
        self.assertEqual(2, code)
        self.assertIn("sets no base_ref", out)

    def test_a_book_with_a_settings_loader_reads_the_base_through_it(self):
        # From Book 1.6 a value equal to the Book's default leaves factory.toml; the project's loader merges it back.
        self.repo.write("devtools/factory/factory.toml", "", add=False)
        self.repo.write("devtools/factory/book_config.py",
                        "def load(root):\n    return {'base_ref': 'main'}\n", add=False)
        self.assertEqual("main", self.next_id.base_ref(self.repo.root))
        self.repo.write("devtools/factory/book_config.py", "def load(root):\n    raise ValueError('bad')\n", add=False)
        with self.assertRaises(self.next_id.CouldNotCheck):
            self.next_id.base_ref(self.repo.root)

    def test_a_remote_and_its_head_are_read_once(self):
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.assertEqual([("refs/heads/main", "main"), ("refs/remotes/origin/main", "origin/main")],
                         self.next_id.refs(self.repo.root, "main"))

    def test_a_branch_is_read_by_its_full_name_where_a_tag_shares_its_short_name(self):
        # A tag fix/other on an older commit: the short name reads the tag, the full name the branch (Book D58).
        self.repo.git("tag", "fix/other")
        self.repo.git("checkout", "-q", "-b", "fix/other")
        self.repo.write("docs/archive/defects-closed.md", "| **D5** | 🔵 | Fixed |\n")
        self.repo.commit()
        self.repo.git("checkout", "-q", "main")
        code, out = run_main(self.next_id.main, [str(self.repo.root)])
        self.assertEqual(0, code, out)
        self.assertIn("next D: D6  (highest D5, on fix/other)", out)

    def test_with_no_argument_the_project_is_the_git_top_level_of_the_current_directory(self):
        with working_directory(self.repo.root / "docs"):
            code, out = run_main(self.next_id.main, [])
        self.assertEqual(0, code, out)
        self.assertIn("next D: D4  (highest D3, on main)", out)
        self.assertIn("next Q: Q3  (highest Q2, on main)", out)

    def test_a_project_without_ledger_ids_could_not_be_checked(self):
        self.repo.git("rm", "-q", "devtools/checks/ledger_ids.py")
        code, out = run_main(self.next_id.main, [str(self.repo.root)])
        self.assertEqual(2, code, out)
        self.assertIn("could not check", out)
        self.assertIn("devtools/checks/ledger_ids.py", out)

    def test_outside_a_git_repository_it_could_not_be_checked(self):
        with tempfile.TemporaryDirectory() as directory, working_directory(Path(directory)):
            code, out = run_main(self.next_id.main, [])
        self.assertEqual(2, code, out)
        self.assertIn("could not check", out)


class NoBytecodeTests(unittest.TestCase):
    """Book 1.7.6: a script the tests run imported a module from the test's temporary folder, Python wrote a
    __pycache__ there, and the folder's cleanup raced a scanner holding it (WinError 145, "not empty")."""

    def test_a_script_run_by_the_tests_leaves_no_bytecode_behind(self):
        folder = Path(tempfile.mkdtemp(prefix="skills-nobytecode-"))
        self.addCleanup(shutil.rmtree, folder, True)
        docs = folder / "docs"
        (docs / "archive").mkdir(parents=True)
        checks = folder / "devtools" / "checks"
        checks.mkdir(parents=True)
        shutil.copy(LEDGER_IDS, checks / "ledger_ids.py")
        (docs / "open-questions.md").write_text(QUESTIONS, encoding="utf-8")
        (docs / "defects.md").write_text(DEFECTS, encoding="utf-8")
        (docs / "archive" / "defects-closed.md").write_text(CLOSED, encoding="utf-8")
        done = id_status(str(folder))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(str(p.relative_to(folder)) for p in folder.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
