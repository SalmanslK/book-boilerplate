# Book Boilerplate

A starting point for any project that wants **the Book**: one set of documents that says what is being
built, why, how, and what is done, kept true by checks, and worked on by Claude Code under rules a person
approves. Copy it into a new project, or install it into an existing repository. Version: `book_version`
in `devtools/factory/factory.toml`.

## The idea

- **The Book** is `docs/` plus the `CLAUDE.md` files plus `requirements/`. One owner document per topic;
  requirements are read-only snapshots; a plan comes before code; defects and questions are logged the
  day they appear; closed items move to `docs/archive/`. Start at [docs/README.md](docs/README.md).
- **The checks** (`devtools/checks/`) keep the Book honest, run by the git hooks in `.githooks/` and by
  `ci-local.sh` before a pull request.
- **The guard** (`devtools/factory/hooks/guard.py`) refuses, inside a Claude Code session, what the rules
  say never to do.
- **The skills** and **agents**, from the book plugin (`/book:<name>`), are the habits: commit, review,
  audit, sync, report.

## Install

Python 3.11+, git and a POSIX `sh` (on Windows, Git Bash's) are needed everywhere.

**Supported**

| | Works | Not yet |
|---|---|---|
| Git host | Bitbucket: `book pr`, `book protection`, `book ai-files` | GitHub and others: those three commands stop and say so; the rest of the Book works |
| OS | Windows, Linux and macOS: the self-tests run on all three in `.github/workflows/self-tests.yml` (the tools are standard-library Python and `sh`) | The FE-guides Drive publisher needs Windows PowerShell |
| Optional tools | `curl` (Bitbucket), `rclone` (Drive), `ssh` (the deploy pack), `pdftotext` (FSD PDFs) | — |

**A new repository (greenfield):**

```
git init my-project
# write my-project/book.toml with the answers (the /book:setup skill asks them)
python devtools/book.py init --target my-project
```

**An existing repository (brownfield):** on a `chore/book-setup-<slug>` branch, with `mode = "brownfield"`
in `book.toml`. Init creates only what is absent and reports every existing file `KEPT`; the hooks are
switched on as the last stage.

`book.toml` answers: `name`, `title`, `slug`, `env_prefix`, `stack` (`none`, `dotnet`, `pytest`), `packs`
(`deploy`, `bitbucket`, `github`, `fe-guides`; the `dotnet` stack is one layout, `src/<Name>.API` and `src/<Name>.Persistence`, and any other project uses `none`), `mode`, `base_branch`, `protected_branches`, `git_host`, `ci_live`,
`jira_site`, `jira_key`, `fsd_label`, `fsd_link`, `fe_drive_folder_id`, `owners`. An empty string means
"not yet" and leaves a slot to fill; `jira_site = "none"` says the project keeps no Jira, `fsd_link = "none"` that it has no FSD yet, and
`fe_drive_folder_id` is asked for only with the `fe-guides` pack. `owners` is a list of tables, one per owner:
`owners = [{ name = "A Person", account_id = "<their Git host account id>" }]`, or `[]` for none yet.

Then fill the `<!-- FILL -->` slots until `python devtools/book.py verify` says **READY**.

## Upgrade

Init records the template version in the project's `devtools/factory/factory.toml` (`book_version`).
From a newer checkout of this repository (its `v<version>` tags rebuild the installed version):

```
python devtools/book.py upgrade --target my-project            # drift report, read-only
python devtools/book.py upgrade --target my-project --apply    # update what it may
```

The report says, for every file the template owns, whether the project's copy is current, behind the
new template (never changed by the project), changed by the project, or changed by both. It shows a diff
for each file a person decides on (CONFLICT, CHANGED, UNKNOWN, and from 1.5 the 1.6 move's changes to each
`CLAUDE.md` and `factory.toml`) and lists each such file once, under *For a person*; the diffs of the files
`--apply` simply takes (BEHIND and NEW) go to a file the report names (`--diffs <path>` chooses it). An
unchanged file of the Book's own template copy (`devtools/factory/book-template/`) that the new template
dropped is RETIRED: `--apply` removes it. `--apply` updates only the files the project never changed,
lists the rest for a person, and bumps `book_version` - unless a file changed by both (CONFLICT) or deleted
by the project (REMOVED) is left: then `book_version` stays, the files are listed in `[book] pending_merge`,
and every report and `book verify` names them until each is merged and taken off the list, when the next
`--apply` bumps it. It never touches the project's own content:
the documents init wrote from skeletons, plans, ledgers, `requirements/`.

### Upgrade notes

What a person does by hand when taking each release, newest first: [UPGRADE-NOTES.md](UPGRADE-NOTES.md).

## Work in this repository

```
git config core.hooksPath .githooks
python devtools/checks/run-self-tests.py devtools/factory/hooks
python devtools/checks/run-self-tests.py devtools/factory
python devtools/checks/run-self-tests.py devtools/checks
python devtools/checks/run-self-tests.py devtools/skills
python devtools/book.py verify
```

The rules are [CLAUDE.md](CLAUDE.md); the tooling is [devtools/README.md](devtools/README.md).

## Licence

Licensed for use only: see [LICENSE](LICENSE). You may install and use it in the projects you
work on; you may not redistribute it, or present it as your own, without the author's written
permission. Copyright (c) 2026 Salman Khan.

A project made from the boilerplate chooses its own licence for its own code; the Book's files
inside it stay under the boilerplate's licence.
