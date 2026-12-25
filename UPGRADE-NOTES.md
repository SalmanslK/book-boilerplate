# Upgrade notes

What a person does by hand when taking a release; the fixes themselves are in
[`docs/defects.md`](docs/defects.md#fixed). Taking several releases at once, do each note's steps from the oldest
up; where two notes disagree (1.7.0 keeps the `permissions` block, 1.7.4 deletes it), the newer one wins.

**1.7.42** (book plugin v1.0.42): with `[commits] attribution = "refuse"`, `check-commit-msg.py` let through a credit written as a trailer (`Made-with: Cursor`, `Generated-with: Claude`); now a hyphenated credit is read as attribution, as "Made with" is, and with `"allow"` the capitalised `Made-With: Cursor` passes (D224). By hand:
- `/book:upgrade` takes the check into the files the project never changed; nothing else to do.
- With `"refuse"`, a commit message carrying such a trailer is refused from now on: drop the trailer.
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.42` by hand.

**1.7.41** (book plugin v1.0.41): with `[commits] attribution = "allow"` (the default), `check-commit-msg.py` let through any trailer whose line mentions an AI tool, whatever its key (`Fixes: cursor paging`); now only a tool's own trailer passes: an attribution key (`Co-Authored-By:`) that credits a tool by name or by a tool's own no-reply address, or a key that names a tool (`Claude-Session:`) (D223). By hand:
- `/book:upgrade` takes the check into the files the project never changed; nothing else to do.
- A commit message that relied on another trailer naming a tool is refused from now on: drop the trailer.
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.41` by hand.

**1.7.40** (book plugin v1.0.40): the v1.7 plan's last two tasks. A project's own checks run in the pull request's checks without declining the Book's files: `[hooks] ci_extra` (new, default empty) lists scripts that `devtools/checks/project-steps.sh` runs after the Book's checks, from `ci-local.sh`, the bitbucket pack's pipeline and the github pack's workflow, as the hook already runs `pre_commit_extra` (D97); each step now gets an empty stdin, in the hook too. `devtools/checks/check-requirements.py` holds the requirements register against the source without running anything: each VERIFIED row's tests exist, and every id a test tag, a plan or a defect names is a row. It runs in `ci-local.sh`, both packs' CI files and `book verify`, and has nothing to check until a register exists. `[requirements] test_tags` and `test_tag_files` name the tag (the dotnet pack: `Trait("Requirement", "<id>")` in `tests/**/*.cs`). By hand:
- `/book:upgrade` takes the new scripts, the settings and the packs' CI files into the files the project never changed.
- A project that declined a pack's CI file (its own workflow or pipeline) adds the two steps by hand: `python devtools/checks/check-requirements.py` and `sh devtools/checks/project-steps.sh ci_extra`.
- A project that declined the pre-commit hook or `ci-local.sh` to run a check of its own moves that check to `[hooks] pre_commit_extra` or `ci_extra`, and takes the Book's file back (removes it from `[book] declined`).
- With a register, run `python devtools/checks/check-requirements.py` once: a VERIFIED row whose test was renamed, or a plan line that names an id no row has (with the default `id_prefix = "FSD"`, a token like `FSD-V3`), now fails the local CI.
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.40` by hand.

**1.7.39** (book plugin v1.0.39): `book verify` N22 says why a Book has no `book-files.lock`: a Book before 1.6, one from 1.6 that has not tracked it yet, or the template's own repository, which it called "a Book before 1.6" (D222). The tooling README's CLI table says `sync-plan` only reads, has rows for `fingerprint` and `fsd-page`, and says `check-commit-msg.py` lets the AI attribution through unless a project refuses it (D220, D221). In the plugin release it pins, each skill's description names only when to use it and what it is not for, 5,495 characters from 8,920, so the session's skill listing no longer cuts them short. By hand:
- `/book:upgrade` takes the README and the N22 change into the files the project never changed; nothing else to do.
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.39` by hand.

**1.7.38** (book plugin v1.0.38): no template change. In the plugin release it pins, `/book:progress` rechecks every open task, not only those the new merges reach, and says when its fetch failed; `/book:lead-tracker` calls a repository change in progress only where a branch or an open pull request carries it. By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.38` by hand.

**1.7.37** (book plugin v1.0.37): no template change. In the plugin release it pins, `/book:lead-tracker` splits each owner's list into development (ends in a change to the repository or a deployment) and non-development. By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.37` by hand.

**1.7.36** (book plugin v1.0.36): a commit message may carry the line a person's own AI tool adds (`Co-Authored-By: Claude ...`). The shared `.claude/settings.json` no longer blanks Claude Code's `attribution`, so each person's own setting decides; a project may still refuse it. By hand:
- A project that wants its commit messages to name no tool adds `[commits]` with `attribution = "refuse"` to `factory.toml`: the commit-msg hook and CI then turn it away, as before this release.
- One whose `.claude/settings.json` the upgrade keeps deletes its `attribution` block (or keeps it on purpose) and moves `ref` to `v1.0.36`.

**1.7.35** (book plugin v1.0.35): no template change. The plugin release it pins has a complete privacy policy (every service its skills reach, what is sent and whose credentials are used), and `/book:publish-guides` runs its script under PowerShell's `RemoteSigned` policy instead of `Bypass`. By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.35` by hand.

**1.7.34** (book plugin v1.0.34): no template change. The plugin release it pins has Claude download nothing, for the Claude plugin directory's policy: `/book:setup` and `/book:upgrade` give the person the commands to fetch the pinned Book release in their own terminal, then check the copy's commit and tree. By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.34` by hand.

**1.7.33** (book plugin v1.0.33): `book verify` no longer reads the `*None open*` row, which closing the last open defect leaves in `docs/defects.md`, as a defect, so such a project reads READY again (D219). By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.33` by hand.

**1.7.32** (book plugin v1.0.32): the dotnet pack's generated API contracts list every declared status by its number; one such as `304` was listed as `0` (D217). The Book's own self-tests pass on GitHub Actions again: 32 of them read the runner's `GITHUB_REPOSITORY` (D218). By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.32` by hand.
- A project with the dotnet pack runs `python3 devtools/checks/gen-api-contracts.py` after the upgrade and commits the
  result, in the same pull request: the contracts check fails while a `0` is still listed.

**1.7.31** (book plugin v1.0.31): the FE guides publisher (`Publish-FeGuidesToDrive.ps1`) shows its own error when it stops early and removes its `-Worktree` worktree, and a `-WhatIf` run no longer ends with exit 1 (D216). The plugin adds `/book:lead-tracker`, the project lead's private list of everything still open, kept outside the repository; the AI guide names it. By hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.31` by hand.
- A project whose own `AI-DEVELOPMENT-GUIDE.md` the upgrade keeps adds the `/book:lead-tracker` row under `/book:write-for`.
- A worktree an earlier failed publish left behind, named `fe-guides-*`, shows in `git worktree list`; remove it with
  `git worktree remove --force <path>`.

**1.7.30** (book plugin v1.0.30): a hotfix. `book upgrade` named its diff file from the project's path as given, so where that path resolved to another spelling (a Windows 8.3 short name such as `SALMAN~1`, which the temporary folder often has) the report failed and the factory self-tests failed with "is not in the subpath" (D215). Nothing to do by hand beyond 1.7.29's steps; a project already on 1.7.29 takes it with `book upgrade --apply`.

**1.7.29** (book plugin v1.0.30): fixes from upgrading the first projects to 1.7.28. `book upgrade` writes its diff file to the checkout's git directory in a worktree too; every git child the Book starts fails at once rather than wait for a credential prompt (`book verify` hung once); the AI guide's skill table lists `/book:release-notes` once; and `/book:upgrade` fetches the installed release's tag with the template, so `--apply` records the new version the first time. `ci-local.sh` names the run that holds its folder instead of failing with "Permission denied", and the test runner stops its workers when it is stopped and says `INTERRUPTED` for a run that was cut off; the upgrade report also names a line in the project's own AI guide or tooling README that still says `book pr` is Bitbucket-only. **`book plan-check` read only Bitbucket's branch variable, so GitHub's `book` check failed on every pull request: it reads `GITHUB_HEAD_REF` now (no change to `book.yml`).** A non-.NET project's `[guard] applied` and `never_by_hand` may still hold migration paths its first install wrote: the upgrade report names them, and a person removes them. A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.30` by hand.
- A project whose own `AI-DEVELOPMENT-GUIDE.md` lists `/book:release-notes` twice deletes the old row, the one marked
  `(fe-guides pack)`: release notes belong to every Book since 1.7.25.
- **The two files a project owns and the upgrade never refreshes**, `AI-DEVELOPMENT-GUIDE.md` and `devtools/README.md`:
  compare each with its skeleton (`devtools/factory/book-template/skeletons/AI-DEVELOPMENT-GUIDE.md.tmpl`,
  `devtools-README.md.tmpl`) and take what 1.7.25 to 1.7.29 changed: the whole *Which docs skill* table (a row for every skill),
  `book pr` and `book pr-check` on GitHub as well as Bitbucket (the README's `pr open` row says "Bitbucket or GitHub"),
  *Turning CI on*, and *The pull request description*. Two more lines changed in the same files: the AI guide's *Old names*
  table (`/release-notes` now reads `/book:release-notes`, with no "(fe-guides pack)"), and the README's packs line (`/book:release-notes`
  "applies in every Book", not only with the fe-guides pack) and its `Without a Bitbucket or GitHub remote` sentence.
- **The owners comment in `factory.toml`**: an upgrade never writes that file, so the new comment does not arrive. Add it
  above `[ai_files] owners`: `# account_id is what CI and the pull request check trust. name is only the owner's own
  git config user.name (any case): the pre-commit note compares the two to say "an owner" or "not an owner", and decides nothing.`
- A stack-free Book (`stack = "none"`): `book review-scope` now places tooling paths (`devtools/`, `.claude/`, `.githooks/`,
  `.github/`); nothing to do by hand.

**1.7.28** (book plugin v1.0.29): fixes found taking the Book into GitHub projects. `book upgrade --apply` now merges
the Book's ignore rules into the project's `.gitignore` and creates the folders the release names (`docs/release-notes/`),
as `book init` does. `book.yml` passes the pull request's number as an argument (`ai-files "<n>"`, never `--number`), and a
manual run of it checks against the repository's default branch; `book pr-check` and `book ai-files` also read GitHub
Actions' `GITHUB_REF` and `GITHUB_BASE_REF`. `book ai-files` uses the pull request's own `[ai_files]` while the destination
names no owner and is not `solo`, so the PR that adds the first owners (or `solo = true`) can pass. `ci-local.sh` runs every
self-test folder and names each that failed; `book.yml` runs the owner step last, so its failure on a first upgrade PR stops no other
check, and `book verify` runs `check-workflow.py`; the pre-commit note honours a `solo` the destination does not have yet; the Book's
self-tests start `git` again when Windows fails to start it. `book upgrade` writes its diff file to `.git/book-upgrade-<version>.diff` (`--diffs <path>` still names another), not the temporary folder; `devtools/README.md` has *The pull request description* (the project's own copy: take it from the skeleton by hand). `book upgrade --apply` writes text files with LF on Windows too; `book config <key>` prints a list one per line; `book verify` asks for `[ai_files]` owners on GitHub as on Bitbucket, and the upgrade report names a `factory.toml` comment that still says `book pr whoami` is Bitbucket-only (correct it by hand: each owner runs it on GitHub too). The github pack's own self-test and *Turning CI on* test no longer fail in a
project (they skip outside the template): a project that marked `test_book.py` an accepted difference for them can drop
that. The github workflow uses `actions/checkout@v5` and `actions/setup-python@v6`. The AI guide's *Which docs skill* table
names every skill. A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.29` by hand.
- **`check-workflow.py` reads only `[checks] workflow_files`** (default `.github/workflows/book.yml`, the Book's own).
  A project that keeps its own `ci.yml` beside `book.yml` needs nothing: it is not read. To hold it to a time limit on every
  job and no bare `push`, list it: `workflow_files = [".github/workflows/book.yml", ".github/workflows/ci.yml"]`. A project
  that edited the script to read only `book.yml` takes the Book's again. A project on a 1.7.25 to 1.7.27 workflow takes the
  new `book.yml` (or keeps its own and changes `--number "<n>"` to `"<n>"`, and `github.base_ref` to a variable with
  the default branch as its fallback).
- `AI-DEVELOPMENT-GUIDE.md` is the project's own file: add the six rows the table lacked (`baseline`, `outline-api`,
  `progress`, `release-notes`, `sync-sources`, `sync-threads`) if it kept its copy.
- `[ai_files]` `owners`: each `name` is that person's `git config user.name` (any case), which the pre-commit note compares;
  `account_id` is what CI trusts.

**1.7.27** (book plugin v1.0.28): `book init` takes `code_dirs` (a list of folders from the repository root; `["src"]`
when left out), and for any other answer writes `[plans] code_paths` and `[impact] source_roots` in `factory.toml`, so a
project whose code is not under `src/` has branches tied to plans and `book impact` reading the right folders. No change
for a project that keeps `src/`. A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.28` by hand.
- A project whose code is not under `src/` sets `[plans] code_paths` and `[impact] source_roots` to its folders (a project
  that already did needs nothing).

**1.7.26** (book plugin v1.0.27): fixes found installing the Book in six brownfield projects. `book init` merges the
Book's ignore rules into an existing `.gitignore` between two marker lines, makes every hook in `.githooks/` executable
(a project that sets `core.fileMode=false` too), and writes neutral documents with no .NET, FSD, tracker or QA-suite
placeholder text when the project has none (`fsd_link = "none"`, `jira_site = "none"`, stack `none`): `architecture.md`,
`docs/CLAUDE.md`, the requirements index, `project.md`, `open-questions.md`, the AI guide, `tests/CLAUDE.md`. Migration
globs under `[guard]` are written only with the dotnet pack. New settings: `[ai_files] solo = true` (a project of one
person: no second reviewer is asked for), `[hooks] pre_commit_extra = [...]` (a project's own pre-commit steps, run after
the Book's: a project with its own `.githooks/pre-commit` moves its steps there and takes the Book's hook), `[skills]
what_next = "require"` (without it a project's own skill with no `## What next` is a warning), and the file
`devtools/checks/private-data-fixtures.txt` (a fake token a test must hold: `<path glob> | <kind> | <reason>`, read as the
commit holds it). Fixed: the `factory.toml` header no longer holds a literal FILL marker (verify's N20 never cleared); N10
reads `**State:**`; the question ledger accepts `n/a (no FSD)` for **In FSD text**; `gen-task-rollup.py` writes LF; only
`defects-closed.md` starts with `## Fixed`; rules and messages say "while CI is not live", and `devtools/README.md` has
*Turning CI on*; the github pack adds `check-workflow.py` (a time limit on every job, no bare push trigger); the
pre-commit hook regenerates `docs/project.md`'s counts when a ledger is staged; `check-book.py` warns on a broken link in
the archive; `ci-local.sh` runs the Book's self-tests only when the branch changes `devtools/` or `.githooks/` (or on
`--full`); `run-self-tests.py` with no folder runs every `[commands] self_tests` folder. A 1.7 project upgrades with
`book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.27` by hand.
- A project with its own `.githooks/pre-commit` (declined or `CHANGED`): move its steps into scripts, list them under
  `[hooks] pre_commit_extra`, and take the Book's hook.
- A project of one person sets `[ai_files] solo = true`.
- A project that keeps fake tokens in tests lists them in `devtools/checks/private-data-fixtures.txt` (the file is new).

**1.7.25** (book plugin v1.0.26): `book pr` (show, comments, open, describe, comment, post, resolve, whoami)
and `book pr-check` work on GitHub as on Bitbucket: the host is read from `origin` (or Actions' `GITHUB_REPOSITORY`),
and the token is read inside the tool, as before (`GITHUB_TOKEN` in CI; a person's own stored credential for
anything done in their name). `book ai-files` passes an owner's own PR, or one an owner approved on its current head commit, and
`book protection` reads classic branch protection (a ruleset is not read, and it says so); either one that cannot
read says *Could not check* and never passes. `book verify` asks a person to confirm that the owners' review is
required in CODEOWNERS and the branch protection. A new `github` pack adds `.github/workflows/book.yml`,
the Book's checks on a pull request (a Book names `bitbucket` or `github`, never both). A build's release notes
belong to every Book: `docs/release-notes/` and its owner row move from the fe-guides pack to the core, and a
build's file is `<env>-build-<n>.md` (`qa`, `uat`, `prod`; `qa-build-<n>.md` stays the QA form). A 1.7 project
upgrades with `book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.26` by hand.
- Two files a project owns are not changed by an upgrade, so take what applies from the template's skeletons by hand:
  `AI-DEVELOPMENT-GUIDE.md` (the release-notes skill, `book pr` on GitHub, the docs-skill table) and `devtools/README.md`
  (the `book pr` and release-notes sections).
- A project on GitHub adds `"github"` to `[book] packs`, and `book upgrade --apply` writes
  `.github/workflows/book.yml` (a project that keeps its own workflow lists the file under `[book] declined`). It
  adds its stack's build and test steps after the Book's, and turns on branch protection and CODEOWNERS for the
  files that steer the AI (`[ai_files] paths`) in the repository's settings.
- A project without the fe-guides pack creates `docs/release-notes/` with a `.gitkeep`, if it has none.

**1.7.24** (book plugin v1.0.25): the guard refuses a search that would print the closed history
(`docs/archive`) into the session without naming it; `[guard] archive_search` sets `refuse`, `warn` or `off`
(D178). A `SessionStart` hook (`devtools/factory/hooks/session_status.py`) adds `docs/project.md`'s generated
Task progress and Open tasks to every session, capped by `[book] session_status_chars` (0 turns it off) (D179).
`book plan-check` refuses a branch whose code changes are tied to no plan; the local CI, the Bitbucket pipeline
and `book pr open` run it, and a defect fix (`fix/…`), a chore (`chore/…`) or a promotion needs none (D180).
A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- Set `[plans] code_paths` to where the project's code lives (the default is `src/**`), and check
  `exempt_branches` holds the branch prefixes the project uses for fixes and chores. Before the first push, run
  `python devtools/book.py plan-check` on the open feature branches.
- One whose `.claude/settings.json` the upgrade keeps adds the `SessionStart` hook from the template's copy, and
  moves `ref` to `v1.0.25`.
- One that declines `devtools/checks/ci-local.sh` or `bitbucket-pipelines.yml` carries the
  `book.py plan-check --base …` step into its own copy, after `gen-task-rollup.py --check`.

**1.7.23** (book plugin v1.0.24): a promotion pull request (qa into uat) runs `sh devtools/checks/ci-local.sh
--base origin/<destination>`, which compares its task rows, tier, branch checks and AI files line with the
branch it merges into, not `base_ref`; `gen-task-rollup.py --check` and `book ai-files --list` take the same
`--base` (D176). `book deploy check` says a settings check that timed out, did not reach the box or failed before
comparing checked nothing, naming `[deploy] ssh_seconds` for a timeout, and lists missing settings only when the
settings script lists them (D177). A 1.7 project upgrades with `book upgrade --apply`,
then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.24` by hand.
- One that declines `devtools/checks/ci-local.sh` carries D176 into its own copy: the `--base` argument, the base
  it sets in place of `base_ref`, the changed paths it hands `book impact --ci`, no carried tier with `--base`,
  and `--base "$base"` on the `gen-task-rollup.py --check` and `book.py ai-files --list` lines.

**1.7.22** (book plugin v1.0.23): `close_defect.py` finds a defect in any table under `## Open`, so a ledger
grouped by holder closes rows under every heading (D173). A change only to a smoke test (`[tier] out_of_process`,
from the deploy pack: `**/Smoke/**`) runs the build tier, not the full one (D174). The guard's refusal of a change
to `requirements/` now says that a file put there by mistake, or a snapshot to replace, is the person's to move
by hand (D175). A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.23` by hand.
- A project that keeps deployed-host tests outside a `Smoke` folder lists their globs in `factory.toml` `[tier]
  out_of_process`; one that sets its own `[guard] read_only_reason` adds the D175 sentence to it.
- A project with in-process tests under `Smoke/` (not `[SmokeTest]`) narrows that glob in `[tier] out_of_process`,
  or keeps those files under an `[impact] cross_cutting` glob: cross_cutting, `[tier] high` and a module match
  still win over `out_of_process`, so such a file keeps the full tier.

**1.7.21** (book plugin v1.0.22): `book deploy check` no longer stops on a box with a slow disk (D172).
`docker system df` has its own time limit and only warns when it runs out; an SSH call with no limit of its own
(the probe, the `--fix` commands, the settings check, the smoke lock) takes `[deploy] ssh_seconds`; a probe that
is cut off says which step it was in. A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.22` by hand.
- A box whose probe still runs out of time raises `ssh_seconds` (default 120) or `docker_df_seconds` (default
  30) in `factory.toml` `[deploy]`.

**1.7.20** (book plugin v1.0.21): the release-script tests no longer run in projects (D166), and the template's
release now makes a project and runs its self-tests (`release.py --project-check`). The upgrade report shows the
template's change to a file the project declined, to carry by hand, and the local-CI carry test no longer reads
a declined `ci-local.sh` (D167); `book verify` no longer takes a skill folder holding only `__pycache__` for a
skill (D168); `upgrade --apply` rewrites a stale rules table in `devtools/README.md` and stages it, so the
upgrade's first commit passes the hook (D169); check-rules refuses `book impact` as a rule's enforcer (D171). A
1.7 project upgrades with `book upgrade --apply`, then by hand:
- In the project's own `CLAUDE.md` files, a rule marked `*[enforced: book impact…]*` now fails check-rules: name
  the check that enforces it, or drop the marker; then `python devtools/checks/check-rules.py --write`.
- In `devtools/README.md`, the guard's "What it cannot see" reads "runs unless it writes a file or matches a
  known credential read" (D170).
- A `[book] drift_accepted` entry or `declined` workaround added only for D166 or D167 comes out.
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.21` by hand.

**1.7.19** (book plugin v1.0.20): the guard sees more ways onto a protected branch (`git checkout -`,
`@{-N}`, `symbolic-ref`, rebase's branch, a fetch refspec, D152), more credential printers and the options
around them (D153), commands run through wrappers such as `flock`, `uv run`, `op run`, `su -c` or `parallel`
(D154), and no longer distrusts every variable after a `read` with a redirect (D155). `upgrade --apply` keeps a
wrapped `[book]` array whole (D156) and stamps nothing when the installed version is unknown (D157);
check-rules, `pr open`, local CI and the private-data scan are tighter (D158-D160); `close_defect.py` is safe
to re-run (D161). A 1.7 project upgrades with `book upgrade --apply`, then by hand:
- `devtools/README.md` is the project's own: carry over from the 1.7.19 skeleton
  (`devtools/factory/book-template/skeletons/devtools-README.md.tmpl`) the `requirements_register.py` row, the
  settings and lock paragraphs, the guard's "What it cannot see", the `book defects classify` row and
  `book verify --self-tests`; then run `python devtools/checks/check-rules.py --write` (the enforced-rule count
  drops by one: `book impact` no longer counts as enforcing a rule; drop the same marker from the project's
  own `CLAUDE.md` files too).
- Optional: in `docs/CLAUDE.md`, replace the copied "FSD wins" bullet with a link to
  `.claude/book/rules.md#features` (D165).
- One whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.20` by hand.

**1.7.18** (book plugin v1.0.19): the guard refuses a git command or a branch built when it runs (`git "$x"
origin main`, D147) and more credential read-outs (`gh auth status --show-token`, the macOS Keychain, `pass`,
`op read`, `aws configure get`, an npm token, D148); its deadline no longer leaks between calls, so its own
tests, and the local CI that runs them, stop failing on a busy machine (D150); a `while read -r f` loop no
longer makes it refuse a write to `"$TEMP/..."` (D151). A test about the template's own plugin pin no longer runs in
projects (D146); a project with the bitbucket pack is on Bitbucket whatever its `origin` URL (D149);
`close_defect.py` reads bolded ids and escaped pipes (D150). A 1.7 project upgrades with `book upgrade --apply`;
one whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.19` by hand.

**1.7.17** (book plugin v1.0.18): asked in plain words to deploy, Claude answers first "type `/book:deploy`" and
then stops, reading no deploy settings (`.claude/book/rules.md`). `devtools/release.py` bumps a release in the
template's own repository (not shipped). Plugin v1.0.18's `/book:setup` installs this release, so a new Book no
longer starts on 1.7.14 without the D144 and D145 fixes. A 1.7 project upgrades with `book upgrade --apply`; one
whose `.claude/settings.json` the upgrade keeps moves `ref` to `v1.0.18` by hand.

**1.7.16** (book plugin v1.0.17, unchanged): `test-trend.py` counts tests on macOS, and a template-only test no
longer runs in projects (D145). A 1.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.15** (book plugin v1.0.17, unchanged): one self-test's fixture made executable on disk, so it passes on
Linux and macOS (D144). A 1.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.14** (book plugin v1.0.17): the rest of the review's findings. The guard refuses token read-outs in
`python -c`, `.env` files, PowerShell-built command names, existing git aliases that push, and asks before links
made inside the project and a `git stash pop` of protected files (D140); its hook tries `python` before the
`python3` shim. Verify follows the project: owner checks are N/A off Bitbucket, `fsd_link = "none"` needs no FSD
snapshot, a pin older than the release's own (`plugin_pin`) is named, and a brownfield init writes
`.claude/settings.book-proposal.json` beside a kept settings file (D141). `devtools/skills/close_defect.py` closes a
defect without reading the archive (D142). `.mcp.json`, `.git/hooks/**`, `.factory/**` and `.github/**` are AI
files. A 1.7 project upgrades with `book upgrade --apply`; one with its own `[ai_files] paths` or `[guard] ask`
adds `.factory/**` and `.github/**` to both, and one whose `.claude/settings.json` the upgrade keeps moves its hook
to try `python` first and `ref` to `v1.0.17`.

**1.7.13** (book plugin v1.0.16): the guard closes the bypasses a security review found (D126-D134): odd
Windows path forms, a session working from above the project, credential read-outs, a switch to a protected
branch followed by a commit or push, lower-level pushes, a time limit, inline code, every MCP tool, and more
credential stores. The hook now runs `devtools/factory/hooks/run_guard.py` (new), which keeps the guard's compiled
form between calls, and asks before writes to `.mcp.json`, `.git/hooks/` and `~/.claude/` hooks, skills and
`CLAUDE.md`. `book upgrade --apply` keeps the version when the installed one cannot be rebuilt (D136) and says what
it leaves unstaged (D135); `book init` from a plain copy sets the hooks executable (D137); `jira_site = "none"`
leaves no Jira slot (D138); `book verify` no longer runs the self-test suites, which the local CI runs (`--self-tests` runs
them too, D139). A 1.7 project upgrades with `book upgrade --apply`; a project whose
`.claude/settings.json` the upgrade keeps (CHANGED or CONFLICT) merges the new hook command and matcher
(`mcp__.*`) and moves `ref` to `v1.0.16` by hand, and one with its own `[ai_files] paths` or `[guard] ask` adds
`.mcp.json` and `.git/hooks/**` to both.

**1.7.12** (book plugin v1.0.15): a new Book gets `devtools/factory/deltas.py`, without which every `book` command
failed (D125), and `devtools/checks/test_requirements_register.py`. A 1.7 project upgrades with
`book upgrade --apply`; one that already holds `deltas.py` (copied by hand) keeps it as it is. A project whose
`.claude/settings.json` the upgrade keeps (CHANGED or CONFLICT) moves its plugin `ref` to `v1.0.15` by hand:
`book verify` accepts any pin from `plugin_min` (1.0.9) up, so an older pin would otherwise stay.

**1.7.11** (book plugin v1.0.14): `plugin_min` rises to 1.0.9, the oldest plugin whose skills run this template's
scripts. The guard's hook no longer runs Python once just to test it, tries `py -3` too, and refuses a call when no
Python can run the guard, or when the guard file is missing; the guard finds the repository without starting git; pre-commit runs the Book's checks
in one Python process (`devtools/checks/run-checks.py`, new); `check-rules.py` reads git's file list once. The
shared settings no longer switch off another plugin (`superpowers`): a person who has it on in their own
settings now has it on in the project too, and turns it off for themselves in `.claude/settings.local.json`
(`"enabledPlugins": {"superpowers@superpowers-marketplace": false}`) if they want it off. A 1.7 project upgrades with
`book upgrade --apply`; a project whose `.claude/settings.json` or `.githooks/pre-commit` it changed itself merges
the template's new hook command and check lines by hand.

**1.7.10** (book plugin v1.0.12): skill fixes only (the plugin) and one script help line. A 1.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.9** (book plugin v1.0.11): the guard no longer misreads a move or rename of a protected path; the Drive publisher accepts a guide whose title holds a slash; `sync-plan` reads a last-sync line naming any base branch; `task-evidence.py` reads GitHub merge commits; and `requirements reconcile` counts only commits that say `applies delta <stamp>`. A 1.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.8** (book plugin v1.0.10): requirements deltas (`book requirements delta`, `reconcile`, a base-aware `sync-plan`, and a capture day under `[requirements.sources]`). A 1.7 project upgrades with `book upgrade --apply`; set `capture_day` in `factory.toml` if Friday is not the weekly capture day.

**1.7.7** (book plugin v1.0.9): the plugin ships one agent, `book:reviewer`. The `book:tester` agent is retired: the Book's self-tests already run in local CI, and it was the plugin's only part that could edit files. Plugin v1.0.7 to v1.0.9 also reword a few lines the plugin directory's check misread as reading a credential. A 1.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.6** (book plugin v1.0.6): one fix (D120) and a new skill. The skill scripts' self-tests no longer fail now and then on Windows when an antivirus or indexer holds a `__pycache__` their cleanup removes. Plugin v1.0.6 adds `/book:sync-threads`, which brings the FSD's comment threads in line with the open and resolved questions, each change only after the person approves. A 1.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.5** (book plugin v1.0.5): two fixes (D118, D119). A Book set up by `/book:setup` from a downloaded release is no longer NOT READY at its first verify: `book init --target` and `verify --target` read the target repository's own private settings (names only), so N18 judges them instead of "could not check". The bitbucket pack's pipeline runs the skill scripts' self-tests in a step of their own, on PowerShell's Alpine image, and fails on a skip, so the Drive publisher's tests run there too. A 1.7 project upgrades with `book upgrade --apply`; where its `bitbucket-pipelines.yml` is its own, move the `devtools/skills` line into the new `skills-self-test` step as the template has it.

**1.7.4** (book plugin v1.0.4): four fixes (D114-D117). The guard, the checks and the skill scripts no longer read a failure as a pass (D115-D117); `book config` exits 3 for a key nothing sets; `book upgrade --apply` names a file settled by hand that the drift check will report. The shared `.claude/settings.json` approves no command. From 1.7.0 it approved the read-only commands the plugin's skills run, for every session; each release's reviews still found one that could write a file or move a branch (`git branch --list --no-list -D`, `book review-scope --range=--output=<file>`). Now each command a skill runs asks, and each person may allow the ones they trust for themselves. A 1.7 project upgrades with `book upgrade --apply`; where its `.claude/settings.json` differs from the template, delete its `permissions` block.

**1.7.3** (book plugin v1.0.3): one fix (D113). The 1.7.2 approvals still let a session run a program or write elsewhere without asking (`git grep -rO<program>`, `git fetch origin +dev:main`, `dotnet build -p:OutputPath=…`), because a list of a command's dangerous flags is never complete. Such a command is now approved in its exact forms only, or not at all: `git grep`, `dotnet build` and `dotnet test` ask, `git fetch` is approved as `git fetch origin`, the self-tests by their four folders, and the plugin's skills search with the Grep tool. A 1.7 project upgrades with `book upgrade --apply`; where its `.claude/settings.json` differs from the template, take the `permissions` block as it is.

**1.7.2** (book plugin v1.0.2): one fix (D112). The shared approvals in `.claude/settings.json` let a session write a file or run a program without asking: `git diff`, `git log` and `git show` with `--output`, `git fetch --upload-pack`, `git grep -O`, `defects classify --apply`, `pdftotext` to a file. Open rules now end at a word (`git diff *`), the commands that may write are exact, and `ask` rules hold the flags that write or run a program; `devtools/skills/test_skill_permissions.py` matches commands against the rules as Claude Code does. `book verify`'s Drive folder check (N17) reads the guide publisher in `devtools/skills/`. A 1.7 project upgrades with `book upgrade --apply`; where its `.claude/settings.json` differs from the template, take the `permissions` block as it is.

**1.7.1** (book plugin v1.0.1): one fix (D111). A new Book's self-tests failed, so `book verify` could not say READY: three comments in `devtools/skills/` cited ids that a new project's ledger does not define. Plugin v1.0.1 installs this release and deletes its downloaded copy in a way that works on Windows. A 1.7.0 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.7.0** (book plugin v1.0.0): the skills' scripts move into the Book. The book plugin from 1.0.0 holds no script and pre-approves nothing beyond reading files; its eight scripts (`next_id.py`, `guides_check.py`, `permission_map.py`, the four FSD and ledger helpers and `Publish-FeGuidesToDrive.ps1`) are now `devtools/skills/`, with their self-tests, run by `[commands] self_tests` and the local CI like the others. `.claude/settings.json` gains `permissions.allow`: the read-only commands the skills run (`git log`, `git diff`, the Book's reports and checks), so a skill does not stop to ask for them. It applies to every session, so it holds nothing that changes a file, a branch, a review verdict or anything outside the repository, and `devtools/skills/test_skill_permissions.py` keeps it so: those steps ask. A 1.6 project upgrades with `/book:upgrade`; where its `.claude/settings.json` differs from the template, take the `permissions` block as it is. `plugin_min` stays 0.8.0, and plugin 0.9.0 still works with this Book.

**1.6.8** (book plugin v0.9.0): the pin moves to v0.9.0, the plugin release that works on any codebase. Its `/book:setup` fetches this release into a repository that has no Book and installs it there; in a repository without a Book every other skill offers `/book:setup` instead of failing. `plugin_min` stays 0.8.0: nothing in the Book needs the new plugin. One fix (D110): before a new repository's first push, `book verify` takes the protected-paths check as N/A, not COULD NOT CHECK, so a new Book can be READY. A 1.6.7 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.7** (book plugin v0.8.0, unchanged): two fixes for a new Book. `book verify` takes the requirements register (`docs/requirements/<module>.md`) as the record of the requirements, where it asked a 1.6 Book for the retired matrix and so never said READY (D108). A new repository can make its first commit with the hooks on: before the first push the protected-paths check has no base to compare and says so, where it refused (D109). A 1.6.6 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.6** (book plugin v0.8.0, unchanged): one fix. `book sync-plan` left `docs/archive/` in its delta set, so a closed defect or an answered question made the sync re-read history; it now leaves the archive out and says so. A 1.6.5 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.5** (book plugin v0.8.0): two fixes and a rule. `book impact --block` reads the requirements register in a 1.6 Book, where it read the retired traceability matrix and called a built module unbuilt (D106), and `book impact` ties requirement ids from the register's Tests cells; `book review-scope` gives a reason when nothing changed (D107). The Book's rules say Claude never creates, edits or moves an issue in a work tracker; it suggests one. The plugin's 0.8.0 skills close a fixed defect with `/book:raise close`, plan a module's tests with `/book:fact-check before-build`, write the register, read the base branch from `base_ref`, and suggest tickets in `/book:progress`. The pin and `plugin_min` move to v0.8.0. A 1.6.4 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.4** (book plugin v0.7.1): the plugin's `/book:publish-guides` skips `_template.md`; without it the dry run failed with "Illegal characters in path" because the template's title has `<` and `>`. The pin and `plugin_min` move to v0.7.1. A 1.6.3 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.3** (book plugin v0.7.0, unchanged): one fix. A second self-test copied into every project built a fresh Book from the project's own plan template, so it failed in a project whose copy differs; it now runs only in the Book's own repository. A 1.6.2 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.2** (book plugin v0.7.0, unchanged): one fix. A self-test copied into every project scanned the project's own
docs and README for project names, so it failed in every real project; it now scans them only in the Book's own repository
and the shipped template everywhere. A 1.6.1 project upgrades with `book upgrade --apply`; nothing is done by hand.

**1.6.1** (book plugin v0.7.0, unchanged): fixes only. N7 no longer asks for a file `[book] skip_skeletons` or
`[book] declined` leaves out. The dotnet rules and review checklists point Compose placeholders to
`[deploy.compose_placeholders]`, name no other project's types, and no longer link to a document only another pack
creates (a dotnet Book without the deploy or fe-guides pack failed check-book on it). A project that declines
`check-test-setup.py` in `[book] declined` can commit again: the pre-commit hook and the local CI run print
"declined" and go on, the Bitbucket pipeline step prints "check-test-setup.py is not in this project (declined),
skipped." and goes on, and `check-rules.py` counts its two rules as declined; the upgrade report then asks for one
step, `python devtools/checks/check-rules.py --write`, committed. A 1.6.0 project upgrades with
`book upgrade --apply`; apart from that step nothing is done by hand.

**1.6.0** (book plugin v0.7.0):

- **Read the report first.** From 1.5 the upgrade adds a section, *The 1.6 move*: each `CLAUDE.md` loses the
  blocks that are the Book's (they now load from `.claude/book/` by an `@` import) and keeps the rest under
  *This project's own rules*; `factory.toml` loses each key equal to the Book's defaults (`book config --json`
  prints the merged view, which the move never changes). `--apply` writes both. Read what each `CLAUDE.md`
  keeps: a block that says a Book rule in other words stays, and is yours to delete.
- **CONFIRM items**, each named in the report: a list that holds the Book's default and more (move the more to
  `[extend.<table>]` to keep the Book's later additions); run `/book:check-sources` once to give each open
  question its **State**; run `book defects classify` (then `--apply`) to give each open defect its **Type**
  and **Source**; run `python devtools/checks/check-rules.py --write`; and, for each file in
  `[book] drift_accepted` (every Book file the project had changed), move the change to a setting or its
  `CLAUDE.md`, or `[book] declined`, then take the entry out.
- **The drift check.** `devtools/factory/book-files.lock` records the Book's files as the upgrade wrote them;
  check-book fails a commit that changes one (`[book] drift_accepted` makes it a warning, with a reason).
- **Move the plugin pin** to `ref = "v1.0.4"` where the upgrade did not (verify N16 says so).
- **A pack's optional document** the project does not keep: `[book] skip_skeletons = ["docs/ui-standard.md"]`,
  and neither verify nor the upgrade asks for it again.
- **While a CONFLICT is left** `book_version` stays 1.5.x (`[book] pending_merge`, as in 1.5.1): the move is
  written on the first `--apply` and not repeated on the next. Keep `[book] pending_merge_for` while you take
  files off the list.
- **`SPLIT` files are yours now, never to delete:** a dotnet Book's `src/CLAUDE.md` and its nested ones import
  the stack's rules from `.claude/book/dotnet/`.
- **Defaults that come back:** on the run that splits `factory.toml`, the report names each setting and code
  rule the installed release wrote that the project had removed, which the defaults now give again. Set a
  setting again in `factory.toml`; switch a code rule off with `[[code_rules]]`, its `id` and `enabled = false`.
  A settings comment that is not the template's is kept, and named.
- **The defaults files are needed:** a 1.6 Book whose `book-defaults*.toml` is missing has unreadable settings
  (the guard refuses every call, naming the file, which a person restores; check-book names it too), never an
  emptied guard. `[book] declined` can never name a defaults file or a `.claude/book/` file.
- **The requirements register:** a Book with an old audit (`docs/Audit/spec-traceability.md`) converts it once
  with `python devtools/book.py requirements import` (report first, then `--apply`); the report keeps naming
  it until then. The import keeps every id and every audit cell (a column the register has no place for, and a
  table with no ID column, go to `docs/requirements/evidence/`), fails if a cell is lost or a link breaks, and
  names in CONFIRM lines what a person decides: an id held twice, and a dated pass section to merge into its
  modules by hand. The register (`docs/requirements/<module>.md`) is then checked at every commit;
  `.claude/book/docs.md`, *Requirements register*, has its rules.
- **`book config --json`** with no key prints the whole merged settings.

**1.5.1** (book plugin v0.6.1):

- **Move the plugin pin**: upgrade updates `.claude/settings.json` to `ref = "v0.6.1"` where the project has not
  changed it. Installing the plugin (`claude plugin install book@book-plugins --scope project`) writes that file
  back with its keys in another order and nothing else changed: harmless, revert it with
  `git checkout .claude/settings.json`.
- **Requirements read-me files**: a `requirements/` read-me that is still its skeleton, but for its LINKS and
  *Last checked* lines, is offered BEHIND with its old skill names renamed (`/requirements-check` becomes
  `/book:check-sources`), and `--apply` writes it. A read-me the project wrote its own text into is named in a
  CONFIRM note, line by line: rename those names by hand in the upgrade's pull request (a read-me may be edited
  in place; check-sources' capture step is still Phase 4, Capture).
- **The fe-guides pack**: `docs/fe-integration-guides/_template.md` arrives NEW. A missing
  `docs/ui-standard.md` is named in a MISSING note with its skeleton: start it from that skeleton and fill it,
  since `book verify` now asks for it.
- **Your own copies of the skeletons**: the `factory.toml` header ("Read by devtools/book.py") and the AI
  guide's note on the settings rewrite changed in the template; a project's copies are its own, so carry them
  over by hand if you want them. The Cursor rule and `AGENTS.md` are the template's, and upgrade updates them.
- **A conflict left by `--apply`** keeps `book_version` at 1.5.0 and is listed in `[book] pending_merge`:
  carry the template's change over (the report's diff), take the file off the list, and run `--apply` again.
- **An open question headed with `**Recommendation:**`** where `[book] recommendation_heading` sets another
  now fails check-book: rename the heading.
