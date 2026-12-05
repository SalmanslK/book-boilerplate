#!/usr/bin/env python3
"""
Bump the Book to a new release in every place that names it, in this repository (the template's own), and say
what is left to do by hand (RELEASING.md).

    python devtools/release.py 1.7.17                    # the Book's version; the plugin pin stays
    python devtools/release.py 1.7.17 --plugin 1.0.18    # also pin a new book plugin release
    python devtools/release.py 1.7.17 --check            # print what would change, write nothing

It writes: `version` and (with --plugin) `plugin_pin` in devtools/factory/book-template/manifest.toml,
`book_version` in devtools/factory/factory.toml, the `"book_version"` values in the two test files, and (with
--plugin) the plugin `ref` in .claude/settings.json. A --plugin release must be newer than the current pin
(the same one only with --allow-same-plugin). It refuses unless this is the template's own repository and
every one of those places is found exactly where it is expected. Not shipped to projects.
"""
from __future__ import annotations

import argparse
import re
import sys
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("version")
    parser.add_argument("--plugin", default=None, help="the book plugin release to pin, e.g. 1.0.18")
    parser.add_argument("--allow-same-plugin", action="store_true",
                        help="let --plugin name the release already pinned (never an older one)")
    parser.add_argument("--check", action="store_true", help="say what would change; write nothing")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    root = Path(args.root)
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
