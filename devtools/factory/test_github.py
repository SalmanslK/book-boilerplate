"""
Self-tests for github.py, against a fake GitHub — no network, no token. CI runs them with the tools'.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bitbucket  # noqa: E402
import factory  # noqa: E402
import fixture_project  # noqa: E402
import github  # noqa: E402

HEAD = "7357b87f" + "0" * 32
REPO = "example-owner/app"
BASE = f"{github.API}/repos/{REPO}"


def raw_pull_request(**over) -> dict:
    pull = {"number": 7, "title": "A change", "body": "## Summary\nx", "state": "open", "merged": False,
            "user": {"id": 42, "login": "alex", "name": "Alex Morgan", "type": "User"},
            "head": {"ref": "chore/x", "sha": HEAD}, "base": {"ref": "dev"},
            "html_url": f"https://github.com/{REPO}/pull/7"}
    pull.update(over)
    return pull


class Fake:
    """A GitHub that answers each URL from a table and records what was sent."""

    def __init__(self, answers: dict[str, tuple[int, object]]):
        self.answers, self.sent = answers, []

    def fetch(self, url: str, token: str) -> tuple[int, str]:
        status, body = self.answers[url]
        return status, json.dumps(body)

    def send(self, url: str, token: str, body: str, method: str = "POST") -> tuple[int, str]:
        self.sent.append((method, url, json.loads(body)))
        status, answer = self.answers[(method, url)] if (method, url) in self.answers else self.answers[url]
        return status, json.dumps(answer)

    def client(self) -> github.GitHub:
        return github.GitHub(REPO, "t0ken", fetch=self.fetch, send=self.send)


class ShapeTests(unittest.TestCase):
    def test_a_pull_request_has_the_shape_bitbucket_returns(self):
        shaped = github.pull_request_shape(raw_pull_request())
        self.assertEqual((shaped["id"], shaped["state"], shaped["description"]), (7, "OPEN", "## Summary\nx"))
        self.assertEqual(shaped["source"], {"branch": {"name": "chore/x"}, "commit": {"hash": HEAD}})
        self.assertEqual(shaped["destination"]["branch"]["name"], "dev")
        self.assertEqual(shaped["author"], {"account_id": "42", "display_name": "Alex Morgan", "type": "user"})
        self.assertEqual(shaped["links"]["html"]["href"], f"https://github.com/{REPO}/pull/7")

    def test_a_merged_pr_is_merged_and_a_closed_one_declined(self):
        self.assertEqual(github.pull_request_shape(raw_pull_request(state="closed", merged=True))["state"], "MERGED")
        self.assertEqual(github.pull_request_shape(raw_pull_request(state="closed"))["state"], "DECLINED")

    def test_a_bot_is_not_a_user(self):
        bot = github.person({"id": 9, "login": "github-actions[bot]", "type": "Bot"})
        self.assertEqual((bot["type"], bot["display_name"]), ("bot", "github-actions[bot]"))

    def test_an_inline_comment_and_its_reply(self):
        inline = github.comment_shape({"id": 1, "path": "a.py", "line": 12, "body": "x", "user": {"id": 1, "login": "a"}}, True)
        reply = github.comment_shape({"id": 2, "path": "a.py", "line": 12, "body": "y", "in_reply_to_id": 1,
                                      "user": {"id": 2, "login": "b"}}, True)
        self.assertEqual(inline["inline"], {"path": "a.py", "to": 12})
        self.assertEqual(reply["parent"], {"id": 1})
        self.assertEqual(inline["content"], {"raw": "x"})

    def test_an_outdated_comment_keeps_its_original_line(self):
        outdated = github.comment_shape({"id": 1, "path": "a.py", "line": None, "original_line": 5, "body": "x"}, True)
        self.assertEqual(outdated["inline"]["to"], 5)

    def test_the_description_checks_are_bitbucket_s(self):
        shaped = github.pull_request_shape(raw_pull_request(body="## Summary\nx\n\n## Test plan\ny\n\n**Effort:** 1 hour, 1 review round"))
        self.assertEqual(github.description_problems(shaped), [])
        self.assertTrue(github.description_problems(github.pull_request_shape(raw_pull_request())))


class ReadTests(unittest.TestCase):
    def test_the_token_never_reaches_a_repr_or_an_error(self):
        client = github.GitHub(REPO, "t0ken-secret")
        self.assertNotIn("t0ken-secret", repr(client))
        fake = Fake({f"{BASE}/pulls/1": (404, {})})
        with self.assertRaises(github.GitHubError) as caught:
            fake.client().pull_request(1)
        self.assertNotIn("t0ken", str(caught.exception))
        self.assertIn("404", str(caught.exception))
        self.assertIn("cannot see this repository", str(caught.exception))

    def test_a_pull_request_is_read_and_shaped(self):
        pull = Fake({f"{BASE}/pulls/7": (200, raw_pull_request())}).client().pull_request(7)
        self.assertEqual(pull["source"]["commit"]["hash"], HEAD)

    def test_open_pull_requests_are_found_by_owner_and_branch(self):
        owner_branch = "example-owner%3Achore/x"
        url = f"{BASE}/pulls?state=open&head={owner_branch}&per_page=100&page=1"
        found = Fake({url: (200, [raw_pull_request()])}).client().open_pull_requests_from("chore/x")
        self.assertEqual([p["id"] for p in found], [7])

    def test_pages_are_followed_until_a_short_one(self):
        first = [{"id": n, "path": "a", "line": n, "body": "", "user": {}} for n in range(100)]
        second = [{"id": 100, "path": "a", "line": 100, "body": "", "user": {}}]
        fake = Fake({f"{BASE}/pulls/7/comments?per_page=100&page=1": (200, first),
                     f"{BASE}/pulls/7/comments?per_page=100&page=2": (200, second),
                     f"{BASE}/issues/7/comments?per_page=100&page=1": (200, [])})
        self.assertEqual(len(fake.client().comments(7)), 101)

    def test_general_comments_have_no_inline_position(self):
        fake = Fake({f"{BASE}/pulls/7/comments?per_page=100&page=1": (200, []),
                     f"{BASE}/issues/7/comments?per_page=100&page=1": (200, [{"id": 5, "body": "hello", "user": {"id": 1, "login": "a"}}])})
        general = fake.client().comments(7)
        self.assertEqual(len(general), 1)
        self.assertNotIn("inline", general[0])

    def test_the_token_never_follows_a_link_to_another_host(self):
        with self.assertRaises(github.GitHubError) as caught:
            Fake({}).client().get("https://evil.example/steal")
        self.assertIn("Refused", str(caught.exception))
        with self.assertRaises(github.GitHubError):
            Fake({}).client().get("http://api.github.com/user")

    def test_the_credential_belongs_to_a_person_or_it_does_not(self):
        me = Fake({f"{github.API}/user": (200, {"id": 42, "login": "alex", "type": "User", "name": "Alex Morgan"})}).client()
        self.assertEqual(me.current_user()["account_id"], "42")


class WriteTests(unittest.TestCase):
    def test_a_pull_request_is_opened_with_its_title_branches_and_body(self):
        fake = Fake({f"{BASE}/pulls": (201, raw_pull_request())})
        opened = fake.client().create_pull_request("A change", "body", "chore/x", "dev")
        self.assertEqual(fake.sent, [("POST", f"{BASE}/pulls", {"title": "A change", "body": "body", "head": "chore/x", "base": "dev"})])
        self.assertEqual(opened["id"], 7)

    def test_a_description_is_replaced_with_a_patch_of_title_and_body_only(self):
        fake = Fake({f"{BASE}/pulls/7": (200, raw_pull_request(body="new"))})
        fake.client().update_description(7, "A change", "new")
        self.assertEqual(fake.sent, [("PATCH", f"{BASE}/pulls/7", {"title": "A change", "body": "new"})])

    def test_a_refused_write_says_why(self):
        fake = Fake({f"{BASE}/pulls": (422, {"message": "A pull request already exists"})})
        with self.assertRaises(github.GitHubError) as caught:
            fake.client().create_pull_request("t", "b", "x", "dev")
        self.assertIn("422", str(caught.exception))
        self.assertIn("already exists", str(caught.exception))

    def test_an_inline_comment_goes_on_the_new_files_line_of_the_head_commit(self):
        fake = Fake({f"{BASE}/pulls/7": (200, raw_pull_request()), f"{BASE}/pulls/7/comments": (201, {"id": 99})})
        posted = fake.client().post_comment(7, "look", "src/a.py", 12)
        self.assertEqual(posted["id"], 99)
        self.assertEqual(fake.sent, [("POST", f"{BASE}/pulls/7/comments",
                                      {"body": "look", "commit_id": HEAD, "path": "src/a.py", "line": 12, "side": "RIGHT"})])

    def test_a_general_comment_goes_on_the_issue(self):
        fake = Fake({f"{BASE}/issues/7/comments": (201, {"id": 5})})
        fake.client().post_comment(7, "hello")
        self.assertEqual(fake.sent, [("POST", f"{BASE}/issues/7/comments", {"body": "hello"})])


class ThreadTests(unittest.TestCase):
    GRAPHQL = f"{github.API}/graphql"

    def threads(self, resolved: bool, ids=(11, 12), more=False) -> dict:
        return {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": more, "endCursor": "c1"},
            "nodes": [{"id": "T1", "isResolved": resolved, "comments": {"nodes": [{"databaseId": i} for i in ids]}}]}}}}}

    def test_resolving_finds_the_thread_that_holds_the_comment_and_resolves_it(self):
        fake = Fake({self.GRAPHQL: (200, self.threads(False))})
        fake.client().resolve_comment(7, 12)
        queries = [body["query"] for _, _, body in fake.sent]
        self.assertIn("resolveReviewThread", queries[-1])
        self.assertEqual(fake.sent[-1][2]["variables"], {"thread": "T1"})

    def test_an_already_resolved_thread_is_left_alone(self):
        fake = Fake({self.GRAPHQL: (200, self.threads(True))})
        fake.client().resolve_comment(7, 11)
        self.assertEqual(len(fake.sent), 1)  # the lookup only

    def test_a_comment_on_no_thread_says_so(self):
        fake = Fake({self.GRAPHQL: (200, self.threads(False))})
        with self.assertRaises(github.GitHubError) as caught:
            fake.client().resolve_comment(7, 999)
        self.assertIn("no review thread", str(caught.exception))

    def test_a_graphql_error_is_reported_not_swallowed(self):
        fake = Fake({self.GRAPHQL: (200, {"errors": [{"message": "Resource not accessible"}]})})
        with self.assertRaises(github.GitHubError) as caught:
            fake.client().resolve_comment(7, 11)
        self.assertIn("Resource not accessible", str(caught.exception))

    def test_a_single_comment_says_whether_its_thread_is_resolved(self):
        fake = Fake({f"{BASE}/pulls/comments/11": (200, {"id": 11, "path": "a.py", "line": 3, "body": "x", "user": {}}),
                     self.GRAPHQL: (200, self.threads(True))})
        self.assertEqual(fake.client().comment(7, 11)["resolution"], {"type": "resolved"})


class OwnerApprovalTests(unittest.TestCase):
    """`book ai-files` on GitHub: an owner's approval made on the PR's current head."""

    OWNERS = {"42": "Alex Morgan", "43": "Sam Rivera"}

    def check(self, reviews, authors, author="50", head=HEAD):
        client = mock.Mock()
        client.pull_request.return_value = {"author": {"account_id": author}, "source": {"commit": {"hash": head}}}
        client.reviews.return_value = reviews
        client.commit_authors.return_value = authors
        with mock.patch.object(factory, "pr_client", return_value=client):
            return factory.ai_files_on_github(Path("."), 7, self.OWNERS, "Alex Morgan, Sam Rivera",
                                              [".claude/settings.json"], ".claude/settings.json", "")

    def review(self, account, state="APPROVED", commit=HEAD):
        return {"user": {"account_id": account}, "state": state, "commit_id": commit}

    def test_an_owners_approval_of_the_current_head_passes(self):
        text, ok = self.check([self.review("42")], ["50"])
        self.assertTrue(ok, text)
        self.assertIn("Alex Morgan approved its current head", text)

    def test_an_approval_of_an_earlier_commit_does_not_count(self):
        text, ok = self.check([self.review("42", commit="1" * 40)], ["50"])
        self.assertFalse(ok)
        self.assertIn("current head commit", text)

    def test_a_non_owners_approval_does_not_count(self):
        self.assertFalse(self.check([self.review("99")], ["50"])[1])

    def test_a_later_change_request_or_dismissal_withdraws_an_approval(self):
        for state in ("CHANGES_REQUESTED", "DISMISSED"):
            with self.subTest(state):
                self.assertFalse(self.check([self.review("42"), self.review("42", state)], ["50"])[1])

    def test_a_comment_after_an_approval_leaves_it_standing(self):
        self.assertTrue(self.check([self.review("42"), self.review("42", "COMMENTED")], ["50"])[1])

    def test_an_owners_own_pr_passes_only_when_every_commit_is_an_owners(self):
        self.assertTrue(self.check([], ["42", "43"], author="42")[1])
        text, ok = self.check([], ["42", "50"], author="42")
        self.assertFalse(ok, text)
        self.assertFalse(self.check([], ["42", ""], author="42")[1], "a commit linked to no account is nobody's")

    def test_no_owners_means_nobody_can_approve(self):
        client = mock.Mock()
        client.pull_request.return_value = {"author": {"account_id": "50"}, "source": {"commit": {"hash": HEAD}}}
        client.reviews.return_value, client.commit_authors.return_value = [], ["50"]
        with mock.patch.object(factory, "pr_client", return_value=client):
            text, ok = factory.ai_files_on_github(Path("."), 7, {}, "an owner", ["a"], "a", "")
        self.assertFalse(ok)
        self.assertIn("nobody can approve", text)

    def test_a_github_that_cannot_be_read_never_passes(self):
        with mock.patch.object(factory, "pr_client", side_effect=factory.FactoryError("No GitHub token")):
            text, ok = factory.ai_files_on_github(Path("."), 7, self.OWNERS, "owners", ["a"], "a", "")
        self.assertFalse(ok)
        self.assertIn("Could not check", text)

    def test_reviews_and_commit_authors_are_read_in_shape(self):
        fake = Fake({f"{BASE}/pulls/7/reviews?per_page=100&page=1": (200, [
            {"user": {"id": 42, "login": "alex", "type": "User"}, "state": "APPROVED", "commit_id": HEAD}]),
            f"{BASE}/pulls/7/commits?per_page=100&page=1": (200, [{"author": {"id": 42}}, {"author": None}])})
        client = fake.client()
        self.assertEqual(client.reviews(7), [{"user": {"account_id": "42", "display_name": "alex", "type": "user"},
                                              "state": "APPROVED", "commit_id": HEAD}])
        self.assertEqual(client.commit_authors(7), ["42", ""])


class ProtectionTests(unittest.TestCase):
    WANTED = {"branches": ["main"], "kinds": ["delete", "force", "push"],
              "minimums": {"require_approvals_to_merge": 1, "require_passing_builds_to_merge": 1}}

    def rules(self, protection):
        url = f"{BASE}/branches/main/protection"
        return Fake({url: protection}).client().branch_rules(["main"])

    def test_a_fully_protected_branch_has_no_gaps(self):
        rules = self.rules((200, {"allow_deletions": {"enabled": False}, "allow_force_pushes": {"enabled": False},
                                  "restrictions": {"users": [], "teams": []},
                                  "required_pull_request_reviews": {"required_approving_review_count": 1},
                                  "required_status_checks": {"contexts": ["book"]}}))
        self.assertEqual(bitbucket.protection_gaps(rules, self.WANTED), ({}, []))

    def test_what_is_missing_is_named(self):
        rules = self.rules((200, {"allow_deletions": {"enabled": True}, "allow_force_pushes": {"enabled": False}}))
        missing, _ = bitbucket.protection_gaps(rules, self.WANTED)
        self.assertEqual(missing["main"], ["delete", "push", "require_approvals_to_merge >= 1",
                                           "require_passing_builds_to_merge >= 1"])

    def test_who_may_push_past_the_rules_is_an_exemption_to_look_at(self):
        rules = self.rules((200, {"allow_deletions": {"enabled": False}, "allow_force_pushes": {"enabled": False},
                                  "restrictions": {"users": [{"login": "alex"}], "teams": [{"slug": "release"}]},
                                  "required_pull_request_reviews": {"required_approving_review_count": 2},
                                  "required_status_checks": {"checks": [{"context": "book"}]}}))
        missing, exemptions = bitbucket.protection_gaps(rules, self.WANTED)
        self.assertEqual(missing, {})
        self.assertEqual(exemptions, ["main: push allows alex, release"])

    def test_an_unprotected_branch_has_every_rule_missing_but_no_access_is_an_error(self):
        self.assertEqual(self.rules((404, {"message": "Branch not protected"})), [])
        with self.assertRaises(github.GitHubError):
            self.rules((404, {"message": "Not Found"}))
        with self.assertRaises(github.GitHubError):
            self.rules((403, {"message": "Resource not accessible by integration"}))

    def test_the_command_reads_github_s_rules_and_says_what_it_does_not_read(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        client = mock.Mock()
        client.branch_rules.return_value = []
        config = factory.Config(fixture_project.PROJECT)
        env = {"PATH": os.environ.get("PATH", ""), "GITHUB_REPOSITORY": REPO}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(factory, "pr_client", return_value=client):
            text, ok = factory.command_protection(folder, config, mock.Mock(check=True))
        self.assertFalse(ok, "a decided rule that is missing fails --check")
        self.assertIn("a ruleset is not read", text)
        client.branch_rules.assert_called_once()


class TransportTests(unittest.TestCase):
    def test_the_repository_is_read_from_any_remote_shape(self):
        for url in ("https://github.com/example-owner/app.git", "git@github.com:example-owner/app.git",
                    "https://alex@github.com/example-owner/app"):
            with self.subTest(url), tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("GITHUB_REPOSITORY", None)
                subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
                subprocess.run(["git", "remote", "add", "origin", url], cwd=folder, check=True)
                self.assertEqual(github.repository(Path(folder)), REPO)

    def test_actions_names_the_repository(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "other/thing"}):
            self.assertEqual(github.repository(Path(".")), "other/thing")

    def test_a_remote_that_is_not_github_is_refused(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GITHUB_REPOSITORY", None)
            subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
            subprocess.run(["git", "remote", "add", "origin", "https://bitbucket.org/a/b.git"], cwd=folder, check=True)
            with self.assertRaises(github.GitHubError):
                github.repository(Path(folder))

    def test_a_personal_token_ignores_the_ci_variable(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "from-actions"}), \
                mock.patch.object(github.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="password=from-the-store\n")
            self.assertEqual(github.token(Path("."), REPO), "from-actions")
            self.assertEqual(github.token(Path("."), REPO, personal=True), "from-the-store")

    def test_no_token_anywhere_says_how_to_set_one(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(github.subprocess, "run") as run:
            os.environ.pop("GITHUB_TOKEN", None)
            run.return_value = mock.Mock(stdout="")
            with self.assertRaises(github.GitHubError) as caught:
                github.token(Path("."), REPO)
        self.assertIn("GITHUB_TOKEN", str(caught.exception))

    def test_a_post_that_may_have_landed_is_never_repeated(self):
        done = mock.Mock(returncode=28, stdout="")  # curl timed out after sending
        with mock.patch.object(github.bitbucket, "curl_binaries", return_value=["curl-a", "curl-b"]), \
                mock.patch.object(github.subprocess, "run", return_value=done) as run:
            with self.assertRaises(github.GitHubError) as caught:
                github.send_with_curl(f"{BASE}/pulls", "t0ken", "{}")
        self.assertEqual(run.call_count, 1)
        self.assertIn("look before trying again", str(caught.exception))
        self.assertNotIn("t0ken", str(caught.exception))

    def test_a_post_that_never_connected_tries_the_next_curl(self):
        never = mock.Mock(returncode=7, stdout="")
        sent = mock.Mock(returncode=0, stdout='{"id": 1}\n201')
        with mock.patch.object(github.bitbucket, "curl_binaries", return_value=["curl-a", "curl-b"]), \
                mock.patch.object(github.subprocess, "run", side_effect=[never, sent]) as run:
            self.assertEqual(github.send_with_curl(f"{BASE}/pulls", "t0ken", "{}"), (201, '{"id": 1}'))
        self.assertEqual(run.call_count, 2)

    def test_the_token_goes_on_stdin_never_a_command_line(self):
        sent = mock.Mock(returncode=0, stdout="{}\n200")
        with mock.patch.object(github.bitbucket, "curl_binaries", return_value=["curl-a"]), \
                mock.patch.object(github.subprocess, "run", return_value=sent) as run:
            github.send_with_curl(f"{BASE}/pulls/7", "t0ken", "{}", "PATCH")
        command = run.call_args.args[0]
        self.assertNotIn("t0ken", " ".join(command))
        self.assertIn("t0ken", run.call_args.kwargs["input"])
        self.assertIn("PATCH", command)


class DispatchTests(unittest.TestCase):
    """`book pr` picks the host from where the repository is, and the seam tests replace stays Bitbucket's."""

    # Each test makes its repositories first: an emptied environment has no PATH, so git could not run.
    ENV = {"PATH": os.environ.get("PATH", ""), "SystemRoot": os.environ.get("SystemRoot", "")}

    def repo(self, url: str) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        if url:
            subprocess.run(["git", "remote", "add", "origin", url], cwd=folder, check=True)
        return folder

    def test_a_github_origin_is_github(self):
        folder = self.repo("git@github.com:example-owner/app.git")
        with mock.patch.dict(os.environ, self.ENV, clear=True):
            self.assertTrue(factory.uses_github(folder))

    def test_a_bitbucket_origin_and_no_origin_are_bitbucket(self):
        on_bitbucket, bare = self.repo("https://bitbucket.org/a/b.git"), self.repo("")
        with mock.patch.dict(os.environ, self.ENV, clear=True):
            self.assertFalse(factory.uses_github(on_bitbucket))
            self.assertFalse(factory.uses_github(bare))

    def test_the_pipelines_variable_wins_over_the_remote(self):
        on_github, on_bitbucket = self.repo("git@github.com:example-owner/app.git"), self.repo("https://bitbucket.org/a/b.git")
        with mock.patch.dict(os.environ, {**self.ENV, "BITBUCKET_REPO_FULL_NAME": "a/b"}, clear=True):
            self.assertFalse(factory.uses_github(on_github))
        with mock.patch.dict(os.environ, {**self.ENV, "GITHUB_REPOSITORY": "a/b"}, clear=True):
            self.assertTrue(factory.uses_github(on_bitbucket))

    def test_pr_client_is_bitbucket_s_seam_unless_the_host_is_github(self):
        marker = object()
        on_bitbucket, on_github = self.repo("https://bitbucket.org/a/b.git"), self.repo("git@github.com:example-owner/app.git")
        with mock.patch.dict(os.environ, self.ENV, clear=True),                 mock.patch.object(factory, "bitbucket_client", return_value=marker) as seam:
            self.assertIs(factory.pr_client(on_bitbucket, personal=True), marker)
            seam.assert_called_once()
            with mock.patch.object(github.GitHub, "for_repository", return_value=marker) as made:
                self.assertIs(factory.pr_client(on_github, personal=True), marker)
                made.assert_called_once()

    def test_a_github_failure_reaches_the_person_as_a_factory_error(self):
        folder = self.repo("")
        with mock.patch.dict(os.environ, {**self.ENV, "GITHUB_REPOSITORY": REPO}, clear=True),                 mock.patch.object(github.GitHub, "for_repository", side_effect=github.GitHubError("No GitHub token")):
            with self.assertRaises(factory.FactoryError):
                factory.pr_client(folder)


if __name__ == "__main__":
    unittest.main()
