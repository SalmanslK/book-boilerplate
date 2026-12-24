"""Self-tests for check-requirements.py (the register against the source) and project-steps.sh ([hooks] ci_extra)."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_checks import find_sh  # noqa: E402

_spec = importlib.util.spec_from_file_location("check_requirements", HERE / "check-requirements.py")
check_requirements = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = check_requirements
_spec.loader.exec_module(check_requirements)

HEAD = "| Id | FSD | Requirement | Plan task | Tests | Status | Verified at | Note |\n|---|---|---|---|---|---|---|---|\n"
TRAIT = r'\bTrait\(\s*"Requirement"\s*,\s*"([^"]+)"\s*\)'


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class RegisterAgainstSource(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        git(self.root, "init", "-q")
        self.settings = {"requirements": {"id_prefix": "R-", "test_tags": [TRAIT], "test_tag_files": ["tests/**/*.cs"]}}

    def tearDown(self):
        self.folder.cleanup()

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        git(self.root, "add", rel)

    def register(self, rows: str, mark: str = "") -> None:
        self.write("docs/requirements/things.md", f"# Things\n\n{mark}\n\n{HEAD}{rows}")

    def run_check(self):
        return check_requirements.check(self.root, self.settings)

    def test_no_register_has_nothing_to_check(self):
        failures, warnings, said = self.run_check()
        self.assertEqual((failures, warnings), ([], []))
        self.assertIn("nothing to check", said)

    def test_verified_rows_whose_tests_exist_pass(self):
        self.write("tests/Things/ThingTests.cs", 'public class ThingTests {\n'
                   '  [Fact, Trait("Requirement", "R-01")] public void Create_Returns201() {}\n}\n')
        self.write("tests/test_things.py", "def test_lists_things():\n    pass\n")
        self.register("| R-01 | §1 | A | T1 | `ThingTests.Create_Returns201` | VERIFIED | abc 2026-12-01 | — |\n"
                      "| R-02 | §2 | B | T2 | `tests/test_things.py::test_lists_things`, `ThingTests` | VERIFIED | abc | — |\n"
                      "| R-03 | §3 | C | — | — | NOT_BUILT | — | — |\n")
        self.write("docs/plans/things.md", "Task 1 covers R-01 and R-02; R-03 is later.\n")
        failures, warnings, said = self.run_check()
        self.assertEqual((failures, warnings), ([], []), failures)
        self.assertIn("2 VERIFIED, 1 test tag(s), 3 id(s)", said)

    def test_a_verified_row_naming_a_test_that_is_gone_fails(self):
        self.write("tests/test_things.py", "def test_lists_things():\n    pass\n")
        self.register("| R-01 | §1 | A | T1 | `test_renamed_away`, `test_lists_things` | VERIFIED | abc | — |\n"
                      "| R-02 | §2 | B | T2 | `tests/test_gone.py::test_lists_things` | VERIFIED | abc | — |\n")
        failures, _, _ = self.run_check()
        self.assertEqual(len(failures), 2, failures)
        self.assertIn("R-01 is VERIFIED by test_renamed_away,", failures[0])
        self.assertIn("tests/test_gone.py::test_lists_things", failures[1])

    def test_a_bare_file_name_must_be_a_tracked_file(self):
        self.write("tests/Things/ThingTests.cs", "class ThingTests { void Run() {} }\n")
        self.write("devtools/run.sh", "python devtools/checks/x.py\n")  # the word `py` is everywhere
        self.register("| R-01 | §1 | A | T1 | `ThingTests.cs`, `ThingTests.Run` | VERIFIED | abc | — |\n"
                      "| R-02 | §2 | B | T2 | `test_gone.py` | VERIFIED | abc | — |\n")
        failures, _, _ = self.run_check()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("R-02 is VERIFIED by test_gone.py,", failures[0])

    def test_a_test_named_only_in_the_documents_does_not_count(self):
        self.write("docs/notes.md", "test_only_in_docs\n")
        self.write("README.md", "test_only_in_docs\n")
        self.register("| R-01 | §1 | A | T1 | `test_only_in_docs` | VERIFIED | abc | — |\n")
        failures, _, _ = self.run_check()
        self.assertEqual(len(failures), 1, failures)

    def test_a_converted_register_warns_instead(self):
        self.register("| R-01 | §1 | A | T1 | `test_gone` | VERIFIED | abc | — |\n",
                      mark="<!-- converted from an audit -->")
        failures, warnings, _ = self.run_check()
        self.assertEqual(failures, [])
        self.assertEqual(len(warnings), 1)

    def test_a_tag_naming_no_row_fails(self):
        self.write("tests/ThingTests.cs", '[Trait("Requirement", "R-09")] public void X() {}\n')
        self.write("src/Thing.cs", '[Trait("Requirement", "R-08")] // not a test file\n')
        self.register("| R-01 | §1 | A | — | — | BUILT | — | — |\n")
        failures, _, _ = self.run_check()
        self.assertEqual(failures, ['tests/ThingTests.cs:1: a test is tagged with requirement R-09, which no '
                                    'register row has'])

    def test_an_id_a_plan_or_a_defect_names_must_be_a_row(self):
        self.register("| R-01 | §1 | A | — | — | BUILT | — | — |\n")
        self.write("docs/plans/things.md", "Builds R-01. Also R-07.\nR-words without a digit are not ids.\n")
        self.write("docs/defects.md", "| D1 | breaks R-05. |\n")
        failures, _, _ = self.run_check()
        self.assertEqual(failures, ["docs/plans/things.md:1: names requirement R-07, which no register row has",
                                    "docs/defects.md:1: names requirement R-05, which no register row has"])

    def test_no_prefix_and_no_tags_skip_those_checks(self):
        self.settings = {}
        self.register("| R-01 | §1 | A | — | — | BUILT | — | — |\n")
        self.write("docs/plans/things.md", "R-07\n")
        self.write("tests/ThingTests.cs", '[Trait("Requirement", "R-09")]\n')
        self.assertEqual(self.run_check()[:2], ([], []))

    def test_a_tag_pattern_that_is_not_valid_could_not_check(self):
        self.settings["requirements"]["test_tags"] = ["("]
        self.write("tests/ThingTests.cs", "x\n")
        self.register("| R-01 | §1 | A | — | — | BUILT | — | — |\n")
        with self.assertRaises(check_requirements.CouldNotCheck):
            self.run_check()

    def test_the_dotnet_pack_sets_the_trait_and_the_book_sets_none(self):
        defaults = tomllib.loads((HERE.parent / "factory" / "book-defaults.toml").read_text(encoding="utf-8"))
        self.assertEqual(defaults["requirements"]["test_tags"], [])
        dotnet = HERE.parent / "factory" / "book-template" / "packs" / "dotnet" / "devtools" / "factory" \
            / "book-defaults" / "dotnet.toml"
        pack = tomllib.loads(dotnet.read_text(encoding="utf-8"))["requirements"]
        self.assertEqual(pack["test_tags"], [TRAIT])
        self.assertEqual(pack["test_tag_files"], ["tests/**/*.cs"])


class Wiring(unittest.TestCase):
    """The checks run where the plan says: ci-local.sh, the bitbucket pipeline, the github workflow and `book verify`
    (Book v1.7 3, 4)."""

    def text(self, rel: str) -> str:
        return (HERE.parents[1] / rel).read_text(encoding="utf-8")

    def test_ci_local_runs_both_after_the_books_checks(self):
        ci = self.text("devtools/checks/ci-local.sh")
        self.assertLess(ci.index("check-rules.py --check"), ci.index("check-requirements.py"))
        self.assertLess(ci.index('echo "Repository checks: passed"'), ci.index("project-steps.sh ci_extra"))
        self.assertLess(ci.index("project-steps.sh ci_extra"), ci.index('step "Self-tests"'))
        self.assertIn("Project steps[^:]*", ci)  # written fresh each run, never carried

    def test_the_bitbucket_pipeline_runs_both(self):
        pipeline = self.text("devtools/factory/book-template/packs/bitbucket/bitbucket-pipelines.yml")
        self.assertIn("python3 devtools/checks/check-requirements.py", pipeline)
        self.assertLess(pipeline.index("check-pipeline.py\n"), pipeline.index("sh devtools/checks/project-steps.sh ci_extra"))

    def test_the_github_workflow_runs_both(self):
        workflow = self.text("devtools/factory/book-template/packs/github/.github/workflows/book.yml")
        self.assertIn("python devtools/checks/check-requirements.py", workflow)
        self.assertIn("sh devtools/checks/project-steps.sh ci_extra", workflow)
        self.assertLess(workflow.index("project-steps.sh ci_extra"), workflow.index("book.py pr-check"))

    def test_verify_runs_check_requirements_once_there_is_a_register(self):
        self.assertIn('("check-requirements.py", ["devtools/checks/check-requirements.py"]',
                      self.text("devtools/factory/book.py"))

    def test_both_scripts_ship_with_the_template(self):
        manifest = self.text("devtools/factory/book-template/manifest.toml")
        for rel in ("devtools/checks/project-steps.sh", "devtools/checks/check-requirements.py",
                    "devtools/checks/test_check_requirements.py"):
            self.assertIn(f'"{rel}"', manifest)

    def test_the_default_is_no_ci_steps(self):
        defaults = tomllib.loads((HERE.parent / "factory" / "book-defaults.toml").read_text(encoding="utf-8"))
        self.assertEqual(defaults["hooks"]["ci_extra"], [])


@unittest.skipIf(find_sh() is None, "no sh")
class ProjectSteps(unittest.TestCase):
    """project-steps.sh runs `[hooks] <key>` in order, and stops on the first failure or a missing script."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        git(self.root, "init", "-q")
        (self.root / "devtools" / "checks").mkdir(parents=True)
        script = (HERE / "project-steps.sh").read_text(encoding="utf-8")
        (self.root / "devtools" / "checks" / "project-steps.sh").write_text(script, encoding="utf-8", newline="\n")

    def tearDown(self):
        self.folder.cleanup()

    def settings(self, steps: str | None) -> None:
        """A stand-in for `book config --json hooks.<key>`: prints `steps`, or exits 3 (no such key) for None."""
        body = "import sys\n" + ("sys.exit(3)\n" if steps is None else f"print({steps!r})\n")
        (self.root / "devtools" / "book.py").write_text(body, encoding="utf-8")

    def step(self, name: str, body: str) -> None:
        (self.root / name).write_text(body, encoding="utf-8", newline="\n")

    def run_steps(self, key: str = "ci_extra"):
        done = subprocess.run([find_sh(), "devtools/checks/project-steps.sh", key], cwd=self.root,
                              capture_output=True, text=True, env={**os.environ, "PYTHONUTF8": "1"})
        return done.returncode, done.stdout + done.stderr

    def test_no_steps_says_none(self):
        self.settings("[]")
        self.assertEqual(self.run_steps(), (0, "Project steps ([hooks] ci_extra): none\n"))

    def test_a_key_the_settings_lack_is_no_steps(self):
        self.settings(None)
        code, output = self.run_steps()
        self.assertEqual(code, 0, output)
        self.assertIn("none", output)

    def test_steps_run_in_order_and_the_last_line_counts_them(self):
        self.settings('["a.sh", "b.sh"]')
        self.step("a.sh", "echo first\n")
        self.step("b.sh", "echo second\n")
        code, output = self.run_steps()
        self.assertEqual(code, 0, output)
        self.assertLess(output.index("first"), output.index("second"))
        self.assertTrue(output.rstrip().endswith("Project steps ([hooks] ci_extra): 2 passed"), output)

    def test_a_step_that_reads_stdin_does_not_eat_the_rest(self):
        self.settings('["a.sh", "b.sh"]')
        self.step("a.sh", "cat\n")
        self.step("b.sh", "echo second ran\n")
        code, output = self.run_steps()
        self.assertEqual(code, 0, output)
        self.assertIn("second ran", output)
        self.assertIn("2 passed", output)

    def test_a_failing_step_stops_the_rest(self):
        self.settings('["a.sh", "b.sh"]')
        self.step("a.sh", "exit 4\n")
        self.step("b.sh", "echo never\n")
        code, output = self.run_steps()
        self.assertEqual(code, 1, output)
        self.assertIn("a.sh failed", output)
        self.assertNotIn("never", output)

    def test_a_missing_script_fails(self):
        self.settings('["gone.sh"]')
        code, output = self.run_steps()
        self.assertEqual(code, 1, output)
        self.assertIn("names gone.sh, which does not exist", output)

    def test_a_setting_that_is_not_a_list_fails(self):
        self.settings('"a.sh"')
        code, output = self.run_steps()
        self.assertEqual(code, 1, output)
        self.assertIn("not a list of script paths", output)

    def test_a_key_that_is_not_a_word_is_refused(self):
        self.settings("[]")
        self.assertEqual(self.run_steps("ci-extra; rm")[0], 2)


if __name__ == "__main__":
    unittest.main()
