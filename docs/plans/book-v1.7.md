# Book v1.7 — The skills' scripts in the Book

**Status:** `In progress` · **Owner:** Boilerplate owner · **FSD:** — · **Checked against:** — · **FE guide:** — · **Depends on:** Book v1.6

The book plugin holds no script: the scripts its skills run are the Book's, in `devtools/skills/`, with their
self-tests, run by `[commands] self_tests` and the local CI like the others. Each release on this line, and
what a project does to take it, is in [`UPGRADE-NOTES.md`](../../UPGRADE-NOTES.md). Its row is in
[`../project.md`](../project.md#part-1--features-and-phasing).

## 1. What the line holds

- **The skills' scripts** (`next_id.py`, `close_defect.py`, `guides_check.py`, `permission_map.py`, the FSD
  and ledger helpers, `Publish-FeGuidesToDrive.ps1`) live in `devtools/skills/` ([`devtools/README.md`](../../devtools/README.md)).
- **The shared `.claude/settings.json` approves no command**: each command a skill runs asks, and a person
  allows the ones they trust in their own settings ([the AI guide](../../AI-DEVELOPMENT-GUIDE.md)).

## 2. What is left

Two pieces of work the v1.6 plan designed and left for a later minor release; each is a task below:

- **Project checks in the hooks** (defect D97): a settings hook, so a project adds its own check to
  pre-commit, the local CI or CI without declining the Book's files
  ([v1.6 plan §9.2](book-v1-6-common-split.md#92-planned-for-the-next-minor-release-project-checks-in-the-hooks)).
- **check-requirements** in CI and verify, with the dotnet pack's `Requirement` trait scan
  ([v1.6 plan §9.1](book-v1-6-common-split.md#91-next-after-160)): each waits on a register in use.

## 3. Tasks

| # | Task | FSD | Role | Status | Jira | PR | Merged |
|---|---|---|---|---|---|---|---|
| 1 | The skills' scripts move into `devtools/skills/` with their self-tests (§1) | — | BE | Built | — | — | — |
| 2 | The shared settings approve no command (§1) | — | BE | Built | — | — | — |
| 3 | Project checks in the hooks: a settings hook for a project's own checks (D97, §2) | — | BE | Not started | — | — | — |
| 4 | check-requirements in CI and verify, and the `Requirement` trait scan (§2) | — | BE | Not started | — | — | — |
