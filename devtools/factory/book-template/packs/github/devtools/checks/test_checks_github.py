"""
Self-tests for the github pack's check, beside the Book's own in test_checks.py (whose helpers they use).
`book init` copies this file in with the pack:

    python3 devtools/checks/run-self-tests.py devtools/checks
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_checks import HERE, load, run_main, setUpModule, tearDownModule  # noqa: E402,F401

check_workflow = load("check-workflow")

GOOD = """name: book
on:
  pull_request:
  workflow_dispatch:
jobs:
  book:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - run: echo hi
  tests:
    runs-on: ubuntu-latest
    timeout-minutes: 90  # a long one
    steps:
      - run: echo hi
"""


class WorkflowTests(unittest.TestCase):
    def test_a_workflow_with_limits_and_no_push_trigger_passes(self):
        self.assertEqual(check_workflow.problems(GOOD), [])

    def test_a_job_with_no_time_limit_fails_and_is_named(self):
        found = check_workflow.problems(GOOD.replace("    timeout-minutes: 20\n", ""))
        self.assertEqual(len(found), 1)
        self.assertIn("job `book` has no `timeout-minutes`", found[0])

    def test_a_limit_over_the_most_fails(self):
        found = check_workflow.problems(GOOD.replace("timeout-minutes: 90", "timeout-minutes: 360"))
        self.assertIn("job `tests` allows 360 minutes", found[0])

    def test_a_bare_push_trigger_fails_but_a_filtered_one_passes(self):
        bare = GOOD.replace("  pull_request:\n", "  push:\n  pull_request:\n")
        self.assertIn("every push", check_workflow.problems(bare)[0])
        filtered = GOOD.replace("  pull_request:\n", "  push:\n    branches: [dev]\n  pull_request:\n")
        self.assertEqual(check_workflow.problems(filtered), [])

    def test_a_workflow_it_cannot_read_fails_rather_than_passes(self):
        self.assertIn("no `jobs:` block", check_workflow.problems("name: x\non: pull_request\n")[0])
        self.assertIn("holds no job", check_workflow.problems("jobs:\n  # none\nname: x\n")[0])

    def test_the_workflow_the_pack_installs_passes_its_own_check(self):
        workflow = HERE.parents[1] / ".github/workflows/book.yml"
        if not workflow.is_file():
            self.skipTest("this project keeps its own workflow")
        self.assertEqual(check_workflow.problems(workflow.read_text(encoding="utf-8"), "book.yml"), [])

    def test_with_no_argument_the_books_workflow_is_checked_and_a_projects_own_only_when_listed(self):
        # A project's own ci.yml sits beside book.yml (Book D182): it is the project's, so it is read only when
        # `[checks] workflow_files` lists it. The pre-commit hook and the Book's workflow run this with no argument.
        folder = Path(__import__("tempfile").mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        (folder / ".github/workflows").mkdir(parents=True)
        (folder / ".github/workflows/book.yml").write_text(GOOD, encoding="utf-8")
        (folder / ".github/workflows/ci.yml").write_text(GOOD.replace("    timeout-minutes: 20\n", ""), encoding="utf-8")
        was, check_workflow.ROOT = check_workflow.ROOT, folder
        try:
            code, out = run_main(check_workflow.main, [])
        finally:
            check_workflow.ROOT = was
        self.assertEqual(code, 0, out)
        self.assertIn("1 workflow file(s)", out)
        self.assertEqual(
            [p.name for p in check_workflow.workflow_files(folder)], ["book.yml"])
        # Listed, the project's own workflow is held to the same limits.
        factory = HERE.parents[1] / "devtools" / "factory"
        (folder / "devtools/factory").mkdir(parents=True)
        for name in ("book_config.py", "book-defaults.toml"):
            (folder / "devtools/factory" / name).write_bytes((factory / name).read_bytes())
        (folder / "devtools/factory/factory.toml").write_text(
            '[checks]\nworkflow_files = [".github/workflows/book.yml", ".github/workflows/ci.yml"]\n', encoding="utf-8")
        was, check_workflow.ROOT = check_workflow.ROOT, folder
        try:
            code, out = run_main(check_workflow.main, [])
        finally:
            check_workflow.ROOT = was
        self.assertEqual(code, 1, out)
        self.assertIn("ci.yml: job `book` has no `timeout-minutes`", out)

    def test_the_command_reports_and_exits(self):
        folder = Path(__import__("tempfile").mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        good, bad = folder / "good.yml", folder / "bad.yml"
        good.write_text(GOOD, encoding="utf-8")
        bad.write_text(GOOD.replace("    timeout-minutes: 20\n", ""), encoding="utf-8")
        self.assertEqual(run_main(check_workflow.main, [str(good)])[0], 0)
        code, out = run_main(check_workflow.main, [str(bad)])
        self.assertEqual(code, 1)
        self.assertIn("no `timeout-minutes`", out)


if __name__ == "__main__":
    unittest.main()
