"""
The commands `.claude/settings.json` lets every session run without asking: from book plugin 1.0.0 the
plugin's skills pre-approve nothing beyond reading, so the Book's shared settings name the commands they run.
They apply to every session in the project, not to one skill, so each must be read-only: anything that changes
a file, a branch, a verdict or something outside the repository still asks.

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


def allow() -> list[str]:
    data = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    return (data.get("permissions") or {}).get("allow") or []


class SharedApprovalsTests(unittest.TestCase):
    def test_every_shared_approval_is_a_read_only_bash_command(self):
        rules = allow()
        self.assertGreater(len(rules), 20)
        not_bash = [r for r in rules if not re.fullmatch(r"Bash\([^()]+\)", r)]
        self.assertEqual(not_bash, [], "only Bash commands: an Edit, Write or MCP approval would apply everywhere")
        changing = [r for r in rules if CHANGES.search(r[5:-1].replace("--check", ""))]
        self.assertEqual(changing, [], "these change something, so they must ask")

    def test_a_git_branch_approval_cannot_delete_a_branch(self):
        branch = [r for r in allow() if r.startswith("Bash(git branch")]
        self.assertEqual(sorted(branch), ["Bash(git branch --list*)", "Bash(git branch --show-current)"])

    def test_the_skill_scripts_that_only_read_are_approved_and_the_ones_that_write_ask(self):
        rules = set(allow())
        for name in ("guides_check.py", "next_id.py", "permission_map.py", "id_status.py", "heading_guard.py"):
            self.assertTrue((HERE / name).is_file(), name)
            for py in ("python", "python3"):
                self.assertIn(f"Bash({py} devtools/skills/{name}*)", rules)
        # fsd_diff.py and fsd_comments.py write their --out file; the publisher writes to Drive.
        for name in ("fsd_diff.py", "fsd_comments.py", "Publish-FeGuidesToDrive.ps1"):
            self.assertFalse([r for r in rules if name in r], name)

    def test_the_reader_spots_a_changing_command(self):
        for rule in ("git push*", "python devtools/book.py reviewed READY*", "git branch -D old", "git tag -d v1", "git merge*",
                     "python devtools/checks/check-rules.py --write", "python devtools/book.py upgrade --apply"):
            self.assertTrue(CHANGES.search(rule), rule)
        for rule in ("git merge-base*", "git diff*", "python devtools/checks/gen-task-rollup.py --check*"):
            self.assertFalse(CHANGES.search(rule.replace("--check", "")), rule)


if __name__ == "__main__":
    unittest.main()
