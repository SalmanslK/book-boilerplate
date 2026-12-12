# Book v1.8 — GitHub, and release notes in every Book

**Status:** `Built` · **Owner:** Boilerplate owner · **FSD:** — · **Checked against:** — · **FE guide:** — · **Depends on:** Book v1.7

A Book runs on GitHub as it does on Bitbucket, and every Book writes a build's release notes, not only a Book with the
fe-guides pack. Each release on this line, and what a project does to take it, is in
[`UPGRADE-NOTES.md`](../../UPGRADE-NOTES.md). Its row is in [`../project.md`](../project.md#part-1--features-and-phasing).

## 1. What the line holds

- **`book pr` on either host.** `github.py` answers the same commands as `bitbucket.py` — show, comments, open,
  describe, comment, post, resolve, whoami — and turns every answer into the shape `bitbucket.py` returns, so the
  commands, the description checks and the posting plan are written once (`factory.py`'s `pr_client` picks the
  host from the repository: Actions' variable, else `origin`). The token handling and the guard's rules are
  the same: the token stays inside the tool.
- **The github pack** adds `.github/workflows/book.yml`, the Book's checks on a pull request. A Book installs the
  bitbucket pack or the github pack, never both.
- **`ai-files` and `protection` on GitHub.** `ai-files` passes an owner's own PR whose commits are all an owner's,
  or one an owner approved on its current head commit (GitHub names the commit a review was made on, so no clock is
  compared); `protection` reads classic branch protection and says a ruleset is not read. Either one that cannot
  read says *Could not check* and never passes. The owners' review is also a CODEOWNERS and branch-protection
  setting a person confirms (`book verify` says so).
- **Release notes are every Book's.** `docs/release-notes/` and its owner row move from the fe-guides pack to the
  core; a build's notes are `<env>-build-<n>.md` (`qa`, `uat`, `prod`), and `qa-build-<n>.md` is the QA form.

## 2. The decision this rests on

**One adapter, not a second command set.** `github.py` could have had its own `pr` implementation beside
`command_pr`. It returns Bitbucket's shapes instead, so a change to what a PR description needs, or how findings are
posted, is made once. *Rejected:* a host-neutral PR type both clients fill in — a rewrite of `command_pr` and
its tests for no behaviour either host lacks. *Why:* the commands' rules (a person's credential, `--expect-head`,
one comment per line, nothing resolved without the author's word) belong to the Book, not to a host.

## 3. Problems met setting a Book up

Reported from a real setup (a) and checked here against the code (the rest). *Real* means the code does it as
described; *needs a repro* means the code reads right and the report may come from a case this plan has not seen.

| | Problem | Checked | Where | Fix |
|---|---|---|---|---|
| a | GitHub is not supported | Real, now built | `bitbucket.py` was the only host | Tasks 1, 2 and 4 |
| b | The .NET pack fits one folder layout | Real | the pack's skeletons name `src/<Name>.API` and `src/<Name>.Persistence`; its checks and `[modules]` read `src/*.API/Endpoints` | The pack reads its project folders from `[dotnet]` settings, with today's layout the default |
| c | Python cache files reached a commit | Follows from j; `init` stages only what it created, and the template copy skips `__pycache__` | a Book whose `.gitignore` lacks the Book's block does not ignore `__pycache__/` | Task 7 |
| d | Hook files were not executable on Windows | Needs a repro | `init` sets mode 100755 through `git update-index --chmod=+x` on what it created; a hook that already existed (`KEPT`), or a template copy with no git modes, is not covered by that line | Task 8 starts with a failing test on a Windows checkout |
| e | A blank Jira section with Jira set to `none` | Real, partly fixed (D138) | the `[jira]` values are blanked, but `CLAUDE.md`'s *Jira* section still says "carries the key ``" and a FILL slot | When no tracker, the section reads "No tracker." with no slot |
| f | `src/` and `tests/` are assumed | Real | `[plans] code_paths = ["src/**"]`, `[impact] source_roots = ["src/"]`, a `tests/CLAUDE.md` skeleton in the core | `book init` asks where the code and tests live; the core writes no `tests/CLAUDE.md` for a project with no tests folder |
| g | A personal project is asked for client documents | Real | `requirements-index.txt` lists a permissions matrix, QA folder, FE bugs sheet and release plan with `<link>` slots, which `verify` reports `TO FILL` | An answer at init (`client = false`) drops those lines and their checks |
| h | A project's own skills must follow the Book's format | Real | `check-skills.py` holds every `.claude/skills/*` to the key list, the description limit and a `## What next` section | `[skills] own_format = false` (or a path list) turns the shape check off for a project's own skills; the plugin's stay checked |
| i | No way to allow fake test data | Real | `check-private-data.py --staged` and `--tracked` consult no list; the accepted list is by full commit, file and line, from the base branch | `[private_data] allow`: a path glob, a pattern or kind, and a reason, read from the base branch like the other rules |
| j | The ignore rules are not added to an existing `.gitignore` | Real | `init` keeps an existing `.gitignore` (`KEPT`) and `verify` only reports what it lacks | Append the Book's block between markers; later upgrades rewrite only that block |
| k | It cannot combine with a project's existing hook | Real | the Book's `.githooks/pre-commit` is a whole file; `core.hooksPath` points one folder | The hook runs `.githooks/pre-commit.d/*` after its own checks, and `init` moves a project's hook there |

## 4. Tasks

| # | Task | FSD | Role | Status | Jira | PR | Merged |
|---|---|---|---|---|---|---|---|
| 1 | `github.py` and `book pr` on either host, with the guard's rules and the self-tests (§1) | — | BE | Built | — | — | — |
| 2 | The github pack: the workflow, its defaults, `book init` and `book verify` know it (§1) | — | BE | Built | — | — | — |
| 3 | Release notes in the core: the folder, the owner row and the `<env>-build-<n>` names (§1) | — | BE | Built | — | — | — |
| 4 | `ai-files` approvals and the `protection` read-back on GitHub (§1) | — | BE | Built | — | — | — |
| 5 | A brief for a project with no FSD: not built as its own step. `/book:baseline` writes `system-overview.md` from the code and plans from it | — | BE | Dropped | — | — | — |
| 6 | The .NET pack reads its project folders from settings (§3 b): not done. The pack is one layout and says so in the READMEs and the setup skill; another layout takes `stack = "none"` | — | BE | Dropped | — | — | — |
| 7 | The Book's ignore rules go into an existing `.gitignore` (§3 j, c) | — | BE | Built | — | — | — |
| 8 | Hooks are executable on Windows: a failing test first (§3 d) | — | BE | Built | — | — | — |
| 9 | A Book with no tracker has no Jira section to fill (§3 e) | — | BE | Built | — | — | — |
| 10 | The code folders are an answer at init (`code_dirs`, `src` unless said), written as `[plans] code_paths` and `[impact] source_roots` (§3 f) | — | BE | Built | — | — | — |
| 11 | A personal project is asked for no client documents (§3 g) | — | BE | Built | — | — | — |
| 12 | A project's own skills may keep their own format (§3 h) | — | BE | Built | — | — | — |
| 13 | `private-data-fixtures.txt` for fake test data, read from HEAD or the destination (§3 i) | — | BE | Built | — | — | — |
| 14 | The Book's hook runs a project's own hooks (§3 k) | — | BE | Built | — | — | — |
| 15 | A docs baseline for a brownfield project: the owner documents written from the FSD, else from the code (`/book:baseline`) | — | BE | Built | — | — | — |
| 16 | Template and check fixes from the six-project install: neutral documents with no FSD, no tracker and stack `none`, archive headings, "CI not live", turning CI on, the github workflow check, the counts regenerated by the hook, archive links, own pre-commit steps, `solo`, local CI skips the Book's self-tests unless `devtools/` changed | — | BE | Built | — | — | — |
