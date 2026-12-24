# devtools

The Book's tooling. **Nothing here is product**: it is the checks the hooks and the local CI run, the
Book CLI, the guard, and the template `book init` copies. Python 3.11+, standard library only.

| Folder | What it holds | Runs where |
|---|---|---|
| [`checks/`](checks/) | The checks that refuse a bad commit, the generator of `docs/project.md`'s rollups, the local CI run, and their self-tests | `.githooks/pre-commit`, `.githooks/commit-msg`, `ci-local.sh` |
| [`factory/`](factory/) | The Book CLI (`factory.py`, run as `python devtools/book.py <command>`: the `book` command; `factory` before v1.4.0, and no command from v1.5) and the modules it calls for the Git host, the tracker and Drive; `book.py` (init, verify and upgrade); `deploy.py` (used when `[deploy]` is set) | A laptop, or a session |
| [`factory/hooks/`](factory/hooks/) | The guard: refuses in a Claude Code session what `CLAUDE.md` says never to do | **Every Claude Code session in the repository** |
| [`skills/`](skills/) | The scripts the book plugin's skills run (`next_id.py`, `close_defect.py`, `guides_check.py`, `heading_guard.py`, `Publish-FeGuidesToDrive.ps1` ...) and their self-tests | A session, when a skill runs |
| [`factory/book-template/`](factory/book-template/) | `manifest.toml`, the owner-document `skeletons/`, and the stack and host `packs/` | `book init`, `verify` and `upgrade` |

**Everything project-specific is in [`factory/factory.toml`](factory/factory.toml)**: the names, the
branches, `[guard]`, `[commands]`, `[ai_files]`, the tracker. No tool carries a project's name.

## `checks/` — the checks

| Script | What it does | Runs |
|---|---|---|
| `check-book.py` | The Book's shape: every doc has an owner row (the imported owner tables too), no history inside a current statement, ids defined once, size warnings; the defect ledger's Status words, found dates, and Type and Source (`[book] type_source_from`) | pre-commit, local CI |
| `run-checks.py` | Runs several checks in one Python process, in order, stopping at the first failure: how pre-commit runs the Book's checks without starting Python once per check | pre-commit |
| `check-rules.py` | Every *[enforced]* marker names an enforcer that exists, and the table below is current (`--write` rewrites it) | pre-commit, local CI |
| `gen-task-rollup.py` | Writes `docs/project.md`'s *Task progress*, *Open tasks* and *Delivery pace* from each plan's Tasks; `--check` fails when stale | pre-commit, local CI |
| `check-protected-paths.py` | Refuses a change to an existing `requirements/` snapshot or a generated document (`[guard]`) | pre-commit (`--staged`), local CI |
| `check-private-data.py` | Refuses a home path, an email or a secret in written content; `private-data-accepted.txt` lists accepted lines | pre-commit, local CI |
| `check-commit-msg.py` | No trailer but the AI attribution a person's tool adds (refused too with `[commits] attribution = "refuse"`); on a `fix/*` branch, a defect or question id (`[checks] fix_id`, plus the `[jira]` key), and every D id it names is in the ledger | commit-msg, local CI |
| `check-code-rules.py` | The lines a commit adds against `[[code_rules]]` (the core's and a stack pack's); the full run also holds each allow-listed file to its count and each `require`d pattern to its minimum | pre-commit (`--staged`), local CI |
| `check-dotnet.py` (dotnet pack) | What needs C#'s shape: a request's list validates its items, options validate on start with a validator behind them, a unique index leads with the tenant key and filters out soft-deleted rows (`[dotnet_checks]`) | pre-commit (a `.cs` file staged), local CI |
| `check-fe-guides.py` (fe-guides pack) | Each route the branch changed in `api-contracts.md` reaches its owner guide, whose *Last checked* line moves (`[fe_guides] owners`) | local CI |
| `check-skills.py` | Every skill loads: frontmatter, name, description length | pre-commit, local CI |
| `task-evidence.py`, `test-trend.py` | A Built task's evidence in git; the self-test counts over time | `/book:progress`, local CI |
| `requirements_register.py` | The requirements register (`docs/requirements/<module>.md`): its shape and statuses, and the one-time conversion of an old audit into it | pre-commit, local CI (inside `check-book.py`); `book requirements import` |
| `check-requirements.py` | The register against the source, nothing run: each VERIFIED row's tests are in a tracked file, and every id a test tag (`[requirements] test_tags`), a plan or a defect names is a row; no register yet is nothing to check | local CI, CI, `book verify` |
| `project-steps.sh <key>` | The project's own checks, `[hooks] ci_extra`: each script run with `sh` after the Book's, the first failure stopping the run (the pre-commit hook runs `pre_commit_extra` itself) | local CI, CI |
| `ledger_ids.py` | Every question's and defect's status, read from their ledgers, and what a line says about one: one reader, not a copy per skill | `/book:sync-sources` (`id_status.py`), `/book:check-guides`, `/book:raise` (`next_id.py`) |
| `run-self-tests.py <folder>` | Runs a folder's `test_*.py` across processes; fails on zero tests or any skip | local CI, `book verify --self-tests` |
| `ci-local.sh` | The pull request's gate: the checks, the self-tests and `[commands]`, as deep as the change reaches | before a pull request |

**An allow-list lives in `devtools/factory/factory.toml`, never in a check.** Every entry gives its reason,
and one that no longer matches anything fails as stale: `[[code_rules]] allowed` (`{ file, count, reason }`),
`[dotnet_checks]` (`options_unvalidated`, `unique_indexes`, `list_items_nullable`) and `[fe_guides]` (`owners`; `internal_error_codes` for `/book:check-guides`).
A project adds an entry where it keeps a site on purpose; the template ships them empty.

### Enforced rules

Each rule `CLAUDE.md` and the nested files mark *[enforced]*, what enforces it, and where that runs. The
local CI fails when one is no longer intact.

<!-- rules-table:start -->

Generated by `devtools/checks/check-rules.py --write` — never hand-edit; CI checks it. **25 of 25 enforced rules intact.**

| Rule | In | Enforced by | Runs | Intact |
|---|---|---|---|---|
| Time comes from an injected clock; never block on asynchronous work; catch only the failures you can … | `CLAUDE.md` | `check-code-rules.py` | pre-commit | yes |
| No history inside a current statement | `.claude/book/docs.md` | `check-book.py` | CI | yes |
| Search the archive only for a history question — why or when something changed, a closed id. Every other … | `.claude/book/docs.md` | guard | every session | yes |
| Every open row carries a Status: Open · Mitigated · Partial · Blocked — <Q id or party> | `.claude/book/docs.md` | `check-book.py` | CI, pre-commit | yes |
| Every open row carries a Type and a Source — the kind of defect, and who or what found it, so "what keeps … | `.claude/book/docs.md` | `check-book.py` | CI, pre-commit | yes |
| Never delete a row, never reuse an id, and put the id in the fixing commit's message: on a fix/ branch … | `.claude/book/docs.md` | `check-commit-msg.py`, `commit-msg` | CI, every commit | yes |
| Every question has a State, on one line under its heading, with its fields | `.claude/book/docs.md` | `check-book.py` | CI, pre-commit | yes |
| A project with no FSD writes In FSD text: n/a (no FSD) once the owner has answered and the answer is in … | `.claude/book/docs.md` | `check-book.py` | CI | yes |
| Docs/requirements/<module>.md, one per module: the FSD's requirements one row each, kept current while the … | `.claude/book/docs.md` | `check-book.py` | CI, pre-commit | yes |
| Against the source, nothing run, each VERIFIED row's tests exist and every id a test tag, a plan or a … | `.claude/book/docs.md` | `check-requirements.py` | CI | yes |
| A task's status changes in the commit that changes it; project.md's Task progress and Open tasks are … | `.claude/book/docs.md` | `gen-task-rollup.py --check` | CI, pre-commit | yes |
| Only /book:check-sources adds to it | `.claude/book/rules.md` | `check-protected-paths.py` | pre-commit | yes |
| Hand-written SQL only: seed data and dated one-off data fixes, never schema — no CREATE, ALTER or DROP of … | `.claude/book/rules.md` | `check-code-rules.py` | CI, pre-commit | yes |
| Cut work branches from the base branch (base_ref) with --no-track, so a push cannot land on it | `.claude/book/rules.md` | guard | every session | yes |
| Every doc in docs/ and at the root has a row or a folder in one of them | `.claude/book/rules.md` | `check-book.py` | CI | yes |
| A branch that changes code is tied to its plan — it changes the plan, names it in a commit … | `.claude/book/rules.md` | `book plan-check` | CI | yes |
| Every confirmed defect gets a defects.md row the day it is found, and its id goes in the fixing commit message | `.claude/book/rules.md` | `commit-msg` | every commit | yes |
| A tool reads the project from its settings — devtools/factory/factory.toml over the Book's defaults — … | `.claude/book/rules.md` | `check-book.py` | CI | yes |
| Nothing personal or secret goes in the repository — no credential or token, no path inside someone's home … | `.claude/book/rules.md` | `check-private-data.py`, guard | CI, every session, pre-commit | yes |
| A session never reads, prints or copies them — the private file, a credential store, a command that dumps … | `.claude/book/rules.md` | guard | every session | yes |
| While CI is not live ([local_ci] required), run sh devtools/checks/ci-local.sh on the commit before … | `.claude/book/rules.md` | `book pr open` | book pr open | yes |
| A change to the files that steer the AI — the CLAUDE.md files and .claude/, the AI tools, the guard, the … | `.claude/book/rules.md` | `book ai-files` | book ai-files | yes |
| Its pull request names them on an AI files line, which the local CI run prints, so the approval is asked … | `.claude/book/rules.md` | `book pr open` | book pr open | yes |
| A PR description has a summary, a test plan and an Effort line; a Jira issue's PR also has Dev testing & … | `.claude/book/rules.md` | `book pr open`, `book pr-check` | book pr open, book pr-check | yes |
| Commit messages are imperative, with no trailer lines but the attribution a person's own AI tool adds, … | `.claude/book/rules.md` | `commit-msg` | every commit | yes |

<!-- rules-table:end -->

### The local run

`sh devtools/checks/ci-local.sh` reads the base from `factory.toml` (`base_ref`), or from `--base
origin/<branch>` for a promotion pull request, which compares with its destination (Book D176); it runs the repository
checks, the project's own `[hooks] ci_extra` steps, the self-tests over `[commands] self_tests`, then
`[commands] build`, `test` and `integration`
(an empty command is `N/A`, never `PASS`), and prints a *Local CI* section to paste into the pull
request. `book pr open` refuses a commit without its PASS.

### The pull request description

`book pr open` and `book pr-check` (and CI's description step) read the description, not the title. It needs, each
on its own line:

- a `## Summary` heading (or `**Summary**`);
- a `## Test plan` heading (or `**Test plan**`);
- an Effort line: `**Effort:** 3 hours, 1 review round` (or `Effort: ...`, or an `## Effort` heading with the text
  under it): the time from starting the work to opening the PR, and the review rounds;
- a Jira-tracked branch (`fix/PROJ-310-slug`) also `## Dev testing & notes for FE/QA`;
- while CI is not live (`[local_ci] required`), the `## Local CI` section `ci-local.sh` prints, a PASS for the head commit;
- when the PR changes files that steer the AI, an `AI files:` line naming them (the Local CI section carries it).

`/book:ship` drafts all of this; `book pr-check <number>` reads it back and lists what is missing.

### Turning CI on

A Book starts with CI off (`[local_ci] required = true`): the local run above is the gate, and the pull request
description carries its PASS. Once a runner exists, switch the host's CI on and relax that:

1. **Install the host's CI file.** On GitHub, add `"github"` to `[book] packs` in `factory.toml` and run `book upgrade
   --apply` (or copy the pack's `.github/workflows/book.yml` from the template). On Bitbucket, the same with
   `"bitbucket"`, which brings `bitbucket-pipelines.yml`. A repository is on one host, so never both. A project that
   keeps its own workflow lists it under `[book] declined` and carries the Book's checks into it by hand.
2. **Name the file for the checks.** `[checks] ci_files` lists the CI files `check-rules.py` reads to see that each
   enforced rule still runs there (the pack's defaults set it; a project's own workflow is added to the list).
3. **Add the stack's steps** after the Book's (build and test); a check of the project's own goes in `[hooks]
   ci_extra`, which the pack's file already runs. Give the AI-file owners' approval a way to
   enforce itself: CODEOWNERS and branch protection on GitHub, default reviewers on Bitbucket. `book protection
   --check` reads the branch rules back.
4. **Set `[local_ci] required = false`** in `factory.toml`, in a pull request an AI-file owner approves. From then on
   `book pr open` no longer demands a *Local CI* section, and the messages stop saying CI is not live. Keep
   `ci-local.sh`: it is still the way to check a branch before its pull request.
5. **Run `book verify`**, then `/book:upgrade` reports any drift.

## `factory/` — the Book CLI

`python devtools/book.py <command>`:

| Command | What it does |
|---|---|
| `book verify` / `book init` / `book upgrade` | Whether the Book is set up (N1–N22 and the existing checks: READY, READY WITH GAPS, NOT READY); create what is absent from a parameter file; from a newer template, the drift of every template-owned file, with the diffs a person decides on (those `--apply` simply takes go to a file, `--diffs <path>`), and `--apply` to update only the files the project never changed (and remove an unchanged template-copy file the template dropped, RETIRED) |
| `config <key>` / `config --json` | One value, or every value, of the settings — `factory.toml` merged over the Book's defaults — for scripts and skills |
| `book defects classify` | Proposes each open defect's Type and Source from its old Class and Found by; `--apply` writes the columns |
| `impact` / `review-scope` | What a change reaches (modules, tests, docs, risk tier); which review checklist parts it needs |
| `reviewed READY` | Records `/book:self-review`'s verdict for the commit, inside `.git` |
| `fingerprint` | The hash of what a review covers: the change against the base branch, committed or not, untracked files included |
| `pr open` / `pr-check` / `pr whoami` | The Git host (Bitbucket or GitHub): open a pull request in the person's name, read back its description |
| `plan-check [--base origin/<branch>]` | A branch that changes code (`[plans] code_paths`) is tied to a plan: it changes one, names it in a commit, or carries a Jira key a plan lists; `fix/`, `chore/` and the other `exempt_branches` need none, nor a promotion (Book D180). The local CI runs it and `pr open` refuses a branch it fails |
| `ai-files` | A pull request that changes the files that steer the AI was made or approved by an owner |
| `protection --check` | The live branch restrictions against `[protection]` |
| `jira <key>` | One issue, read only |
| `fsd-page "<heading>" [--print]` | Which PDF pages of the highest FSD revision hold a section; read only |
| `fsd-threads`, `requirements status` | The live specification's comment threads; each source's snapshots |
| `requirements delta`, `requirements reconcile` | A live source's moves between weekly captures, kept in its `deltas/` folder; the capture day's new version against them |
| `sync-plan [--mode delta\|full\|verify-only]` | Read-only, `/book:sync-sources`' Phase 0: the SHAs it pins, the last sync, the mode and delta set, QA's deployed commit, and the skip rules for the skill to decide |
| `settings --check` | The private settings, by key name: set or not set |

**The settings** are `factory.toml` merged over the Book's defaults by `factory/book_config.py`:
`factory/book-defaults.toml`, then `book-defaults/<stack>.toml`, then each pack's, then the project's file. A
table merges key by key, a list replaces, a list of tables with an `id` (`[[code_rules]]`) merges by id (an
entry left with `enabled = false` is switched off: every reader sees the rule gone), and
`[extend.<table>] key = [...]` appends to the default list. A project's file holds only what is its own. The
pack settings read this way include `[deploy] compose_placeholders`, `[ci_daily] test_database` and
`[database_erd] titles` / `notes`; `[book] skip_skeletons` names a pack's optional document the project does
not keep.

**The lock**, `factory/book-files.lock`, records each Book-owned file's hash as init or upgrade wrote it.
check-book's *Book files* rule (verify N22) fails a commit that changes one, and names where the change belongs
(a setting, the project's `CLAUDE.md`, or `[book] declined`); `[book] drift_accepted = [{ file, reason }]`
makes it a warning. `[book] declined` never names a defaults file or a `.claude/book/` rules file: the
guard's lists and the common rules come from them, so such an entry fails check-book and is not honoured.

Each command that talks to a service holds the credential inside its own process; a session never sees it.
Without a Bitbucket or GitHub remote the host commands report `N/A`, never `OK`.

## `factory/hooks/` — the guard

`guard.py` is a Claude Code `PreToolUse` hook (`.claude/settings.json`). It reads every file read, file
write and shell command, and refuses what `[guard]` in `factory.toml` says never to do: a change to a
read-only or generated file, a push or commit to a protected branch, a deleted branch, a skipped hook,
a secret or personal path in written content, reading a private settings file or a credential store, a
search that would print `docs/archive/` into the session without naming it (the Grep tool's content
output, `grep -r`, `rg`, `ag`, `ack`; `[guard] archive_search`). It
asks before a write to the files that steer the AI. `guard-config.json` holds its mode (`enforce`).
A refusal that is wrong is a guard bug: report it, never route around it. The session's hook runs it
through `run_guard.py`, which keeps its compiled form between calls.

**What it cannot see.** It judges each call as written, before it runs. A script the session wrote and
then runs (`python fix.py`, `./x.sh`) does what is inside it, which the guard never reads. Code given on
the command line asks a person (`node -e`, `perl -e`), except `python -c`, which runs unless it writes a
file or matches a known credential read: code that builds a name at run time (`'JIRA_'+'TOKEN'`) is not caught. Server-side branch protection and the pull
request's review stay the real backstop: the guard is a first line, not the last.

**The session's status.** `session_status.py` is a `SessionStart` hook: it adds `docs/project.md`'s generated
Task progress and Open tasks, links stripped, to every session, cut at `[book] session_status_chars`
characters (0 turns it off). It never blocks a session; what it cannot read it leaves out.

## `factory/book-template/` — the template and the packs

| Part | What `book init` does with it |
|---|---|
| `manifest.toml` `[copy] book` | Copies these files from the template's source repository, the source names replaced |
| `manifest.toml` `[skeletons]` | Writes each owner document from its skeleton, `{{key}}`-style values filled, `<!-- FILL -->` slots left for a person |
| `packs/<pack>/` | Copies the pack's files at their target paths when `[book] stack` or `packs` names it |

Packs: `dotnet` (the .NET rules, checks, nested `CLAUDE.md` files and review dimensions, **for one layout**: `src/<Name>.API`, `src/<Name>.Persistence`, `src/*.Application` and `tests/`; a .NET project with another layout, or any other stack, uses `stack = "none"` and names its own build and test commands in `[commands]`), `pytest` (the
Python code rules and test-result check), `deploy` (the deploy rules and their checks; `/book:deploy` is the plugin's),
`bitbucket` (the pipeline and its check), `github` (the GitHub Actions workflow: a repository is on one Git host, so a Book installs one of the two; `book pr`, `book ai-files` and `book protection` work on either), `fe-guides` (the FE guides' rules and template, and their check; `/book:check-guides` and `/book:publish-guides` are the plugin's, and apply where this pack is installed; `/book:release-notes` applies in every Book).

## Private settings

**A person's own settings live outside every repository**, in their private settings file —
`~/.boilerplate/local.toml`, or wherever `BOILERPLATE_LOCAL_SETTINGS` points (a Book's own: `~/.<slug>/`
and `<ENV_PREFIX>LOCAL_SETTINGS`). The rule, and why: [the Book's rules](../.claude/book/rules.md#private-settings). A
session never reads it (the guard refuses); the tooling reads only these keys:

| Key | Read by | What |
|---|---|---|
| `[requirements.sources] live_credential` | `book fsd-threads`, `book requirements delta` | How it reaches Google Drive: `"rclone:<remote>"`, or a command that prints an access token |
| `[book] foreign_names` | `book verify` (N20) | Optional: other projects' names, and the words of their domain, that must never appear in this repository, the template included. Private, since the list names them |

`book settings --check` answers by name only — each key `set` or `not set` — and never prints a value.
