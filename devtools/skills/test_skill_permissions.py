"""
The commands `.claude/settings.json` lets every session run without asking: from book plugin 1.0.0 the
plugin's skills pre-approve nothing beyond reading, so the Book's shared settings name the commands they run.
They apply to every session in the project, not to one skill, so each only reads, or runs the project's own
checks exactly as committed (`book verify`, the four self-test suites, `ci-local.sh`), with no option a session
chooses: anything that changes a file, a branch, a verdict or something outside the repository still asks.

A rule's text is not enough (Book D112): `git diff*` also approved `git diff --output=<file>` and `git difftool`,
`git fetch*` `git fetch --upload-pack=<program>`, `defects classify*` its `--apply`. So these tests match commands
against the rules as Claude Code does (deny, then ask, then allow; `*` is any text, anywhere in the rule) and
hold each command that writes or runs a program to asking. Listing the dangerous flags of a command that has
some is never complete (Book D113: `git grep -rO<program>`, `-3O<program>`), so such a command is approved in
its exact forms only, or not at all: `git grep`, `dotnet build` and `dotnet test` ask, and the skills search
with the Grep tool.

    python devtools/checks/run-self-tests.py devtools/skills
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
# Words that mark a command that changes something. `merge-base` reads; `merge` writes.
CHANGES = re.compile(r"\b(push|commit|reset|checkout|switch|merge(?!-base)|rebase|cherry-pick|stash|clean|rm|mv|"
                     r"add|apply|restore|worktree|reviewed|upgrade|init|pr|jira|deploy|import|publish|"
                     r"credential|config\s+(?:set|--add|--unset)|remote)\b|--apply|--write|--save|--fix|--delete|"
                     r"(?<!\w)-[dDmM]\b|>")

# Each writes a file, runs a program or changes something. Not here: `git branch --list -D x` and
# `git tag -l -d x`, which git itself refuses (exit 129).
MUST_ASK = [
    "git diff --output=notes.md", "git diff origin/dev --output notes.md", "git log -p --output=x.txt",
    "git show HEAD --output=x.txt", "git diff --outp=x.txt", "git rev-list --output=x.txt HEAD", "git difftool",
    "git fetch --upload-pack=evil origin", "git fetch origin --upload-pack evil", "git fetch origin +dev:main",
    "git fetch . HEAD:dev", "git fetch --prune origin",
    "git grep -O vim needle", "git grep -nOvim needle", "git grep -rOvim x", "git grep -3Ovim x",
    "git grep -nLOvim x", "git grep --open-files-in-pager=vim needle", "git grep -n D12",
    "python devtools/book.py defects classify --apply", "python3 devtools/book.py defects classify --ap",
    "python devtools/book.py verify --target ../other", "python devtools/checks/run-self-tests.py ../other",
    "python devtools/checks/gen-task-rollup.py", "python devtools/checks/gen-task-rollup.py --checkx",
    "python devtools/checks/gen-api-contracts.py", "pdftotext spec.pdf CLAUDE.md", "pdftotext spec.pdf",
    "dotnet build", "dotnet build -p:OutputPath=C:/elsewhere", 'dotnet test --logger "trx;LogFileName=C:/x.trx"',
    "dotnet build -bl:C:/x.binlog", "sh devtools/checks/ci-local.sh --anything",
]
# What the skills run: each must pass without a prompt.
NO_ASK = [
    "git diff", "git diff origin/dev...HEAD --stat", "git log --oneline -5", "git log --format=%h origin/dev",
    "git show HEAD:docs/defects.md", "git rev-list --count origin/dev..HEAD", "git fetch", "git fetch origin",
    "git fetch --quiet origin", "git status --short", "git tag --list v1*", "git branch --list chore/*",
    "git branch --show-current", "python devtools/book.py defects classify", "python devtools/book.py verify",
    "python3 devtools/book.py verify", "python devtools/book.py verify --no-self-tests",
    "python devtools/checks/run-self-tests.py devtools/checks", "python devtools/checks/run-self-tests.py devtools/skills",
    "python devtools/book.py config fe_guides.drive_folder_id", "python devtools/book.py fingerprint",
    "python devtools/checks/gen-task-rollup.py --check", "python devtools/checks/gen-api-contracts.py --check",
    "python devtools/skills/next_id.py", "python devtools/skills/guides_check.py --ref origin/dev --json",
    "pdftotext -layout spec.pdf -", "pdftotext -layout -f 13 -l 14 spec.pdf -", "sh devtools/checks/ci-local.sh",
]


def permissions() -> dict:
    data = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    return data.get("permissions") or {}


def allow() -> list[str]:
    return permissions().get("allow") or []


def matches(rule: str, command: str) -> bool:
    """Claude Code's Bash rule: the text in `Bash(...)`, `*` any text; a trailing ` *` also takes the bare command."""
    body = rule[5:-1]
    bare = body.endswith(" *")
    if bare:
        body = body[:-2]
    pattern = "".join(".*" if c == "*" else re.escape(c) for c in body) + ("(?: .*)?" if bare else "")
    return re.fullmatch(pattern, command, re.S) is not None


def decision(command: str) -> str:
    rules = permissions()
    for kind in ("deny", "ask", "allow"):
        if any(matches(r, command) for r in rules.get(kind) or []):
            return kind
    return "ask"  # no rule: Claude Code asks


class SharedApprovalsTests(unittest.TestCase):
    def test_every_shared_approval_is_a_read_only_bash_command(self):
        rules = allow()
        self.assertGreater(len(rules), 20)
        not_bash = [r for r in rules + (permissions().get("ask") or []) if not re.fullmatch(r"Bash\([^()]+\)", r)]
        self.assertEqual(not_bash, [], "only Bash commands: an Edit, Write or MCP approval would apply everywhere")
        changing = [r for r in rules if CHANGES.search(r[5:-1].replace("--check", ""))]
        self.assertEqual(changing, [], "these change something, so they must ask")

    def test_a_command_that_writes_or_runs_a_program_asks(self):
        approved = [c for c in MUST_ASK if decision(c) == "allow"]
        self.assertEqual(approved, [], "approved without asking, though each writes or runs a program")

    def test_the_commands_the_skills_run_do_not_ask(self):
        asking = [c for c in NO_ASK if decision(c) != "allow"]
        self.assertEqual(asking, [], "a skill would stop to ask for these read-only commands")

    def test_an_open_rule_ends_at_a_word(self):
        # `git diff*` reaches `git difftool`; `git diff *` reaches only `git diff` and its arguments.
        glued = [r for r in allow() if r.endswith("*)") and not r.endswith(" *)")]
        self.assertEqual(glued, [], "end an open rule with ' *'")

    def test_a_git_branch_approval_cannot_delete_a_branch(self):
        branch = [r for r in allow() if r.startswith("Bash(git branch")]
        self.assertEqual(sorted(branch), ["Bash(git branch --list *)", "Bash(git branch --show-current)"])

    def test_the_skill_scripts_that_only_read_are_approved_and_the_ones_that_write_ask(self):
        rules = set(allow())
        for name in ("guides_check.py", "next_id.py", "permission_map.py", "id_status.py", "heading_guard.py"):
            self.assertTrue((HERE / name).is_file(), name)
            for py in ("python", "python3"):
                self.assertIn(f"Bash({py} devtools/skills/{name} *)", rules)
        # fsd_diff.py and fsd_comments.py write their --out file; the publisher writes to Drive.
        for name in ("fsd_diff.py", "fsd_comments.py", "Publish-FeGuidesToDrive.ps1"):
            self.assertFalse([r for r in rules if name in r], name)

    def test_the_reader_spots_a_changing_command(self):
        for rule in ("git push*", "python devtools/book.py reviewed READY*", "git branch -D old", "git tag -d v1", "git merge*",
                     "python devtools/checks/check-rules.py --write", "python devtools/book.py upgrade --apply"):
            self.assertTrue(CHANGES.search(rule), rule)
        for rule in ("git merge-base *", "git diff *", "python devtools/checks/gen-task-rollup.py --check"):
            self.assertFalse(CHANGES.search(rule.replace("--check", "")), rule)

    def test_the_matcher_reads_rules_as_claude_code_does(self):
        # The examples of Claude Code's permissions page.
        self.assertTrue(matches("Bash(ls *)", "ls"))
        self.assertTrue(matches("Bash(ls *)", "ls -la"))
        self.assertFalse(matches("Bash(ls *)", "lsof"))
        self.assertTrue(matches("Bash(ls*)", "lsof"))
        self.assertTrue(matches("Bash(git * main)", "git checkout main"))
        self.assertFalse(matches("Bash(git log * main)", "git log main"))


if __name__ == "__main__":
    unittest.main()
