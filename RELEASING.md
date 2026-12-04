# Releasing the Book and the book plugin

The Book (this repository) and the book plugin (`SalmanslK/book-plugin`) are released as a pair: each Book
release pins the plugin release that installs it, and that plugin's `/book:setup` installs this Book release by its
commit and tree. **The Book goes first**, because the plugin must name the Book's commit.

## 1. The Book, `vX.Y.Z`

On the work branch, with every change committed and reviewed:

1. Bump the version, and pin the plugin release that will install it:
   `python devtools/release.py X.Y.Z --plugin 1.0.N` (`--check` first shows what it changes; leave out
   `--plugin` when the plugin does not change). It writes `manifest.toml` (`version`, `plugin_pin`),
   `factory.toml` (`book_version`), the current version in `test_book.py` and `test_book_config.py`, and
   `.claude/settings.json`'s plugin `ref`, and refuses if any of them is not where it expects. Raise
   `plugin_min` in `manifest.toml` by hand, only when the template's files need a newer plugin.
2. Add the release's entry at the top of [UPGRADE-NOTES.md](UPGRADE-NOTES.md): what changed, the defect ids, and
   what a person does by hand. Record each fixed defect in `docs/archive/defects-closed.md` and
   `docs/defects.md` (*Fixed*).
3. Run every self-test suite and the checks; all pass, none skipped:
   ```
   python devtools/checks/run-self-tests.py devtools/factory/hooks
   python devtools/checks/run-self-tests.py devtools/factory
   python devtools/checks/run-self-tests.py devtools/checks
   python devtools/checks/run-self-tests.py devtools/skills
   python devtools/checks/run-checks.py check-book.py -- check-skills.py -- check-private-data.py --tracked -- check-rules.py --check
   ```
4. Commit as `Release Book vX.Y.Z: <what> (D…); pins plugin v1.0.N` (the hooks run), fast-forward `main` to it,
   tag `vX.Y.Z`, and push `main` and the tag. Note the commit and its tree: `git rev-parse HEAD "HEAD^{tree}"`.

## 2. The plugin, `v1.0.N`

In the plugin repository, on its work branch:

1. Bump `plugins/book/.claude-plugin/plugin.json` `version` to `1.0.N`, and add its entry to `CHANGELOG.md`.
2. Point `/book:setup` at the Book release: in `plugins/book/skills/setup/SKILL.md` the tag, the commit and the
   tree from step 1.4 (they appear on the release line and in the fetch command); the same tag in `README.md`
   and `plugins/book/README.md`.
3. In `tests/test_book_commands.py`: `BOOK_RELEASE` (the Book tag), `BOOK_PINS_PLUGIN` (`v1.0.N`), and the
   script and command lists if the Book changed them.
4. Run `python tests/run.py` (with this repository checked out beside it, the release-pair test reads the tag's
   tree), `claude plugin validate plugins/book` and `claude plugin validate .`. Prove the pin the way setup
   fetches it: `git init`, `git fetch --depth 1 <this repository's URL> <commit>`, then `git rev-parse HEAD
   "HEAD^{tree}"` must print the commit and the tree.
5. Commit as `Release book plugin v1.0.N: <what>; installs Book vX.Y.Z`, fast-forward `main`, tag `v1.0.N`, and
   push `main` and the tag.

## 3. The projects

Each project takes the release on a `chore/book-upgrade-X.Y.Z` branch cut from its base with `--no-track`
(`/book:upgrade`), and merges it by pull request.
