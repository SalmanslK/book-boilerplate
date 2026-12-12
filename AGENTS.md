# Agent instructions (Boilerplate)

This repository's authoritative assistant rules live in [`CLAUDE.md`](CLAUDE.md).

**Follow `CLAUDE.md` for every session** — layout, git and branch rules, docs ownership, security and
testing. Feature state is not in `CLAUDE.md`; it lives in [`docs/project.md`](docs/project.md).
If this file and `CLAUDE.md` disagree, `CLAUDE.md` wins. `docs/` and `tests/` each have their own
`CLAUDE.md` with that folder's rules. A stack pack adds more (only when its pack is installed: the dotnet
pack's `src/`, `src/Boilerplate.API/` and `src/Boilerplate.Persistence/`). `.cursor/rules/` points Cursor at them by glob.

## Skills and agents

The Book's skills and its agent (`reviewer`) come from the **book plugin**, called
`/book:<name>` in Claude Code, a pack's skills among them. The project's own skills, if it adds any, go under
`.claude/skills/`, which Cursor also loads — do not copy them under `.cursor/`.

Each skill says when to use it in its own description; how the documentation skills differ is
[the AI guide's table](AI-DEVELOPMENT-GUIDE.md#which-docs-skill) — not repeated here.

## Tooling note

- **Claude Code** loads `CLAUDE.md`, the book plugin's skills and agents, and the project's own `.claude/skills/`.
- **Cursor** loads this file / `CLAUDE.md` (via rules) and `.claude/skills/`.
- Do not invent a second rulebook under `.cursor/` — point at `CLAUDE.md`.
