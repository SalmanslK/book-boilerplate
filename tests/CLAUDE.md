# Tests — rules for the tests

Loaded when you work in the tests folder. The Book's rules for tests come first, imported from
`.claude/book/`; the boilerplate's own follow them. The root [`CLAUDE.md`](../CLAUDE.md) still applies; the
reasoning is in [`docs/architecture.md` §4](../docs/architecture.md#4-testing).

@../.claude/book/tests.md

# The boilerplate's own rules for its tests

The boilerplate's only code is its tooling, and its tests are the **self-tests** beside the code they
test: `devtools/factory/hooks/test_guard.py`, `devtools/factory/test_*.py`, `devtools/checks/test_checks.py`, `devtools/skills/test_*.py`.
A stack pack brings its own `tests/CLAUDE.md` for the project's product tests.

## What a change must prove

- **A self-test runs against a throwaway repository or `fixture_project.py`**, never against this
  repository's own state — unless the test is about this repository's own configuration, and says so.
- **Nothing reaches the network.** A command that would call a service, SSH or git remote goes to a fake
  runner that answers from a script.

## Choosing what to run

- `python devtools/checks/run-self-tests.py <folder>` for each folder the change reaches:
  `devtools/factory/hooks`, `devtools/factory`, `devtools/checks`, `devtools/skills` (`[commands] self_tests`,
  the list ci-local.sh runs). A change to the guard, a shared check, `factory.toml` or the template runs all four.
- One class while working: `python -m unittest <module>.<Class>` from the folder.

## Reporting a run

- Name the folder with the counts. `run-self-tests.py` fails a skip, and a folder that ran no tests.
