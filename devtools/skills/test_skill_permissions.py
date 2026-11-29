"""
The Book's shared `.claude/settings.json` approves no command (Book D114). Book 1.7.0 to 1.7.3 approved the
read-only commands the book plugin's skills run, for every session in the project; each release's reviews
found an approved command that could still write a file, move a branch or run a program (`git diff --output`,
`git grep -rO<program>`, `git branch --list --no-list -D`, a script's `--since=--output=<file>`), because an
approval with open arguments can be bent. So every command a skill runs asks the person, who may allow it for
themselves; Edit, Write and MCP approvals were never shared.

    python devtools/checks/run-self-tests.py devtools/skills
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class SharedApprovalsTests(unittest.TestCase):
    def test_the_shared_settings_approve_no_command(self):
        data = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
        permissions = data.get("permissions") or {}
        self.assertEqual(permissions.get("allow") or [], [], "a shared approval holds in every session: none")
        self.assertNotIn("defaultMode", permissions, "a shared mode would approve for every session too")

    def test_the_guard_hook_still_judges_every_call(self):
        data = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
        matchers = [h.get("matcher", "") for h in (data.get("hooks") or {}).get("PreToolUse", [])]
        self.assertTrue(any("Bash" in m and "Write" in m for m in matchers), matchers)


if __name__ == "__main__":
    unittest.main()
