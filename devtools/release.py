#!/usr/bin/env python3
"""
Bump the Book to a new release in every place that names it, in this repository (the template's own), and say
what is left to do by hand (RELEASING.md).

    python devtools/release.py 1.7.17                    # the Book's version; the plugin pin stays
    python devtools/release.py 1.7.17 --plugin 1.0.18    # also pin a new book plugin release
    python devtools/release.py 1.7.17 --check            # print what would change, write nothing
    python devtools/release.py --project-check           # make a project from this template, run its self-tests

It writes: `version` and (with --plugin) `plugin_pin` in devtools/factory/book-template/manifest.toml,
`book_version` in devtools/factory/factory.toml, the `"book_version"` values in the two test files, and (with
--plugin) the plugin `ref` in .claude/settings.json. A --plugin release must be newer than the current pin
(the same one only with --allow-same-plugin). It refuses unless this is the template's own repository and
every one of those places is found exactly where it is expected. Not shipped to projects.

--project-check makes a throwaway project from this template (`book init`, stack none) and runs its self-test
suites there: a test only the template can pass fails in every project (Book D145, D146, D166), and the
template's own runs never see it.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"\d+\.\d+\.\d+")


def edits(book: str, plugin: str | None, current: str) -> list[tuple[str, re.Pattern, str, int]]:
    """(file, pattern, replacement, how many it must match). The tests name older versions on purpose: only the
    current release's own is replaced there."""
    now = re.escape(current)
    found = [
        ("devtools/factory/book-template/manifest.toml", re.compile(r'^version = "\d+\.\d+\.\d+"', re.M),
         f'version = "{book}"', 1),
        ("devtools/factory/factory.toml", re.compile(r'^book_version = "\d+\.\d+\.\d+"', re.M),
         f'book_version = "{book}"', 1),
        ("devtools/factory/test_book.py", re.compile(rf'"book_version": "{now}"'), f'"book_version": "{book}"', 1),
        ("devtools/factory/test_book_config.py", re.compile(rf'"book_version": "{now}"'), f'"book_version": "{book}"', 3),
    ]
    if plugin:
        found += [
            ("devtools/factory/book-template/manifest.toml", re.compile(r'^plugin_pin = "\d+\.\d+\.\d+"', re.M),
             f'plugin_pin = "{plugin}"', 1),
            (".claude/settings.json", re.compile(r'"ref": "v\d+\.\d+\.\d+"'), f'"ref": "v{plugin}"', 1),
        ]
    return found


PROJECT = {"name": "Acme", "title": "Acme Shop", "slug": "acme", "env_prefix": "ACME_", "stack": "none",
           "mode": "greenfield", "base_branch": "dev", "protected_branches": ["dev", "main"], "git_host": "bitbucket",
           "ci_live": False, "jira_site": "", "jira_key": "", "fsd_label": "FSD", "fsd_link": "",
           "fe_drive_folder_id": "", "owners": []}


def project_check(root: Path) -> int:
    """Make a project from this template in a temporary folder and run its self-test suites there."""
    sys.path.insert(0, str(root / "devtools/factory"))
    import book
    import book_config
    failed = []
    with tempfile.TemporaryDirectory(prefix="book-project-check-") as folder:
        target = Path(folder)
        subprocess.run(["git", "init", "-q", str(target)], check=True)
        text, _ = book.init(target, PROJECT, book.load_manifest(), root, book.real_runner)
        if "MISSING" in text:
            print(f"project-check: init left files MISSING:\n{text}", file=sys.stderr)
            return 1
        for suite in book_config.load(target)["commands"]["self_tests"]:
            done = subprocess.run([sys.executable, "devtools/checks/run-self-tests.py", suite], cwd=target,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace")
            lines = (done.stdout + done.stderr).strip().splitlines()
            summary = next((line for line in reversed(lines) if line.startswith(("OK", "FAILED"))), "no result")
            print(f"{'passed' if done.returncode == 0 else 'FAILED'} {suite}: {summary}")
            if done.returncode != 0:
                failed.append(suite)
                print("\n".join(line for line in lines if line.startswith(("FAIL:", "ERROR:"))), file=sys.stderr)
    if failed:
        print(f"project-check: {len(failed)} suite(s) fail in a project made from this template", file=sys.stderr)
        return 1
    print("project-check: every suite passes in a project made from this template")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("version", nargs="?")
    parser.add_argument("--project-check", action="store_true",
                        help="make a project from this template and run its self-tests there (Book D166)")
    parser.add_argument("--plugin", default=None, help="the book plugin release to pin, e.g. 1.0.18")
    parser.add_argument("--allow-same-plugin", action="store_true",
                        help="let --plugin name the release already pinned (never an older one)")
    parser.add_argument("--check", action="store_true", help="say what would change; write nothing")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.project_check:
        return project_check(root)
    if not args.version:
        parser.error("the version is required, unless --project-check")
    for value in filter(None, (args.version, args.plugin)):
        if not SEMVER.fullmatch(value):
            print(f"release: {value!r} is not x.y.z", file=sys.stderr)
            return 2
    manifest = root / "devtools/factory/book-template/manifest.toml"
    if not manifest.is_file() or 'name = "Boilerplate"' not in manifest.read_text(encoding="utf-8"):
        print("release: this is not the Book template's own repository", file=sys.stderr)
        return 2
    current = re.search(r'^version = "(\d+\.\d+\.\d+)"', manifest.read_text(encoding="utf-8"), re.M)
    if not current:
        print("release: the manifest names no version", file=sys.stderr)
        return 1

    def key(text: str) -> tuple[int, ...]:
        return tuple(int(part) for part in text.split("."))
    if key(args.version) <= key(current.group(1)):
        print(f"release: {args.version} is not newer than the current {current.group(1)}", file=sys.stderr)
        return 2
    if args.plugin:
        pin = re.search(r'^plugin_pin = "(\d+\.\d+\.\d+)"', manifest.read_text(encoding="utf-8"), re.M)
        if pin and (key(args.plugin) < key(pin.group(1))
                    or (key(args.plugin) == key(pin.group(1)) and not args.allow_same_plugin)):
            print(f"release: --plugin {args.plugin} is not newer than the current pin {pin.group(1)}"
                  + ("" if key(args.plugin) < key(pin.group(1)) else
                     " (--allow-same-plugin keeps the same pin on purpose)"), file=sys.stderr)
            return 2
    planned: dict[str, str] = {}
    for rel, pattern, replacement, count in edits(args.version, args.plugin, current.group(1)):
        path = root / rel
        raw = planned.get(rel) or path.read_bytes().decode("utf-8")
        hits = len(pattern.findall(raw))
        if hits != count:
            print(f"release: {rel} names it {hits} time(s), not {count}: nothing written", file=sys.stderr)
            return 1
        planned[rel] = pattern.sub(replacement, raw)
    for rel, text in planned.items():
        print(f"{'would update' if args.check else 'updated'} {rel}")
        if not args.check:
            (root / rel).write_bytes(text.encode("utf-8"))
    if not args.check:
        print(f"\nNext (RELEASING.md): the v{args.version} entry in UPGRADE-NOTES.md and the fixed defects' rows, the "
              "local CI, then commit; the person fast-forwards main, tags and pushes"
              + (f"; then the plugin's v{args.plugin} pointing at this commit." if args.plugin else "."))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
