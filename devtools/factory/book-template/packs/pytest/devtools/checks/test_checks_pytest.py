"""
Self-tests for the pytest pack's skip gate, check-test-results.py. `book init` copies this file in with the pack:

    python3 devtools/checks/run-self-tests.py devtools/checks
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("check_test_results", HERE / "check-test-results.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

TRX_NS = "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"


def junit(passed: int, skipped: int = 0) -> str:
    cases = "".join(f'<testcase name="p{n}"/>' for n in range(passed))
    cases += "".join(f'<testcase name="s{n}"><skipped/></testcase>' for n in range(skipped))
    return f'<testsuites><testsuite name="x">{cases}</testsuite></testsuites>'


def trx(executed: int, skipped: int = 0, counters: bool = True) -> str:
    results = "".join(f'<UnitTestResult outcome="Passed"/>' for _ in range(executed))
    results += "".join(f'<UnitTestResult outcome="NotExecuted"/>' for _ in range(skipped))
    summary = (f'<ResultSummary><Counters executed="{executed}" notExecuted="0"/></ResultSummary>'
               if counters else "")
    return f'<TestRun xmlns="{TRX_NS}"><Results>{results}</Results>{summary}</TestRun>'


class SkipGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="skip-gate-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, True))

    def write(self, name: str, text: str) -> str:
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def run_gate(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = gate.main(list(args))
        return code, out.getvalue()

    def test_a_run_that_executed_and_skipped_nothing_passes(self):
        code, out = self.run_gate(self.write("unit.xml", junit(7)))
        self.assertEqual(code, 0, out)
        self.assertIn("7 executed, 0 skipped", out)

    def test_a_skip_fails(self):
        code, out = self.run_gate(self.write("unit.xml", junit(7, skipped=1)))
        self.assertEqual(code, 1)
        self.assertIn("1 test(s) skipped", out)

    def test_a_run_that_executed_nothing_fails(self):
        code, out = self.run_gate(self.write("unit.xml", junit(0)))
        self.assertEqual(code, 1)
        self.assertIn("no tests executed", out)

    def test_a_missing_file_or_an_empty_folder_fails(self):
        code, out = self.run_gate(str(self.folder / "missing.xml"))
        self.assertEqual(code, 1)
        self.assertIn("no results file", out)
        empty = self.folder / "empty"
        empty.mkdir()
        code, out = self.run_gate(str(empty))
        self.assertEqual(code, 1)

    def test_a_folder_reads_every_results_file(self):
        self.write("a.xml", junit(3))
        self.write("b.xml", junit(2, skipped=1))
        code, out = self.run_gate(str(self.folder))
        self.assertEqual(code, 1, "b.xml skipped one")
        self.assertIn("a.xml: 3 executed", out)

    def test_a_trx_skip_counts_from_its_results_not_its_summary(self):
        code, out = self.run_gate(self.write("unit.trx", trx(5, skipped=1)))
        self.assertEqual(code, 1, out)
        self.assertEqual(gate.counts(Path(self.folder / "unit.trx")), (5, 1))
        self.write("bare.trx", trx(4, counters=False))
        self.assertEqual(gate.counts(self.folder / "bare.trx"), (4, 0))

    def test_a_file_that_is_not_results_fails(self):
        code, out = self.run_gate(self.write("other.xml", "<project/>"))
        self.assertEqual(code, 1)
        self.assertIn("neither JUnit XML nor .trx", out)
        code, out = self.run_gate(self.write("broken.xml", "<testsuites>"))
        self.assertEqual(code, 1)
        self.assertIn("not readable results", out)

    def test_no_argument_is_a_usage_error(self):
        code, _ = self.run_gate()
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
