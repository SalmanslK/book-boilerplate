# AI-assisted development on the Book Boilerplate

A map of how the team works with Claude Code here — not a second rulebook. The rules are
[`CLAUDE.md`](CLAUDE.md) and the nested files; where this guide and they differ, they win.

## Summary

- **The repository teaches the assistant.** Every session reads `CLAUDE.md`; a nested `CLAUDE.md` loads in
  its folder. A rule that matters is written there, and where a check can hold it, marked *[enforced]*.
- **Plan before code.** A feature's plan in `docs/plans/` and its row in `docs/project.md` come first.
- **The guard** refuses in-session what the rules forbid; a wrong refusal is a guard bug to report.
- **Skills** are the habits; **agents** are second pairs of eyes. Neither replaces a person at a gate.

## Skills

Each skill says when to use it in its own description. The flow of a change:
`/book:impact` → plan → code and self-tests → `/book:self-review` → `/book:commit` → `/book:ship` (the local CI, the
description, the pull request when the person asks) → `/book:peer-review` by a teammate. `/book:flow` lists the ready-made
recipes for this and seventeen other situations, and walks one.

### Which docs skill

Documentation skills differ by **what they compare**:

| Skill | Compares | Posture |
|---|---|---|
| `/book:check-sources` (`/book:check-sources all` for every source) | our snapshots ↔ the client's live documents | Run first when requirements are in play; "could not check" is a valid result |
| `/book:check-consistency` | docs ↔ each other | Reports before changing |
| `/book:check-docs` | docs ↔ code, neither presumed right | Reports before changing; owns `references/comparison-checklist.md` |
| `/book:update-docs` | docs ← code you already trust | Applies changes |
| `/book:fact-check` | specification ↔ plan ↔ code ↔ tests | Evidence or `UNVERIFIED`; writes only `docs/Audit/` |
| `/book:check-permissions` | who may do what: the FSD's role rules ↔ authorization §2 ↔ the code | Reports gaps; writes nothing |
| `/book:trim` | docs ↔ their own size | Trims and archives; reports before changing |
| `/book:plan` | a new plan ← the FSD | Writes the draft; the person approves it |
| `/book:raise` (`defect` or `question`) | one ledger entry ← a finding | Writes the row; never posts an FSD comment unasked |
| `/book:write-for` | a short message ← the Book, for one non-engineer | Drafts only; never sends |
| `/book:lead-tracker` | the lead's private list of what is open ← the Book, git and the pull requests | Kept outside the repository; acts on nothing in it |
| `/book:upgrade` | the Book ↔ a newer template | Reports, applies on approval |
| `/book:flow` | which skills a situation needs, in order ← its recipe | Lists the 18 recipes, or walks one; stops at each approval |
| `/book:baseline` | the missing owner documents ← the FSD, else the code | Writes only what is absent or a skeleton; shows each for approval |
| `/book:outline-api` | a plan's §6 API ← the wireframes and the FSD | Writes the draft; stops for agreement |
| `/book:progress` | plans and `project.md` ← what merged | Lands through a pull request |
| `/book:release-notes` | a build's notes ← what merged for that environment | Writes on approval |
| `/book:sync-sources` | the whole Book ← new client requirements | Runs the skills above in order; stops at each approval |
| `/book:sync-threads` | the FSD's comment threads ← the Book's open questions | Changes nothing before approval |

### Old names

The Book's skills and agents are the **book plugin**'s, each called `/book:<name>`, and its command is `book`
(`python devtools/book.py <command>`). The old names do nothing from v1.5: no stub answers them, and
`devtools/factory/factory.py` is no command. **If you type an old name, use this instead:**

| Old name | Use instead |
|---|---|
| `/requirements-check` | `/book:check-sources` |
| `/requirements-sync` | `/book:sync-sources` |
| `/api-contract-draft` | `/book:outline-api` |
| `/change-impact` | `/book:impact` |
| `/project-progress` | `/book:progress` |
| `/review-branch` | `/book:self-review` |
| `/review-pr` | `/book:peer-review` |
| `/commit`, `/ship`, `/raise`, `/write-for` | `/book:commit`, `/book:ship`, `/book:raise`, `/book:write-for` |
| `/fsd-audit` | `/book:fact-check` |
| `/docs-vs-code` | `/book:check-docs` |
| `/docs-update-from-code` | `/book:update-docs` |
| `/docs-consistency` | `/book:check-consistency` |
| `/docs-trim` | `/book:trim` |
| `/book-setup`, `/plan-feature`, `/book-upgrade` | `/book:setup`, `/book:plan`, `/book:upgrade` |
| agent `book-reviewer` | agent `book:reviewer` |
| `/deploy`, `/deploy-dev-qa` (deploy pack) | `/book:deploy` |
| `/check-guides`, `/fe-guides-check` (fe-guides pack) | `/book:check-guides` |
| `/publish-guides`, `/fe-guides-publish` (fe-guides pack) | `/book:publish-guides` |
| `/release-notes` (fe-guides pack) | `/book:release-notes` |
| `factory <command>` (`python devtools/factory/factory.py`) | `book <command>` (`python devtools/book.py`) |

The plugin is pinned to a release tag (`ref` in `.claude/settings.json`'s `extraKnownMarketplaces`), so a
new plugin release reaches the project only through a reviewed change: take one by moving `ref` in a pull
request. `book verify` refuses an unpinned plugin or one older than the template needs.

**The shared `.claude/settings.json` approves no command** (Book D114): each command a skill runs asks first.
To stop being asked for one you trust, add it to your own `.claude/settings.local.json` (not committed)
or `~/.claude/settings.json`, never to the shared file. The guard asks before any change to either.

**Installing the plugin rewrites `.claude/settings.json`.** `claude plugin install book@book-plugins --scope
project` writes the file back with its keys in another order and no change to what it says, so `git status` shows
it changed. That is harmless: revert it with `git checkout .claude/settings.json`.

## Agents

| Agent | Use it to |
|---|---|
| `book:reviewer` | Read a branch that changes the Book against its rules; read-only, no verdict |

## Practical guidance

- One unit of work per session; "what is left" comes from `docs/project.md` and the plans' Tasks.
- Blocked means stop: say what was blocked, why, and what would unblock it.
- Never paste a token into a conversation; a tool that needs a credential holds it itself.

## Keeping this guide current

A new skill that compares or writes documents gets a row in *Which docs skill*, and a new agent a row in *Agents*, in the change that adds it.
