# Defects — what was wrong, and what happened to it

**Status:** `Live` · **Owner of the record:** whoever finds the defect

What is wrong with what we built, from any source. **Open rows are in full; fixed ones are one line
each**, with the full row in [`archive/defects-closed.md`](archive/defects-closed.md). How to write a
row, and when a finding is not a defect: [the Book's rules for documents](../.claude/book/docs.md#defects).

**Status** (open rows): `Open` · `Mitigated` (harm contained, cause remains) · `Partial` (part fixed) ·
`Blocked — <Q id or party>`.

## How to use it

1. **Add a row the day a defect is confirmed**, in [Open](#open), with the next `D<n>`.
2. **Put the id in the fixing commit's message.**
3. **When it is fixed:** move the full row to [`archive/defects-closed.md`](archive/defects-closed.md)
   and add a one-line entry to [Fixed](#fixed). Never delete a row; never reuse an id.

## Open

**Sev**, in plain words: 🔴 critical, fix before anything else (security, data lost or wrong, a main flow
broken) · 🟠 high, fix before the next release · 🟡 medium, has a workaround · 🔵 low, minor.

| Id | Sev | Status | Type | Source | Defect | Where | Note |
|---|---|---|---|---|---|---|---|
| D97 | 🔵 | Open | tooling-ci | developer: the first project's Book upgrade | **Known limit:** a project cannot add its own check to the pre-commit hook, `ci-local.sh` or CI without declining those files, which then stop receiving the Book's updates | `.githooks/pre-commit`, `devtools/checks/ci-local.sh` | A settings hook for project checks is planned: [v1.7 plan task 3](plans/book-v1.7.md#3-tasks), designed in [v1.6 plan §9.2](plans/book-v1-6-common-split.md#92-planned-for-the-next-minor-release-project-checks-in-the-hooks); found 2026-11-24 |

### Numbering

Ids are `D<n>`, never reused; how to take one is [the Book's rules for documents](../.claude/book/docs.md#ids--d-q).

## Fixed

One line per fixed defect: id, what it was, and the commit or release that fixed it.

- **D1** — a dotnet Book's review checklist held every check twice, and no `[review_scope]`. Fixed in v1.2.3.
- **D2** — the packs' test modules shared one module teardown. Fixed in v1.2.3.
- **D3** — two template-only tests ran in installed Books. Fixed in v1.2.3.
- **D4** — the renamer turned the word "boilerplate" into the slug. Fixed in v1.2.3.
- **D5** — verbatim template paths renamed; a pack and a core file at one path. Fixed in v1.2.3.
- **D6** — a flaky settings test. Fixed in v1.2.3.
- **D7** — client names and client-domain words in the template. Fixed in v1.2.3.
- **D8** — init left generator-written files unstaged. Fixed in v1.2.3.
- **D9** — broken links in a new Book. Fixed in v1.2.3.
- **D10** — a new Book failed `check-book` on owners and nested instruction files. Fixed in v1.2.3.
- **D11** — a malformed `owners` crashed init. Fixed in v1.2.3.
- **D12** — copied self-tests leaned on this repository's settings. Fixed in v1.2.3.
- **D13** — upgrade reported a file the project never had as DROPPED. Fixed in v1.2.3.
- **D14** — verify asked for a live credential once a private file existed, though the FSD is delivered as a file. Fixed in v1.2.4.
- **D15** — the hook tests failed where sh is not on PATH (PowerShell on Windows). Fixed in v1.2.4.
- **D16** — the packs carried a source project's ports, filter, interface and scoping column. Fixed in v1.2.5.
- **D17** — the test database's name was built from the slug. Fixed in v1.2.5.
- **D18** — N20 read the template's name where it was the English word. Fixed in v1.2.5.
- **D19** — upgrade could not decline a pack file. Fixed in v1.2.5.
- **D20** — a review loaded an older copy of its skill from the session's start folder, so its fingerprint differed. Fixed in v1.2.5.
- **D21** — the contracts generator missed routes mapped outside the endpoint files. Fixed in v1.2.6.
- **D22** — a plain `.Map(` with a local, verbatim or named pattern escaped the contracts cross-check. Fixed in v1.2.6.
- **D23** — the contracts generator's section titles held a source project's stage name. Fixed in v1.2.6.
- **D24** — the impact rule for the API contracts missed route files outside `Endpoints/`. Fixed in v1.2.6.
- **D25** — skills linked one step short of the docs-branch rule; a comment named the wrong owner of the Effort line. Fixed in v1.2.6.
- **D26** — `non_route_calls` accepted a framework route call such as `MapGet`. Fixed in v1.2.7.
- **D27** — an extension helper's static-form call failed to bind, and an overload's message did not say why. Fixed in v1.2.7.
- **D28** — `check-fe-guides.py` did not read a *Last checked* field its header wraps across two lines. Fixed in v1.2.8.
- **D29** — the dotnet pack's self-tests imported the fe-guides pack's check, so a dotnet Book without that pack could not run them. Fixed in v1.2.8.
- **D30** — `factory book init` did not record the stack and packs in a new Book's `factory.toml`, so its verify and pack checks saw none installed. Fixed in v1.2.9.
- **D31** — `factory book upgrade` offered a rename stub (NEW) for an old skill name the project never had. Fixed in v1.3.3.
- **D32** — the dotnet pack's contracts generator wrote "tenant scoping" whatever the project's `[book] scoping_word`. Fixed in v1.3.3.
- **D33** — `check-fe-guides` read the contracts' first *Response schemas* section as every type changed, so every FE guide looked unchecked. Fixed in v1.3.3.
- **D34** — a syntax error in a pack's Python file passed the boilerplate's self-tests, which never import the packs' tests. Fixed in v1.3.3.
- **D35** — `check-fe-guides` named each unowned route twice when its row was reworded. Fixed in v1.3.4.
- **D36** — `factory book upgrade` never asked about unversioned routes in the contracts that no FE guide or `[fe_guides] owners` entry owns. Fixed in v1.3.4.
- **D37** — the ai-files owner tests edited the first `owners` list in `factory.toml`, which is the `[fe_guides]` list once that section has one. Fixed in v1.3.4.
- **D38** — `/check-guides` asked a guide to name any dotted string assigned to a name, such as an application's name, as an error code. Fixed in v1.3.4.
- **D39** — the book plugin was not pinned to a release, so each plugin release reached projects unreviewed, and no check tied the plugin's version to the template's. Fixed in v1.3.4.
- **D40** — the copied `ShippedTextTests` failed a project on its own defect ids in template-owned files it keeps changed. Fixed in v1.4.1.
- **D41** — the guard refused `book deploy revert --to <sha>`, reading `--to` as an abbreviated `--target`. Fixed in v1.5.0.
- **D42** — `book impact` said "Nothing changed" for paths that reach nothing. Fixed in v1.5.1.
- **D43** — `book impact` printed `../../../` links in the terminal. Fixed in v1.5.1.
- **D44** — upgrade never offered the FE guide template, and verify did not ask for the fe-guides pack's docs. Fixed in v1.5.1.
- **D45** — devtools scripts failed on an em dash under a Windows console's code page. Fixed in v1.5.1.
- **D46** — the `factory.toml` skeleton said factory.py reads it. Fixed in v1.5.1.
- **D47** — requirements read-me files kept old skill names, and upgrade never offered the new ones. Fixed in v1.5.1.
- **D48** — the Cursor rule said the skills live under `.claude/skills/`. Fixed in v1.5.1.
- **D49** — nothing said the plugin install reorders `.claude/settings.json`. Fixed in v1.5.1.
- **D50** — `book upgrade --help` printed `usage: book book`. Fixed in v1.5.1.
- **D51** — check-book let an open question carry the template's recommendation heading in place of the project's. Fixed in v1.5.1.
- **D52** — the dotnet pack's review checklist lacked check 161. Fixed in v1.5.1.
- **D53** — the guard missed shortened and combined `git push` delete, force, `--all` and `--mirror` flags. Fixed in v1.5.1.
- **D54** — the guard let a local branch be deleted by `update-ref -d`, or a protected one moved by `branch -f`, `-m`, `-M` or `update-ref`. Fixed in v1.5.1.
- **D55** — the guard did not judge a deploy started by `-c` code that runs `book.py` other than through `runpy`. Fixed in v1.5.1.
- **D56** — `book upgrade --apply` recorded the new version over an unmerged CONFLICT, which the next report then hid. Fixed in v1.5.1.
- **D57** — the upgrade named the old plugin pin in the run that had just moved it. Fixed in v1.5.1.
- **D58** — upgrade and the plugin's id lookup resolved a release by its bare name, which a branch of that name could answer. Fixed in v1.5.1.
- **D59** — a fresh dotnet Book's first commit was refused by the contracts and ERD generators and by the protected-paths check. Fixed in v1.5.1.
- **D60** — book plugin skills gave commands their `allowed-tools` did not pre-approve (plugin v0.6.1). Fixed in v1.5.1.
- **D61** — `book verify` failed every defect row in the 1.6 shape, which check-book accepts. Fixed in v1.6.0.
- **D62** — `book requirements import` let a second audit section for a module overwrite the first. Fixed in v1.6.0.
- **D63** — a deleted Book defaults file silently emptied the guard's read-only and ask lists, and the drift check did not see it. Fixed in v1.6.0.
- **D64** — `book defects classify` split a cell on an escaped pipe or one in a code span, shifting the row's columns. Fixed in v1.6.0.
- **D65** — the 1.6 settings split deleted a project's own comment above a key equal to its default. Fixed in v1.6.0.
- **D66** — the 1.6 move's report claimed keys it did not add, and its split left lines above the import and an empty parent table. Fixed in v1.6.0.
- **D67** — the upgrade called the dotnet nested `CLAUDE.md` files DROPPED and named the template's paths as MISSING. Fixed in v1.6.0.
- **D68** — nothing said to keep `[book] pending_merge_for` while merging, and removing it relisted merged files. Fixed in v1.6.0.
- **D69** — a default the project had removed came back unannounced, and a default code rule could not be switched off. Fixed in v1.6.0.
- **D70** — `book config --json` with no key, given for the whole merged view, failed. Fixed in v1.6.0.
- **D71** — `[book] declined` naming the defaults file emptied the guard's lists unseen. Fixed in v1.6.0.
- **D72** — the guard's refusal over a broken or missing settings file did not name the file. Fixed in v1.6.0.
- **D73** — the Book's tools split a table row's cells four different ways. Fixed in v1.6.0.
- **D74** — `book requirements import` misfiled rows and dropped columns whose headers it did not know by exact name. Fixed in v1.6.0.
- **D75** — the requirements import broke the audit's relative links and doubled escaped pipes. Fixed in v1.6.0.
- **D76** — the requirements import made a dated audit pass a module without saying so. Fixed in v1.6.0.
- **D77** — a second upgrade report claimed removed defaults were back and dropped the import reminder. Fixed in v1.6.0.
- **D78** — the 1.6 settings split left orphaned and misleading comments in factory.toml. Fixed in v1.6.0.
- **D79** — the upgrade report buried the decisions under routine diffs and listed DROPPED files repeatedly. Fixed in v1.6.0.
- **D80** — a comment in the requirements import held a client-domain word. Fixed in v1.6.0.
- **D81** — the requirements import read a row with an unescaped pipe shifted and dropped its surplus cells. Fixed in v1.6.0.
- **D82** — the requirements import filed a row by the first status in its history, not its last. Fixed in v1.6.0.
- **D83** — the requirements import broke the archived audit's relative links. Fixed in v1.6.0.
- **D84** — a converted register warned once per id off the id prefix. Fixed in v1.6.0.
- **D85** — a re-run of the 1.6 upgrade printed an empty settings move. Fixed in v1.6.0.
- **D86** — check-book crashed on a tracked document deleted from the working tree. Fixed in v1.6.0.
- **D87** — the upgrade's default diffs file was shared by checkouts with the same folder name. Fixed in v1.6.0.
- **D88** — a converted requirement's Note dropped the status its audit history began with. Fixed in v1.6.0.
- **D89** — the requirements import missed a status move written in words, and said nothing of a cell that did not say which status was current. Fixed in v1.6.0.
- **D90** — the 1.6 upgrade repeated its "run this" CONFIRMs after the work was done. Fixed in v1.6.0.
- **D91** — a later run of the 1.6 move wrote back a `drift_accepted` list a person had removed. Fixed in v1.6.0.
- **D92** — the requirements import gave an ambiguous status cell a status without saying so. Fixed in v1.6.0.
- **D93** — `book verify` N7 required a file `[book] skip_skeletons` declines, because the fe-guides owner table names it. Fixed in v1.6.1.
- **D94** — the dotnet rules sent Compose placeholders to `QA_PLACEHOLDERS` in `check-compose.py`, not `[deploy.compose_placeholders]`. Fixed in v1.6.1.
- **D95** — the hook, local CI, pipeline and rules assumed `check-test-setup.py`, which a project may decline. Fixed in v1.6.1.
- **D96** — the dotnet rules named another project's types and files, and called rules "not enforced yet" that a project may enforce. Fixed in v1.6.1.
- **D98** — the dotnet review checklists named another project's scope interface and test class. Fixed in v1.6.1.
- **D99** — the pipeline's test-setup step was not one YAML string. Fixed in v1.6.1.
- **D100** — `check-rules.py` counted a declined core check as intact. Fixed in v1.6.1.
- **D101** — the hook and local CI took any mention of `check-test-setup.py` for a decline. Fixed in v1.6.1.
- **D102** — the dotnet rules linked to documents another pack creates. Fixed in v1.6.1.
- **D103** — nothing said a project that declines `check-test-setup.py` must rewrite the rules table. Fixed in v1.6.1.
- **D104** — a self-test copied into every project scanned the project's own docs for names, so it failed in every real project. Fixed in v1.6.2.
- **D105** — a link self-test built a fresh Book from the project's own `docs/plans/_template.md`, so it failed in a project whose copy differs. Fixed in v1.6.3.
- **D106** — `book impact --block` read the retired traceability matrix, so it called a 1.6 Book's built module unbuilt. Fixed in v1.6.5.
- **D107** — `book review-scope` with nothing changed gave the dimensions left out no reason. Fixed in v1.6.5.
- **D108** — `book verify` asked a 1.6 Book for the retired traceability matrix, so a new Book was never READY. Fixed in v1.6.7.
- **D109** — a new repository could not make its first commit: the protected-paths check needed `origin/dev` before any push. Fixed in v1.6.7.
- **D110** — `book verify` could not say READY before a new repository's first push: it wanted `origin/dev` fetched when there was no remote. Fixed in v1.6.8.
- **D111** — a new Book's self-tests failed: three comments in `devtools/skills/` cited ids its empty ledger does not define. Fixed in v1.7.1.
- **D112** — the shared approvals let a session write a file or run a program without asking (`git diff --output`, `git fetch --upload-pack`, `defects classify --apply`). Fixed in v1.7.2.
- **D113** — the 1.7.2 approvals still let `git grep -rO<program>`, `git fetch origin +dev:main` and `dotnet build -p:OutputPath=…` through without asking. Fixed in v1.7.3.
- **D114** — the 1.7.3 approvals still let `git branch --list --no-list -D` and `review-scope --range=--output=<file>` through. The shared settings now approve no command. Fixed in v1.7.4.
- **D115** — the guard let some calls through that it exists to stop: another repository named by `--git-dir` or `GIT_DIR`, a protected branch moved by `checkout -B`, `switch -C` or `reset`, files written by tools it did not list, and a guard that could not run let private reads through. Fixed in v1.7.4.
- **D116** — several checks read a failure as a pass: a git or settings error, an unfetched base, a missing lock, or a file git could not read gave "nothing to check" and exit 0. Fixed in v1.7.4.
- **D117** — the skill scripts and the packs' checks passed on errors: an unreadable FSD diff read as no change, a bad `--since` ref compared nothing, an empty test run or a `jq` error passed, and the Drive publisher could put a credential from the remote URL into a Doc. Fixed in v1.7.4.
- **D118** — `book init --target`, run from a downloaded template as `/book:setup` does, reported a new Book NOT READY: N18 could not check the new repository's private settings from the template's copy. Fixed in v1.7.5.
- **D119** — the bitbucket pack's pipeline ran the skill scripts' self-tests where PowerShell is not, so the Drive publisher's tests skipped and the step still passed. Fixed in v1.7.5.
- **D120** — the skill scripts' self-tests failed now and then on Windows: a script they ran wrote a `__pycache__` into the test's temporary folder, and its cleanup raced a scanner holding it (WinError 145). Fixed in v1.7.6.
- **D121** — a book plugin release could install a Book that pins an older plugin. Fixed in v1.7.11.
- **D122** — the template's `plugin_min` lagged the plugin its files call. Fixed in v1.7.11.
- **D123** — the guard's hook tested Python on every call, skipped `py -3`, and let a failed guard run through. Fixed in v1.7.11.
- **D124** — the shared settings switched off another plugin in every project. Fixed in v1.7.11.
- **D125** — a new Book did not get `devtools/factory/deltas.py`, so every `book` command failed. Fixed in v1.7.12.
- **D126** — odd Windows path forms and a cwd above the project slipped past the guard. Fixed in v1.7.13.
- **D127** — writes that steer later sessions did not ask. Fixed in v1.7.13.
- **D128** — credentials could be read out through other spellings or handed to a program. Fixed in v1.7.13.
- **D129** — one command could switch to a protected branch and then commit or push. Fixed in v1.7.13.
- **D130** — lower-level pushes and `wsl git push` were not recognised. Fixed in v1.7.13.
- **D131** — a long command could outlast the hook's time limit. Fixed in v1.7.13.
- **D132** — inline code in other interpreters was not judged. Fixed in v1.7.13.
- **D133** — MCP tools other than Drive were not judged, and `readAndDelete` read as a read. Fixed in v1.7.13.
- **D134** — more credential stores and two kinds of writer were not covered. Fixed in v1.7.13.
- **D135** — the upgrade's message said every file was staged. Fixed in v1.7.13.
- **D136** — an upgrade from a copy with no tags bumped the version anyway. Fixed in v1.7.13.
- **D137** — init from a plain copy left the git hooks not executable. Fixed in v1.7.13.
- **D138** — answers that meant "none" still left slots to fill. Fixed in v1.7.13.
- **D139** — `book verify` took about 20 minutes because it ran every self-test suite. Fixed in v1.7.13.
- **D140** — the rest of the security review's guard gaps were open. Fixed in v1.7.14.
- **D141** — verify asked for what a project's host, FSD or kept settings could not give, and passed an older pin. Fixed in v1.7.14.
- **D142** — a malformed rules-table row, a stale project.md, and closing a defect read the whole archive. Fixed in v1.7.14.
- **D143** — the self-tests had never run outside one Windows machine. Fixed in v1.7.14.
- **D144** — a hook test failed on Linux and macOS because its fixture lost the executable bit. Fixed in v1.7.15.
- **D145** — the test counter read nothing on macOS, and a template-only test ran in projects. Fixed in v1.7.16.
- **D146** — a template-only pin test ran in projects and failed on another plugin pin. Fixed in v1.7.18.
- **D147** — a git command built at run time (`git "$x" origin main`) passed the guard. Fixed in v1.7.18.
- **D148** — password managers and token printers were not refused. Fixed in v1.7.18.
- **D149** — an ssh alias for Bitbucket made the owner checks N/A. Fixed in v1.7.18.
- **D150** — small faults in close_defect.py, release.py and the guard's deadline in tests. Fixed in v1.7.18.
- **D151** — any `read` made the guard refuse writes to `$TEMP/...`. Fixed in v1.7.18.
- **D152** — switches by `-`, `@{-N}`, symbolic-ref, rebase's branch or a fetch refspec reached a protected branch unseen. Fixed in v1.7.19.
- **D153** — credential printers were missed behind global options, run-together flags and missing tools. Fixed in v1.7.19.
- **D154** — wrappers and text-runners beyond the known list hid the command they ran. Fixed in v1.7.19.
- **D155** — `read`'s redirects distrusted every variable, and two messages hardcoded branch names. Fixed in v1.7.19.
- **D156** — `upgrade --apply` could leave a wrapped `[book]` array's lines behind and break `factory.toml`. Fixed in v1.7.19.
- **D157** — upgrade stamped a version and the lock when the installed version was unknown. Fixed in v1.7.19.
- **D158** — check-rules took a template copy for a deleted check. Fixed in v1.7.19.
- **D159** — `pr open` accepted a stale AI-files line; a carried local CI copied stale lines. Fixed in v1.7.19.
- **D160** — the private-data scan missed text after unusual line breaks. Fixed in v1.7.19.
- **D161** — close_defect: own splitter, duplicate row on re-run, line endings, crash with no table. Fixed in v1.7.19.
- **D162** — release.py took a plugin pin no newer than the current one. Fixed in v1.7.19.
- **D163** — RELEASING contradicted the protected-main rule. Fixed in v1.7.19.
- **D164** — the devtools README skeleton was out of step with the live copy. Fixed in v1.7.19.
- **D165** — docs drift across architecture, project, rules, tests and archive docs. Fixed in v1.7.19.
- **D166** — the release-script tests failed in every project. Fixed in v1.7.20.
- **D167** — a declined file's template change went unreported, and a test read the declined `ci-local.sh`. Fixed in v1.7.20.
- **D168** — verify failed on a skill folder holding only Python's cache. Fixed in v1.7.20.
- **D169** — the upgrade's first commit failed on a stale rules table. Fixed in v1.7.20.
- **D170** — the guard's `python -c` wording left out file writes. Fixed in v1.7.20.
- **D171** — check-rules accepted `book impact` as an enforcer. Fixed in v1.7.20.
- **D172** — `book deploy check` timed out on a box with a slow disk, so a deploy could not pass its first step. Fixed in v1.7.21.
- **D173** — close_defect found a defect only in the first Open table. Fixed in v1.7.22.
- **D174** — a smoke-test-only change ran the full local CI tier. Fixed in v1.7.22.
- **D175** — the guard's requirements/ refusal did not say the person fixes a wrong file by hand. Fixed in v1.7.22.
- **D176** — the rollup check compared a promotion PR's task rows with dev, not its destination. Fixed in v1.7.23.
- **D177** — deploy check read a settings-check timeout as missing settings. Fixed in v1.7.23.
- **D178** — a search could print the closed history (docs/archive) into the session. Fixed in v1.7.24.
- **D179** — a session never loaded project.md's status. Fixed in v1.7.24.
- **D180** — nothing refused feature code tied to no plan. Fixed in v1.7.24.
- **D181** — the github pack's own self-test and the release-notes install test installed from the repository they ran in, so they failed in every project; they skip outside the template. Fixed in v1.7.28.
- **D182** — `check-workflow.py` read every `.github/workflows` file, so a project's own `ci.yml` failed it with no way to exclude it; it reads `[checks] workflow_files` (default `book.yml`). Fixed in v1.7.28.
- **D183** — `book ai-files` read `[ai_files]` from the destination once it had the section, even with no owner, so the PR that added the first owners (or `solo`) could never pass. Fixed in v1.7.28.
- **D184** — `book.yml` passed the PR number as `--number`, which `ai-files` and `pr-check` do not take, and a test held the wrong form. Fixed in v1.7.28.
- **D185** — `ci-local.sh` stopped at the first failing self-test folder, hiding the others. Fixed in v1.7.28.
- **D186** — a manual run of `book.yml` had no `github.base_ref`, so it could not name the destination branch. Fixed in v1.7.28.
- **D187** — the PR-number hints named only Bitbucket and the wrong flag; GitHub's `GITHUB_REF` and `GITHUB_BASE_REF` are read. Fixed in v1.7.28.
- **D188** — `book upgrade --apply` did not merge the Book's `.gitignore` block, as `book init` does. Fixed in v1.7.28.
- **D189** — `book upgrade --apply` did not create a folder a release adds (`docs/release-notes/`), and verify failed without it. Fixed in v1.7.28.
- **D190** — the *Turning CI on* test read a project's own `devtools/README.md`, which an upgrade never refreshes, so it failed after every upgrade. Fixed in v1.7.28.
- **D191** — in `book.yml` the owner step ran before the others and, failing on a first upgrade PR, stopped them; it is the last step, and `book verify` runs `check-workflow.py` where the github pack installed it. Fixed in v1.7.28.
- **D192** — the pre-commit note ignored `[ai_files] solo` until it reached the destination branch, so it kept saying the committer was not an owner; the branch's own `solo` counts there (CI still reads the destination's). Fixed in v1.7.28.
- **D193** — on Windows the self-tests sometimes failed when many ran at once, because a `git` process failed to start; the test helpers start it again, a few times. Fixed in v1.7.28.
- **D194** — `book upgrade` wrote its BEHIND and NEW diffs to the system temporary folder, a path with the home folder in it; the default is `.git/book-upgrade-<version>.diff`, named from the project's root, and `--diffs <path>` still wins. Fixed in v1.7.28.
- **D195** — `merge_gitignore` crashed when given its path as a string; it takes either, and verify's `.gitignore` line names `book upgrade --apply` as the fix. Fixed in v1.7.28.
- **D196** — nothing documented what `book pr-check` needs in a description (a Summary and a Test plan heading, an Effort line); `devtools/README.md` and its skeleton now say. Fixed in v1.7.28.
- **D197** — on Windows `book upgrade --apply` wrote the template's CRLF into text files, so git warned on each; text files are written with LF (the `.ps1`, `.bat` and `.cmd` scripts keep theirs). Fixed in v1.7.28.
- **D198** — `book config` refused a list such as `protected_branches`; a list of plain values prints one per line (a table still needs `--json`). Fixed in v1.7.28.
- **D199** — nothing flagged advice in a project's own `factory.toml` that 1.7.25 made untrue (`book pr whoami` is Bitbucket-only), and `book verify` never asked for `[ai_files]` owners on GitHub; the upgrade names such a comment and an empty owners list on a GitHub Book, and verify asks for the owners there. Fixed in v1.7.28.
- **D200** — the 1.7.28 default diff file fell back to the temporary folder in a git worktree, whose `.git` is a file; the path comes from `git rev-parse --git-path`. Fixed in v1.7.29.
- **D201** — `book verify` hung once, most likely on a git child waiting for a credential prompt; every child the Book starts runs with `GIT_TERMINAL_PROMPT=0` and `GCM_INTERACTIVE=never`, so it fails at once instead. Not reproduced. Fixed in v1.7.29.
- **D202** — the AI guide's *Which docs skill* table listed `/book:release-notes` twice; a test holds that no skill is listed twice. Fixed in v1.7.29.
- **D203** — `book upgrade --apply` had to run twice when the installed release's tag was not in the template checkout; `/book:upgrade` fetches that tag before the report, and the tool's message names the exact command. Fixed in v1.7.29.
- **D204** — `check-private-data.py` ran git with the terminal's stdin and no time limit, so a git that waited hung `book verify`; it has neither, and the Book's runner closes stdin. Fixed in v1.7.29.
- **D205** — the tooling README skeleton said `pr open`, `pr-check` and `pr whoami` are for Bitbucket; they work on GitHub too. Fixed in v1.7.29.
- **D206** — `/book:self-review` said `book fingerprint` prints a `Fingerprint:` line; it prints the hash alone, and the skill now says to write the line from it. Fixed in v1.7.29 (plugin v1.0.30).
- **D207** — `book review-scope` had no row for tooling paths on a stack-free Book, so every one loaded as unplaced. Fixed in v1.7.29.
- **D208** — the 1.7.25 to 1.7.28 notes never asked a project to refresh its own AI guide and tooling README, nor gave the owners comment; the 1.7.29 entry does. Fixed in v1.7.29.
- **D209** — the tooling README said the host commands need a Bitbucket remote; they report `N/A` without a Bitbucket or GitHub one. The 1.7.29 notes also name the Old names table and the packs line, which 1.7.25 and 1.7.28 changed without saying. Fixed in v1.7.29.
- **D210** — a second `ci-local.sh` run failed with a bare "Permission denied" while an earlier one held its folder, and stopping a run left its test workers going; the second run says which process holds the folder, the pid file goes when a run ends, and a test shard exits when its runner is gone. Fixed in v1.7.29.
- **D211** — a test run that was cut off was reported as ordinary test failures; a shard that never finished is reported as `INTERRUPTED`, and Ctrl-C ends the run as interrupted (exit 130). Fixed in v1.7.29.
- **D212** — the upgrade's out-of-date-advice check read only `factory.toml`; it reads the project's own AI guide and tooling README too. Fixed in v1.7.29.
- **D213** — the plan check read only `BITBUCKET_BRANCH`, so on GitHub, which checks a pull request out as a detached merge commit, it failed on every pull request, and its error named only Bitbucket; it reads `GITHUB_HEAD_REF` too, as does `check-commit-msg.py --commits`, whose fix-branch id rule had quietly switched off on GitHub. Fixed in v1.7.29.
- **D214** — a non-.NET project kept the `[guard] applied` and `never_by_hand` paths its first install wrote for migrations it does not have; the upgrade report names a path whose folder is absent. Fixed in v1.7.29.
- **D215** — `book upgrade` (report only) failed with "is not in the subpath" when the project's path resolved to another spelling (a Windows 8.3 short name such as `SALMAN~1` in the temporary folder, a symlink, a `..`), so a test suite failed on such a machine; it names the diff file from the resolved path. Fixed in v1.7.30.
- **D216** — the guides publisher's clean-up read a variable set only once the guides are staged, so a run that stopped earlier hid its own error and left its `-Worktree` worktree behind, and every `-WhatIf` run exited 1; the variable is set at the start. Fixed in v1.7.31.
- **D217** — the dotnet pack's generated API contracts listed a response such as `304` as `0`: the generator kept a list of status names and read any other as `0`; it takes the number from the name. Fixed in v1.7.32.
- **D218** — 32 self-tests failed on GitHub Actions since v1.7.25: its `GITHUB_REPOSITORY` made each test's throwaway repository read as a GitHub one; the tests start without a runner's own variables. Fixed in v1.7.32.
- **D219** — `book verify` read the `*None open*` row, which closing the last defect leaves, as a defect, so the project read NOT READY; it skips that row. Fixed in v1.7.33.
- **D220** — `devtools/README.md`'s CLI table called the read-only `sync-plan` a writer, and had no row for `fingerprint` or `fsd-page`. Fixed in v1.7.39.
- **D221** — `devtools/README.md` said `check-commit-msg.py` allows no trailer, while the rules allow the AI attribution unless a project refuses it. Fixed in v1.7.39.
- **D222** — `book verify` N22 called the template repository, and a 1.6+ Book with no lock yet, "a Book before 1.6"; it names which it is. Fixed in v1.7.39.
- **D223** — with AI attribution allowed, `check-commit-msg.py` took any trailer that mentions a tool (`Fixes: cursor paging`); only a tool's own attribution passes. Fixed in `fix/commit-msg-attribution-keys`.
