"""
GitHub for the AI tools (`book pr`): a pull request's description and comments, and the writes —
opening a pull request, replacing its description, posting a comment, resolving a review thread — as the
person whose token it is. The same commands as bitbucket.py, so `book pr` runs on either host.

Every answer is turned into the shape bitbucket.py returns (`id`, `state` OPEN/MERGED/DECLINED,
`description`, `source.branch.name`, `source.commit.hash`, `author.account_id`, a comment's `inline`,
`parent` and `content.raw`), so the commands, the description checks and the posting plan are written once.

The token comes from GITHUB_TOKEN (Actions' own variable) or, on a laptop, from git's credential store:
the person's own, asked with GCM_INTERACTIVE=never. An action in a person's name uses only their stored
credential, never the variable. It is passed to curl on stdin and never printed, logged or put on a command
line. A GET is retried on transient errors; a POST or PATCH only when it never left (bitbucket.py's rule).

Beyond `book pr`: the AI-file owners' approval (`ai-files`) reads the PR's reviews and its commits' authors, and the
branch protection read-back (`protection`) reads classic branch protection (a ruleset is not read, and the output
says so). Both need a token that can see them: a person runs `protection` with their own credential.

Python 3.11+, standard library only; curl when there is one.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import bitbucket  # beside this file: the transport helpers and the description checks are shared

NAME = "GitHub"
HOST = "github.com"
API = "https://api.github.com"
API_HOST = urllib.parse.urlsplit(API).hostname
PAGE = 100
REMOTE = re.compile(r"github\.com[:/](?P<repo>[^/\s]+/[^/\s]+?)(?:\.git)?$")
HEADERS = ('header = "Authorization: Bearer {token}"\nheader = "Accept: application/vnd.github+json"\n'
           'header = "X-GitHub-Api-Version: 2022-11-28"\nheader = "User-Agent: book-cli"\n')

Fetch = Callable[[str, str], tuple[int, str]]
Send = Callable[[str, str, str, str], tuple[int, str]]  # url, token, body, method


class GitHubError(Exception):
    """A GitHub read or write that could not be completed, with the reason."""


def fetch_with_curl(url: str, token: str) -> tuple[int, str]:
    curls = bitbucket.curl_binaries()
    if not curls:
        return fetch_with_urllib(url, token)
    try:
        return bitbucket.get_through_curls(curls, url, HEADERS.format(token=token), bitbucket.ATTEMPTS)
    except bitbucket.CurlFailure as failure:
        raise GitHubError(f"{API_HOST} did not answer {url.split('?')[0]}: {failure}") from None


def fetch_with_urllib(url: str, token: str) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "book-cli",
                                                   "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
        raise GitHubError(f"{API_HOST} did not answer {url.split('?')[0]} ({type(error).__name__})") from error


def send_with_curl(url: str, token: str, body: str, method: str = "POST") -> tuple[int, str]:
    """
    POST, PATCH or PUT a JSON body. The token goes on stdin; the body through a temporary file, since stdin
    is taken. Never retried once it may have reached the server (a second POST would open a second PR).
    """
    curls = bitbucket.curl_binaries()
    if not curls:
        return send_with_urllib(url, token, body, method)
    config = HEADERS.format(token=token) + 'header = "Content-Type: application/json"\n'
    with tempfile.TemporaryDirectory() as folder:
        payload = Path(folder) / "body.json"
        payload.write_text(body, encoding="utf-8")
        for curl in curls:
            try:
                done = subprocess.run([curl, "-s", "--max-time", "60", "-X", method, "-K", "-",
                                       "--data-binary", f"@{payload}", "-w", "\n%{http_code}", url],
                                      input=config, capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=90)
            except subprocess.TimeoutExpired as error:
                raise GitHubError(f"No answer to the {method} to {url.split('?')[0]}; it may have been made — "
                                  "look before trying again.") from error
            answer, _, code = done.stdout.rpartition("\n")
            if done.returncode == 0 and code.isdigit() and code != "000":
                return int(code), answer
            if done.returncode not in bitbucket.NEVER_SENT_CURL_EXITS:
                raise GitHubError(f"{bitbucket.curl_failure(done.returncode)} on the {method} to "
                                  f"{url.split('?')[0]}; it may have been made — look before trying again.")
    raise GitHubError(f"Could not reach {API_HOST} to {method} to {url.split('?')[0]}; nothing was sent.")


def send_with_urllib(url: str, token: str, body: str, method: str = "POST") -> tuple[int, str]:
    request = urllib.request.Request(url, data=body.encode("utf-8"), method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "book-cli",
        "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
        raise GitHubError(f"The {method} to {url.split('?')[0]} failed ({type(error).__name__}); it may have been "
                          "made — look before trying again.") from error


def repository(root: Path) -> str:
    """owner/repo — from Actions' variable, else from the origin remote."""
    name = os.environ.get("GITHUB_REPOSITORY")
    if name:
        return name
    done = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True)
    match = REMOTE.search(done.stdout.strip())
    if not match:
        raise GitHubError("origin is not a github.com repository; set GITHUB_REPOSITORY.")
    return match.group("repo")


def token(root: Path, repo: str, personal: bool = False) -> str:
    """
    GITHUB_TOKEN, else git's credential store. Never printed. `personal` skips the variable: an action
    taken in a person's name (`pr open`, `pr comment`, `pr whoami`) uses only their own stored credential,
    since Actions' token acts as a bot and a PR it opens would not be theirs.
    """
    from_env = None if personal else os.environ.get("GITHUB_TOKEN")
    if from_env:
        return from_env
    env = {**os.environ, "GCM_INTERACTIVE": "never", "GIT_TERMINAL_PROMPT": "0"}
    for _ in range(3):
        try:
            done = subprocess.run(["git", "credential", "fill"], cwd=root, env=env, capture_output=True, text=True,
                                  input=f"protocol=https\nhost={HOST}\npath={repo}.git\n\n", timeout=30)
        except subprocess.TimeoutExpired:
            continue  # a credential helper waiting on a prompt that cannot show
        found = next((line.split("=", 1)[1] for line in done.stdout.splitlines() if line.startswith("password=")), "")
        if found:
            return found
    raise GitHubError("No GitHub token: set GITHUB_TOKEN, or store a credential for github.com in git.")


# ---------------------------------------------------------------- GitHub's answers, in Bitbucket's shape

def person(user: dict | None) -> dict:
    """An account the way bitbucket.py names one: `account_id` (GitHub's numeric id, which a rename keeps)."""
    user = user or {}
    return {"account_id": str(user.get("id", "")), "display_name": user.get("name") or user.get("login", ""),
            "type": "user" if user.get("type") == "User" else str(user.get("type", "")).lower()}


def pull_request_shape(raw: dict) -> dict:
    state = "MERGED" if raw.get("merged") or raw.get("merged_at") else "DECLINED" if raw.get("state") == "closed" else "OPEN"
    return {"id": raw.get("number"), "title": raw.get("title") or "", "description": raw.get("body") or "",
            "state": state, "author": person(raw.get("user")),
            "source": {"branch": {"name": (raw.get("head") or {}).get("ref", "")},
                       "commit": {"hash": (raw.get("head") or {}).get("sha", "")}},
            "destination": {"branch": {"name": (raw.get("base") or {}).get("ref", "")}},
            "links": {"html": {"href": raw.get("html_url", "")}}}


def comment_shape(raw: dict, inline: bool) -> dict:
    shaped = {"id": raw.get("id"), "deleted": False, "user": person(raw.get("user")),
              "content": {"raw": raw.get("body") or ""}}
    if raw.get("in_reply_to_id"):
        shaped["parent"] = {"id": raw["in_reply_to_id"]}
    if inline and raw.get("path"):
        shaped["inline"] = {"path": raw["path"], "to": raw.get("line") or raw.get("original_line")}
    return shaped


THREADS_QUERY = """query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    reviewThreads(first: 100, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { id isResolved comments(first: 100) { nodes { databaseId } } } } } } }"""
RESOLVE_MUTATION = """mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread}) { thread { isResolved } } }"""


@dataclass(frozen=True)
class GitHub:
    repo: str
    token: str = field(repr=False)  # never in a traceback, a debug print or a log line
    fetch: Fetch = fetch_with_curl
    send: Send = send_with_curl
    NAME = NAME
    HOST = HOST

    @classmethod
    def for_repository(cls, root: Path, personal: bool = False) -> GitHub:
        repo = repository(root)
        return cls(repo, token(root, repo, personal))

    def current_user(self) -> dict:
        """Whose credential this is: `type` is "user" for a person, otherwise an app or bot account."""
        return person(self.get(f"{API}/user"))

    def get(self, path: str, missing: str = ""):
        """
        A path under the repository, or a whole URL. The token goes only to the API's own host over https: a
        link elsewhere is refused before anything is sent. `missing`: a 404 whose message holds this text is
        None, not an error (a branch with no protection says so, and a token that cannot see it does not).
        """
        url = path if bitbucket.ABSOLUTE_URL.match(path) else f"{API}/repos/{self.repo}/{path}"
        try:
            parts = urllib.parse.urlsplit(url)
            where = (parts.scheme, parts.hostname, parts.port, parts.username)
        except ValueError:  # a port that is not a number
            where = None
        if where != ("https", API_HOST, None, None):
            raise GitHubError(f"Refused to send the GitHub token to {url.split('?')[0]}: it goes only to https://{API_HOST}.")
        status, body = self.fetch(url, self.token)
        if status == 404 and missing and missing.lower() in body.lower():
            return None
        if status != 200:
            raise GitHubError(f"GitHub answered {status} for {url.split('?')[0]}"
                              + (" — the token cannot see this repository, or the id is wrong" if status in (403, 404) else ""))
        try:
            return json.loads(body)
        except ValueError as error:
            raise GitHubError(f"GitHub answered 200 for {url.split('?')[0]} with a body that is not JSON") from error

    def paged(self, path: str) -> list[dict]:
        joiner = "&" if "?" in path else "?"
        values: list[dict] = []
        for page in range(1, 100):
            batch = self.get(f"{path}{joiner}per_page={PAGE}&page={page}")
            values += batch
            if len(batch) < PAGE:
                break
        return values

    def write(self, path: str, payload: dict, method: str, what: str, ok: tuple[int, ...] = (200, 201)) -> dict:
        url = path if bitbucket.ABSOLUTE_URL.match(path) else f"{API}/repos/{self.repo}/{path}"
        status, answer = self.send(url, self.token, json.dumps(payload), method)
        if status not in ok:
            raise GitHubError(f"GitHub answered {status} {what}: {answer[:300]}")
        try:
            return json.loads(answer) if answer.strip() else {}
        except ValueError as error:
            raise GitHubError(f"GitHub answered {status} {what} with a body that is not JSON") from error

    def pull_request(self, number: int) -> dict:
        return pull_request_shape(self.get(f"pulls/{number}"))

    def open_pull_requests_from(self, branch: str) -> list[dict]:
        owner = self.repo.split("/")[0]
        head = urllib.parse.quote(f"{owner}:{branch}")
        return [pull_request_shape(raw) for raw in self.paged(f"pulls?state=open&head={head}")]

    def create_pull_request(self, title: str, description: str, source: str, destination: str) -> dict:
        """Opens a pull request as whoever owns the token — the person running the tool."""
        return pull_request_shape(self.write("pulls", {"title": title, "body": description, "head": source,
                                                       "base": destination}, "POST", "opening the pull request"))

    def update_description(self, number: int, title: str, description: str) -> dict:
        """Replaces a pull request's title and description; nothing else is sent."""
        return pull_request_shape(self.write(f"pulls/{number}", {"title": title, "body": description}, "PATCH",
                                             f"updating PR #{number}'s description", (200,)))

    def comments(self, number: int) -> list[dict]:
        """The review comments (inline, replies included) and the PR's general comments."""
        return ([comment_shape(raw, True) for raw in self.paged(f"pulls/{number}/comments")]
                + [comment_shape(raw, False) for raw in self.paged(f"issues/{number}/comments")])

    def comment(self, number: int, comment_id: int) -> dict:
        """One review comment, with whether its thread is resolved."""
        shaped = comment_shape(self.get(f"pulls/comments/{comment_id}"), True)
        if self.review_thread(number, comment_id)[1]:
            shaped["resolution"] = {"type": "resolved"}
        return shaped

    def post_comment(self, number: int, raw: str, path: str = "", line: int = 0) -> dict:
        """One comment, inline on `path` at `line` of the new file when a path is given."""
        if not path:
            return self.write(f"issues/{number}/comments", {"body": raw}, "POST", "posting the comment")
        head = self.get(f"pulls/{number}")["head"]["sha"]
        return self.write(f"pulls/{number}/comments", {"body": raw, "commit_id": head, "path": path, "line": line,
                                                       "side": "RIGHT"}, "POST", "posting the comment")

    def reviews(self, number: int) -> list[dict]:
        """Each review: who, its state (APPROVED, CHANGES_REQUESTED, COMMENTED, DISMISSED) and the commit it was made on."""
        return [{"user": person(raw.get("user")), "state": raw.get("state") or "", "commit_id": raw.get("commit_id") or ""}
                for raw in self.paged(f"pulls/{number}/reviews")]

    def commit_authors(self, number: int) -> list[str]:
        """The GitHub account id of each commit's author; "" for one whose email is linked to no account."""
        return [str((raw.get("author") or {}).get("id", "")) for raw in self.paged(f"pulls/{number}/commits")]

    def branch_rules(self, branches: list[str]) -> list[dict]:
        """
        What each branch's protection holds, as the rules bitbucket.protection_gaps reads: `delete` and `force`
        when deleting and force-pushing are refused, `push` when pushes are restricted (its users and teams are
        the exemptions), and the two minimums as `value`. Classic branch protection only: a ruleset is not read.
        """
        rules: list[dict] = []
        for branch in branches:
            found = self.get(f"branches/{urllib.parse.quote(branch, safe='')}/protection", missing="not protected")
            if found is None:
                continue

            def add(kind: str, **more) -> None:
                rules.append({"pattern": branch, "kind": kind, "users": [], "groups": [], **more})

            if not (found.get("allow_deletions") or {}).get("enabled"):
                add("delete")
            if not (found.get("allow_force_pushes") or {}).get("enabled"):
                add("force")
            if found.get("restrictions"):
                limited = found["restrictions"]
                add("push", users=[{"display_name": u.get("login", "?")} for u in limited.get("users", [])],
                    groups=[{"name": t.get("slug", "?")} for t in limited.get("teams", [])])
            approvals = (found.get("required_pull_request_reviews") or {}).get("required_approving_review_count")
            if approvals:
                add("require_approvals_to_merge", value=approvals)
            checks = found.get("required_status_checks") or {}
            required = checks.get("checks") or checks.get("contexts")
            if required:
                add("require_passing_builds_to_merge", value=len(required))
        return rules

    def graphql(self, query: str, variables: dict) -> dict:
        status, answer = self.send(f"{API}/graphql", self.token, json.dumps({"query": query, "variables": variables}), "POST")
        try:
            data = json.loads(answer)
        except ValueError as error:
            raise GitHubError(f"GitHub answered {status} to a GraphQL call with a body that is not JSON") from error
        if status != 200 or data.get("errors"):
            raise GitHubError(f"GitHub answered {status} to a GraphQL call: {str(data.get('errors') or answer)[:300]}")
        return data["data"]

    def review_thread(self, number: int, comment_id: int) -> tuple[str, bool]:
        """(the thread's id, whether it is resolved) for the review thread holding comment `comment_id`."""
        owner, name = self.repo.split("/", 1)
        after = None
        while True:
            threads = self.graphql(THREADS_QUERY, {"owner": owner, "name": name, "number": number,
                                                   "after": after})["repository"]["pullRequest"]["reviewThreads"]
            for node in threads["nodes"]:
                if comment_id in [c["databaseId"] for c in node["comments"]["nodes"]]:
                    return node["id"], bool(node["isResolved"])
            if not threads["pageInfo"]["hasNextPage"]:
                raise GitHubError(f"Comment #{comment_id} is on no review thread of PR #{number}.")
            after = threads["pageInfo"]["endCursor"]

    def resolve_comment(self, number: int, comment_id: int) -> dict:
        """Marks the review thread holding the comment resolved, as whoever owns the token."""
        thread, resolved = self.review_thread(number, comment_id)
        if not resolved:
            self.graphql(RESOLVE_MUTATION, {"thread": thread})
        return {}


description_problems = bitbucket.description_problems
