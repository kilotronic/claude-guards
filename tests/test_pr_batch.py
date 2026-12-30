# SPDX-License-Identifier: MIT

"""`pr-batch`: the verdicts it gives each pull request, the folded commit's message, and the closing and landing
notes, against a fake GitHub and a real scratch git repository."""

from __future__ import annotations

import calendar
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pr_batch
import pytest

SLUG = "example/widgets"
AGENT_LINE = (
    "🤖 **Agent update** — Claude Code, pr-batch · session `abcdef12` · box\n\n"
)
NOW = calendar.timegm((2026, 12, 9, 12, 0, 0, 0, 0, 0))
OLD = "2026-12-09T11:00:00Z"


@pytest.fixture(autouse=True)
def this_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abcdef1234567890")
    monkeypatch.setenv("GOAL_MACHINE", "box")


class FakeGitHub:
    """Answers GETs from a dict of routes and logs every call."""

    def __init__(self, routes: dict, failing: frozenset = frozenset()) -> None:
        self.routes = routes
        self.failing = failing
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(
        self, route: str, method: str = "GET", fields: dict | None = None
    ) -> object:
        self.calls.append((method, route, fields))
        if method != "GET":
            if route in self.failing:
                return None
            return self.routes.get((method, route), {})
        return self.routes.get(route)

    def writes(self) -> list[tuple[str, str, dict | None]]:
        return [c for c in self.calls if c[0] != "GET"]


def git(root: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="Ann", GIT_AUTHOR_EMAIL="ann@example.com",
        GIT_COMMITTER_NAME="Ann", GIT_COMMITTER_EMAIL="ann@example.com",
    )  # fmt: skip
    return subprocess.run(
        ["git", *args], cwd=root, env=env, capture_output=True, text=True, check=True
    ).stdout.strip()


def commit(root: Path, name: str, message: str) -> str:
    (root / name).write_text(name + "\n")
    git(root, "add", name)
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def scratch(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, "base", "chore: start")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return SimpleNamespace(root=root, ref="origin/main", slug=SLUG)


def pull(n: int, **over: object) -> dict:
    pr = {
        "number": n,
        "state": "open",
        "title": f"fix: thing {n}",
        "user": {"login": "me"},
        "draft": False,
        "labels": [],
        "base": {"ref": "main"},
        "head": {"sha": f"sha{n}", "ref": f"b{n}", "repo": {"full_name": SLUG}},
        "updated_at": OLD,
        "created_at": OLD,
        "auto_merge": None,
    }
    pr.update(over)
    return pr


def checks(*runs: tuple[str, str, int]) -> dict:
    """(name, conclusion, suite id) per run, newest last."""
    return {
        "check_runs": [
            {"name": name, "conclusion": c, "started_at": f"2026-12-09T10:0{i}:00Z", "id": i,
             "check_suite": {"id": suite}}
            for i, (name, c, suite) in enumerate(runs)
        ]
    }  # fmt: skip


def github(prs: list[dict], **extra: object) -> FakeGitHub:
    routes: dict = {
        "user": {"login": "me"},
        f"repos/{SLUG}/pulls?state=open&per_page=100": prs,
        f"repos/{SLUG}/rules/branches/main": [
            {"type": "required_status_checks",
             "parameters": {"required_status_checks": [{"context": "ci"}]}}
        ],
    }  # fmt: skip
    for pr in prs:
        routes[f"repos/{SLUG}/commits/{pr['head']['sha']}"] = {
            "commit": {"committer": {"date": OLD}}
        }
        routes.setdefault(
            f"repos/{SLUG}/commits/{pr['head']['sha']}/check-runs?per_page=100",
            checks(),
        )
    routes.update(extra)
    return FakeGitHub(routes)


def verdicts(api: FakeGitHub, named: set[int] = frozenset()) -> dict[int, str]:
    return {
        n: why for n, why, _ in pr_batch.candidates(api, SLUG, "main", set(named), NOW)
    }


def test_signed_in_as_a_github_app_its_own_pull_requests_are_yours() -> None:
    """An app's installation token may not read REST `user` (403), so `me` came back empty and every pull
    request read as someone else's. GraphQL's viewer names the app, as pull requests' authors spell it."""
    bot = {"login": "agents[bot]"}
    api = github(
        [pull(1, user=bot), pull(2, user=bot), pull(3, user={"login": "ann"})],
        user=None,
    )
    api.routes[("POST", "graphql")] = {"data": {"viewer": {"login": "agents[bot]"}}}
    got = verdicts(api)
    assert got[1] == got[2] == "eligible"
    assert got[3].startswith("someone else's")


def test_when_github_names_no_one_candidates_stops_instead_of_finding_nothing() -> None:
    """Unknown, every pull request would read as someone else's: an empty answer that looks like a real one."""
    api = github([pull(1)], user=None)
    try:
        verdicts(api)
    except RuntimeError as e:
        assert "who is signed in" in str(e)
    else:
        raise AssertionError("expected a RuntimeError")


def test_a_required_check_that_failed_inside_a_cancelled_run_counts_as_pending() -> (
    None
):
    """A push supersedes a run: its `ci` aggregator reports failure though nothing failed. That pull request is
    still eligible; one whose run really failed is its owner's."""
    api = github(
        [pull(1), pull(2)],
        **{
            f"repos/{SLUG}/commits/sha1/check-runs?per_page=100": checks(
                ("ci", "failure", 11)
            ),
            f"repos/{SLUG}/actions/runs?check_suite_id=11": {
                "workflow_runs": [{"conclusion": "cancelled"}]
            },
            f"repos/{SLUG}/commits/sha2/check-runs?per_page=100": checks(
                ("ci", "failure", 22)
            ),
            f"repos/{SLUG}/actions/runs?check_suite_id=22": {
                "workflow_runs": [{"conclusion": "failure"}]
            },
        },
    )
    got = verdicts(api)
    assert got[1] == "eligible"
    assert got[2] == "a required check failed: its owner's"


def test_a_failure_with_a_newer_run_still_going_on_the_same_commit_is_pending() -> None:
    """A re-run or a dispatched run on the same head may pass; until it ends the failure isn't final."""
    api = github(
        [pull(1)],
        **{
            f"repos/{SLUG}/commits/sha1/check-runs?per_page=100": checks(
                ("ci", "failure", 11)
            ),
            f"repos/{SLUG}/actions/runs?check_suite_id=11": {
                "workflow_runs": [{"conclusion": "failure"}]
            },
            f"repos/{SLUG}/actions/runs?head_sha=sha1&per_page=20": {
                "workflow_runs": [{"status": "in_progress"}, {"status": "completed"}]
            },
        },
    )
    assert verdicts(api)[1] == "eligible"


def test_the_newest_run_of_a_check_decides_and_all_green_merges_alone() -> None:
    api = github(
        [pull(1)],
        **{
            f"repos/{SLUG}/commits/sha1/check-runs?per_page=100": checks(
                ("ci", "failure", 11), ("ci", "success", 12)
            )
        },
    )
    assert verdicts(api)[1] == "green: merge it alone"


def test_what_is_left_out_and_why() -> None:
    fresh = pull(4, updated_at="2026-12-09T11:58:00Z")
    api = github(
        [
            pull(1, user={"login": "bot"}),
            pull(2, draft=True),
            pull(3, labels=[{"name": "do-not-batch"}]),
            fresh,
            pull(5, auto_merge={"merge_method": "rebase"}),
            pull(6, base={"ref": "b5"}),
            pull(7),
        ],
        **{f"repos/{SLUG}/pulls/5": {"mergeable": None}},
    )
    got = verdicts(api)
    assert got[1].startswith("someone else's")
    assert got[2].startswith("a draft")
    assert got[3] == "labeled do-not-batch"
    assert got[4].startswith("changed in the last 5 minutes")
    assert got[5].startswith("armed and conflicting")
    assert got[6].startswith("based on b5")
    assert got[7] == "eligible"
    assert verdicts(api, {1})[1] == "eligible"


def test_the_message_keeps_every_commit_s_reason_and_drops_the_claim_and_trailers(
    tmp_path: Path,
) -> None:
    repo = scratch(tmp_path)
    git(repo.root, "switch", "-q", "-c", "work")
    commit(repo.root, "claim", "chore: claim The bell\n\nMarks the entry.")
    commit(
        repo.root,
        "fix",
        "fix: ring the bell\n\nIt was silent on mute.\n\nCo-Authored-By: Bot <b@x>",
    )
    sha = commit(
        repo.root, "more", "fix: keep the bell apart\n\nThe review found a shared tone."
    )
    original = {
        "number": 9,
        "title": "fix: ring the bell",
        "sha": sha,
        "coauthors": ["Bo <bo@x>"],
    }
    assert pr_batch.message(repo, original) == (
        "fix: ring the bell (#9)\n\n"
        "fix: ring the bell:\nIt was silent on mute.\n\n"
        "fix: keep the bell apart:\nThe review found a shared tone.\n\n"
        "Co-authored-by: Bo <bo@x>\n"
    )


def test_a_one_commit_original_keeps_its_body_alone(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    git(repo.root, "switch", "-q", "-c", "work")
    sha = commit(
        repo.root, "fix", "fix: ring the bell\n\nIt was silent on mute:\n- even loud"
    )
    original = {"number": 9, "title": "fix: ring the bell", "sha": sha}
    assert pr_batch.message(repo, original) == (
        "fix: ring the bell (#9)\n\nIt was silent on mute:\n- even loud\n"
    )


def test_a_stacked_original_s_message_starts_at_the_one_below(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    git(repo.root, "switch", "-q", "-c", "work")
    below = commit(repo.root, "low", "fix: the lower one\n\nBelow.")
    sha = commit(repo.root, "up", "fix: the upper one\n\nAbove.")
    original = {"number": 10, "title": "fix: the upper one", "sha": sha}
    assert (
        pr_batch.message(repo, original, below)
        == "fix: the upper one (#10)\n\nAbove.\n"
    )


def test_close_closes_only_originals_in_the_batch_branch_at_their_recorded_head(
    tmp_path: Path,
) -> None:
    """#2 moved since it was recorded; #3 was dropped from the batch in step 2, so the branch has no commit for
    it; #4's close is refused. Only #1 is closed, and only its recorded head's unfinished run is cancelled."""
    repo = scratch(tmp_path)
    git(repo.root, "switch", "-q", "-c", "batch")
    for n in (1, 2, 4):
        commit(repo.root, f"f{n}", f"fix: thing {n} (#{n})")
    originals = [
        {"number": 1, "sha": "sha1", "head": "b1", "armed": True},
        {"number": 2, "sha": "old2", "head": "b2", "armed": False},
        {"number": 3, "sha": "sha3", "head": "b3", "armed": True},
        {"number": 4, "sha": "sha4", "head": "b4", "armed": False},
    ]
    api = FakeGitHub(
        {
            **{f"repos/{SLUG}/pulls/{n}": pull(n) for n in (1, 2, 3, 4)},
            f"repos/{SLUG}/actions/runs?branch=b1&per_page=20": {
                "workflow_runs": [
                    {"id": 7, "status": "queued", "head_sha": "sha1"},
                    {"id": 8, "status": "completed", "head_sha": "sha1"},
                    {"id": 9, "status": "in_progress", "head_sha": "other"},
                ]
            },
        },
        failing=frozenset({f"repos/{SLUG}/pulls/4"}),
    )
    lines = pr_batch.close(api, repo, 50, originals)
    assert lines[0] == "#1: closed; cancelled 1 run(s)"
    assert lines[1].startswith("#2: not closed: it moved")
    assert lines[2].startswith("#3: not closed: the batch branch has no commit for it")
    assert lines[3].startswith("#4: NOT closed: GitHub refused")
    writes = api.writes()
    assert [w[:2] for w in writes][:3] == [
        ("PATCH", f"repos/{SLUG}/pulls/1"),
        ("POST", f"repos/{SLUG}/issues/1/comments"),
        ("POST", f"repos/{SLUG}/actions/runs/7/cancel"),
    ]
    assert writes[1][2]["body"].startswith(f"{AGENT_LINE}Closed: batched into #50")
    assert "Auto-merge was on" in writes[1][2]["body"]
    assert not [w for w in writes if w[1].endswith("/4/comments")], (
        "a refused close gets no note"
    )
    assert not [w for w in writes if "/3" in w[1]]


def test_landed_names_each_commit_and_flags_one_not_on_the_default_branch(
    tmp_path: Path,
) -> None:
    repo = scratch(tmp_path)
    commit(repo.root, "old", "fix: an old thing that cites (#1)")
    main_at = git(repo.root, "rev-parse", "HEAD")
    sha = commit(repo.root, "a", "fix: ring the bell (#11)")
    git(repo.root, "update-ref", "refs/remotes/origin/main", "HEAD")
    api = FakeGitHub({})
    originals = [{"number": 11, "main_at": main_at}, {"number": 1, "main_at": main_at}]
    lines, every = pr_batch.landed(api, repo, 50, originals)
    assert lines == [f"#11: landed as {sha[:len(lines[0].split()[-1])]}",
                     "#1: NOT on origin/main: reopen it, with the reason"]  # fmt: skip
    assert every is False
    (write,) = api.writes()
    assert write[1] == f"repos/{SLUG}/issues/11/comments"
    assert write[2]["body"].startswith(f"{AGENT_LINE}Landed in #50 as {sha[:7]}")


BATCH_COMMITS = {f"repos/{SLUG}/pulls/50/commits?per_page=100": [
    {"commit": {"message": "fix: ring the bell (#11)\n\nWhy."}},
    {"commit": {"message": "docs: say so (#12)"}},
]}  # fmt: skip


def test_landed_finds_an_original_in_a_squash_whose_message_is_the_batch_s_description(
    tmp_path: Path,
) -> None:
    """A repo that squashes with the pull request's description as the message names no original as `(#n)`, nor
    the batch itself; the merged batch's own commits name the originals, and GitHub names its merge commit."""
    repo = scratch(tmp_path)
    main_at = git(repo.root, "rev-parse", "HEAD")
    sha = commit(repo.root, "a", "Batch two things\n\nLands #11 and #12.")
    commit(repo.root, "b", "fix: follow up on the batch #50 (#51)")
    git(repo.root, "update-ref", "refs/remotes/origin/main", "HEAD")
    api = FakeGitHub(
        {**BATCH_COMMITS,
         f"repos/{SLUG}/pulls/50": {"number": 50, "merged": True, "merge_commit_sha": sha}}
    )  # fmt: skip
    originals = [{"number": n, "main_at": main_at} for n in (11, 12, 13)]
    lines, every = pr_batch.landed(api, repo, 50, originals)
    short = lines[0].split()[-1]
    assert sha.startswith(short)
    assert lines == [f"#11: landed in #50 as {short}", f"#12: landed in #50 as {short}",
                     "#13: NOT on origin/main: reopen it, with the reason"]  # fmt: skip
    assert every is False
    bodies = [w[2]["body"] for w in api.writes()]
    assert [b.split(".")[0] for b in bodies] == [
        f"{AGENT_LINE}Landed in #50 as {short}"
    ] * 2


def test_landed_takes_no_squash_for_a_batch_not_merged_or_not_on_the_default_branch(
    tmp_path: Path,
) -> None:
    """The batch's commits alone prove nothing: it must be merged, and its merge commit on the default branch."""
    repo = scratch(tmp_path)
    main_at = git(repo.root, "rev-parse", "HEAD")
    elsewhere = commit(repo.root, "a", "Batch two things")
    git(repo.root, "reset", "-q", "--hard", main_at)
    originals = [{"number": 11, "main_at": main_at}]
    for batch in ({"number": 50, "merged": False, "merge_commit_sha": elsewhere},
                  {"number": 50, "merged": True, "merge_commit_sha": elsewhere},
                  None):  # fmt: skip
        api = FakeGitHub({**BATCH_COMMITS, f"repos/{SLUG}/pulls/50": batch})
        lines, every = pr_batch.landed(api, repo, 50, originals)
        assert lines == ["#11: NOT on origin/main: reopen it, with the reason"]
        assert every is False
        assert not api.writes()


def test_classic_branch_protection_s_required_checks_count_too() -> None:
    """A repo without rulesets requires its checks in branch protection; a red pull request there is its owner's."""
    api = github(
        [pull(1)],
        **{
            f"repos/{SLUG}/rules/branches/main": [],
            f"repos/{SLUG}/branches/main/protection/required_status_checks": {
                "contexts": ["ci"]
            },
            f"repos/{SLUG}/commits/sha1/check-runs?per_page=100": checks(
                ("ci", "failure", 11)
            ),
            f"repos/{SLUG}/actions/runs?check_suite_id=11": {
                "workflow_runs": [{"conclusion": "failure"}]
            },
        },
    )
    assert verdicts(api)[1] == "a required check failed: its owner's"


def test_an_unrelated_workflow_still_running_does_not_hide_a_failure() -> None:
    api = github(
        [pull(1)],
        **{
            f"repos/{SLUG}/commits/sha1/check-runs?per_page=100": checks(
                ("ci", "failure", 11)
            ),
            f"repos/{SLUG}/actions/runs?check_suite_id=11": {
                "workflow_runs": [{"conclusion": "failure", "workflow_id": 5}]
            },
            f"repos/{SLUG}/actions/runs?head_sha=sha1&per_page=20": {
                "workflow_runs": [{"status": "in_progress", "workflow_id": 6}]
            },
        },
    )
    assert verdicts(api)[1] == "a required check failed: its owner's"


def test_the_issues_an_original_closes_come_from_its_closing_keywords() -> None:
    body = "Fixes #12 and closes #3.\nResolved: #4\nSee #5. Also fix: #6, closes example/other#7"
    assert pr_batch.closing_issues(body) == [3, 4, 6, 12]
    assert pr_batch.closing_issues(None) == []
    assert pr_batch.closing_issues("Resolved\n#10 remains open") == []


DEPENDABOT = {"login": "dependabot[bot]"}
RENOVATE = {"login": "renovate[bot]"}


def renovate_body(*updates: str) -> str:
    """Renovate's table, one row per (package, update type)."""
    rows = "\n".join(
        f"| [p{i}](https://example.com) | action | {u} | `v1.0.0` → `v1.0.1` |"
        for i, u in enumerate(updates)
    )
    return f"This PR contains the following updates:\n\n| Package | Type | Update | Change |\n|---|---|---|---|\n{rows}\n"


def test_dependency_bots_patch_and_minor_updates_are_batched_without_being_named() -> (
    None
):
    """Dependabot and Renovate open pull requests under their own logins; their small updates are what a batch is
    for. Someone else's pull request still needs naming."""
    api = github(
        [
            pull(1, user=DEPENDABOT, title="Bump requests from 2.31.0 to 2.32.3"),
            pull(2, user=RENOVATE, title="chore(deps): update dependency ruff to v0.8.4",
                 body=renovate_body("patch")),
            pull(3, user={"login": "app/dependabot"},
                 title="build(deps): bump lodash from 4.17.20 to 4.18.0 in /web"),
            pull(4, user=RENOVATE, title="chore(deps): update all non-major dependencies",
                 body=renovate_body("minor", "patch", "digest")),
            pull(5, user={"login": "renovate"}, title="Bump x from 1.0.0 to 1.0.1"),
        ]
    )  # fmt: skip
    got = verdicts(api)
    assert got[1] == got[2] == got[3] == got[4] == "eligible"
    assert got[5].startswith("someone else's"), "a person's login is not the bot's"


def test_a_major_update_is_merged_alone_and_unreadable_versions_are_left_alone() -> (
    None
):
    major = "a major version update: merge it alone, after reading its release notes"
    grouped = (
        "Bumps the pip group with 2 updates: [a](x) and [b](y).\n"
        "Updates `a` from 1.2.0 to 1.3.0\n- [Release notes](x)\n"
        "Updates `b` from 3.9.1 to 4.0.0\n"
    )
    api = github(
        [
            pull(1, user=DEPENDABOT, title="Bump flask from 2.3.3 to 3.0.0"),
            pull(2, user=DEPENDABOT, title="Bump pydantic from 0.9.2 to 0.10.0"),
            pull(3, user=DEPENDABOT, title="Bump pydantic from 0.9.2 to 0.9.3"),
            pull(4, user=RENOVATE, title="chore(deps): update astral-sh/setup-uv action to v10",
                 body=renovate_body("major")),
            pull(5, user=RENOVATE, title="Update dependency foo to v2"),
            pull(6, user=RENOVATE, title="Update dependency foo to v2.1.0",
                 labels=[{"name": "major"}]),
            pull(7, user=RENOVATE, title="Update all dependencies",
                 body=renovate_body("minor", "major")),
            pull(8, user=DEPENDABOT, title="Bump the pip group with 2 updates", body=grouped),
            pull(9, user=DEPENDABOT, title="Bump the pip group with 1 update",
                 body="Updates `a` from 1.2.0 to 1.3.0\n"),
            pull(10, user=DEPENDABOT, title="Bump actions/cache from 1a2b3c4 to 5d6e7f8"),
            pull(11, user=RENOVATE, title="Update dependency foo (major)"),
            pull(12, user=RENOVATE, title="Update some things"),
        ]
    )  # fmt: skip
    got = verdicts(api)
    for n in (1, 2, 4, 5, 6, 7, 8, 11):
        assert got[n] == major, (n, got[n])
    assert got[3] == got[9] == "eligible"
    for n in (10, 12):
        assert got[n].startswith("a dependency update whose versions can't be read"), (
            n,
            got[n],
        )
    assert verdicts(api, {1, 10})[1] == "eligible", "your person may name a major one"
    assert verdicts(api, {1, 10})[10] == "eligible"


def test_close_leaves_a_dependency_bot_s_pull_request_open(tmp_path: Path) -> None:
    """Closing a Dependabot or Renovate pull request tells the bot to skip that version; it closes the pull
    request itself once the batch lands. Its runs are still cancelled."""
    originals = [
        {"number": 1, "sha": "sha1", "head": "dependabot/pip/a", "armed": False,
         "login": "dependabot[bot]"},
    ]  # fmt: skip
    api = FakeGitHub(
        {
            f"repos/{SLUG}/pulls/1": pull(1, user=DEPENDABOT),
            f"repos/{SLUG}/actions/runs?branch=dependabot%2Fpip%2Fa&per_page=20": {
                "workflow_runs": [{"id": 7, "status": "queued", "head_sha": "sha1"}]
            },
        }
    )
    repo = scratch(tmp_path)
    git(repo.root, "switch", "-q", "-c", "batch")
    commit(repo.root, "f1", "chore(deps): bump a from 1.0.0 to 1.0.1 (#1)")
    lines = pr_batch.close(api, repo, 50, originals)
    assert lines == [
        "#1: left open (a dependency bot's: it closes it once the batch lands); cancelled 1 run(s)"
    ]
    writes = api.writes()
    assert not [w for w in writes if w[0] == "PATCH"], "never closed"
    (note,) = [w for w in writes if w[1].endswith("/1/comments")]
    assert note[2]["body"].startswith(f"{AGENT_LINE}Batched into #50. Left open")
    assert ("POST", f"repos/{SLUG}/actions/runs/7/cancel", None) in writes


def test_record_keeps_the_pull_request_s_login(tmp_path: Path) -> None:
    """close reads it to tell a dependency bot's pull request from the rest."""
    repo = scratch(tmp_path)
    git(repo.root, "switch", "-q", "-c", "b1")
    sha = commit(repo.root, "f1", "fix: one")
    git(repo.root, "update-ref", "refs/pull/1/head", sha)
    git(repo.root, "switch", "-q", "main")
    git(repo.root, "remote", "add", "origin", str(repo.root))
    pr = pull(
        1, user=DEPENDABOT, head={"sha": sha, "ref": "b1", "repo": {"full_name": SLUG}}
    )
    (one,) = pr_batch.record(FakeGitHub({f"repos/{SLUG}/pulls/1": pr}), repo, [1])
    assert one["login"] == "dependabot[bot]"


def test_review_of_71_bot_pull_requests_armed_held_or_unclear_are_left_out() -> None:
    """A bot's pull request stays open when batched, so it must not read as eligible again while its batch is
    open; one armed lands on its own; a 0.x title or table, a replacement, and a stray later table are read
    with care."""
    major = "a major version update: merge it alone, after reading its release notes"
    unreadable = "a dependency update whose versions can't be read"
    stray = (
        "| Package | Update |\n|---|---|\n\nRelease notes:\n\n"
        "| Version | Notes |\n|---|---|\n| 2.0 | big |\n"
    )
    zero = (
        "| Package | Type | Update | Change |\n|---|---|---|---|\n"
        "| ruff | pypi | minor | `0.7.4` → `0.8.0` |\n"
    )
    batch = pull(
        9,
        head={
            "sha": "sha9",
            "ref": "batch/2026-12-16-1-2",
            "repo": {"full_name": SLUG},
        },
        title="chore: batch two updates",
        body="Lands #1, #2 together, one commit each.\n\nSee #3 for context.",
    )
    api = github(
        [
            pull(1, user=DEPENDABOT, title="Bump a from 1.0.0 to 1.0.1"),
            pull(2, user=DEPENDABOT, title="Bump b from 1.0.0 to 1.0.1"),
            pull(3, user=DEPENDABOT, title="Bump c from 1.0.0 to 1.0.1"),
            pull(4, user=DEPENDABOT, title="Bump d from 1.0.0 to 1.0.1",
                 auto_merge={"merge_method": "squash"}),
            pull(5, user=RENOVATE, title="update dependency ruff to v0.8.0"),
            pull(6, user=RENOVATE, title="update dependency ruff", body=zero),
            pull(7, user=DEPENDABOT, title="Bump foo from 1.0 to 2.0", body=stray),
            pull(8, user=RENOVATE, title="Replace dependency a with b",
                 body=renovate_body("replacement")),
            batch,
        ],
        **{f"repos/{SLUG}/pulls/4": {"mergeable": True}},
    )  # fmt: skip
    got = verdicts(api)
    assert got[1] == got[2] == "in open batch #9"
    assert got[3] == "eligible", "only the batch's Lands line counts"
    assert got[4].startswith("armed: it lands on its own")
    assert got[5].startswith(unreadable)
    assert got[6] == got[7] == major
    assert got[8].startswith(unreadable)


def test_second_review_of_71_requirement_members_named_armed_bots_and_batches() -> None:
    """A Dependabot group member written as a new requirement names no old version; an armed bot's pull request
    stays armed even when named (close never closes it, so it would land alone); a batch is no candidate."""
    group = (
        "Updates the requirements on [a](x) and [b](y) to permit the latest version.\n"
        "Updates `a` from 1.2.0 to 1.3.0\nUpdates `b` to 3.0.0\n"
    )
    batch = pull(9, head={"sha": "sha9", "ref": "batch/x", "repo": {"full_name": SLUG}})
    api = github(
        [
            pull(1, user=DEPENDABOT, title="Bump the pip group with 2 updates", body=group),
            pull(2, user=DEPENDABOT, title="Bump d from 1.0.0 to 1.0.1",
                 auto_merge={"merge_method": "squash"}),
            batch,
        ],
        **{f"repos/{SLUG}/pulls/2": {"mergeable": True}},
    )  # fmt: skip
    got = verdicts(api, {2})
    assert got[1].startswith("a dependency update whose versions can't be read")
    assert got[2].startswith("armed: it lands on its own")
    assert got[9] == "a batch itself"


@pytest.fixture(params=["merge", "zdiff3"])
def like_ci(request, tmp_path_factory, monkeypatch) -> None:
    """The tool's own git calls under a global config like CI's (no name or email, so git may not make one up)
    or like a person's (another conflict style): its answers must not change."""
    config = tmp_path_factory.mktemp("home") / "gitconfig"
    config.write_text(
        f"[user]\n\tuseConfigOnly = true\n[merge]\n\tconflictstyle = {request.param}\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    ):
        monkeypatch.delenv(name, raising=False)


def _conflicting(tmp_path: Path, lines: int) -> SimpleNamespace:
    """A scratch repo whose main and branch `b` each change the same `lines` separate lines of one file, so a
    merge conflicts in as many hunks; `gone` is deleted on main and changed on `b` (not a content conflict)."""
    repo = scratch(tmp_path)
    # 5 unchanged lines between changes: git joins conflicts 3 or fewer lines apart in its default style
    body = "".join(f"line {i}\n" + "same\n" * 5 for i in range(lines))
    (repo.root / "f").write_text(body)
    (repo.root / "gone").write_text("x\n")
    git(repo.root, "add", "f", "gone")
    git(repo.root, "commit", "-q", "-m", "chore: two files")
    start = git(repo.root, "rev-parse", "HEAD")
    git(repo.root, "tag", "start")
    git(repo.root, "checkout", "-q", "-b", "b")
    (repo.root / "f").write_text(body.replace("line", "theirs"))
    (repo.root / "gone").write_text("y\n")
    git(repo.root, "commit", "-q", "-am", "fix: theirs")
    repo.theirs = git(repo.root, "rev-parse", "HEAD")
    git(repo.root, "checkout", "-q", "main")
    (repo.root / "f").write_text(body.replace("line", "ours"))
    git(repo.root, "rm", "-q", "gone")
    git(repo.root, "commit", "-q", "-am", "fix: ours")
    git(repo.root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo.root, "checkout", "-q", "-b", "clean", start)
    commit(repo.root, "other", "feat: elsewhere")
    repo.clean = git(repo.root, "rev-parse", "HEAD")
    git(repo.root, "checkout", "-q", "main")
    return repo


def test_a_test_merge_names_each_conflicting_file_with_its_hunks(
    tmp_path: Path, like_ci: None
) -> None:
    """GitHub's mergeable flag reads as conflicting until it has worked it out, often for minutes after the
    default branch moves; a local test merge answers at once."""
    repo = _conflicting(tmp_path, 3)
    assert pr_batch.merge_conflicts(repo.root, repo.ref, repo.clean) == []
    got = dict(pr_batch.merge_conflicts(repo.root, repo.ref, repo.theirs))
    assert got == {"f": 3, "gone": None}, "None: not a content conflict"
    assert pr_batch.merge_conflicts(repo.root, repo.ref, "0" * 40) is pr_batch.UNKNOWN


def test_small_conflicts_are_small_and_others_large() -> None:
    assert pr_batch.small([("a", 1), ("b", 2)])
    assert not pr_batch.small([("a", 9)]), "too many hunks"
    assert not pr_batch.small([("a", 1), ("b", 1), ("c", 1), ("d", 1)]), (
        "too many files"
    )
    assert not pr_batch.small([("a", None)]), (
        "a delete or rename conflict needs a decision"
    )


def _probing(answers: dict[int, object]):
    return lambda n, sha: answers.get(n, [])


def test_an_armed_pull_request_github_has_not_worked_out_is_tested_locally() -> None:
    """Armed, with GitHub's flag still unknown: the local test merge decides. Clean or a small conflict is
    eligible (the batch resolves a small one); a large one stays its owner's while it is being worked on, and
    is eligible once no one touched it for an hour."""
    armed = {"merge_method": "squash"}
    recent = "2026-12-09T11:30:00Z"  # 30 minutes before NOW
    api = github(
        [
            pull(1, auto_merge=armed),
            pull(2, auto_merge=armed),
            pull(3, auto_merge=armed),
            # A comment (the batcher's own, say) moves updated_at but is no one working on it: the hour runs
            # from the head commit.
            pull(4, auto_merge=armed, updated_at=recent),
            pull(5),
        ],
        **{f"repos/{SLUG}/pulls/{n}": {"mergeable": None} for n in range(1, 6)},
        **{f"repos/{SLUG}/commits/sha3": {"commit": {"committer": {"date": recent}}}},
    )
    large = [("a", 4), ("b", 4), ("c", 4), ("d", 4)]
    probe = _probing({1: [], 2: [("f", 2)], 3: large, 4: large, 5: [("f", 1)]})
    got = {
        n: why
        for n, why, _ in pr_batch.candidates(api, SLUG, "main", set(), NOW, probe=probe)
    }
    assert got[1] == "eligible"
    assert (
        got[2].startswith("eligible") and "f (2 hunks)" in got[2] and "small" in got[2]
    )
    assert got[3].startswith("armed with a large conflict"), got[3]
    assert got[4].startswith("eligible") and "no push for an hour" in got[4]
    assert got[5].startswith("eligible") and "small" in got[5]


def test_an_all_green_pull_request_that_conflicts_is_batched_not_merged_alone() -> None:
    api = github(
        [pull(1)],
        **{
            f"repos/{SLUG}/commits/sha1/check-runs?per_page=100": checks(
                ("ci", "success", 12)
            )
        },
    )
    got = pr_batch.candidates(
        api, SLUG, "main", set(), NOW, probe=_probing({1: [("f", 1)]})
    )
    assert got[0][1].startswith("eligible"), got


def test_without_a_local_answer_github_s_flag_still_decides() -> None:
    api = github(
        [pull(1, auto_merge={"merge_method": "squash"})],
        **{f"repos/{SLUG}/pulls/1": {"mergeable": None}},
    )
    got = pr_batch.candidates(
        api, SLUG, "main", set(), NOW, probe=lambda n, sha: pr_batch.UNKNOWN
    )
    assert got[0][1].startswith("armed and conflicting")


def test_eligible_pull_requests_that_conflict_with_each_other_are_named(
    tmp_path: Path, like_ci: None
) -> None:
    repo = _conflicting(tmp_path, 1)
    git(repo.root, "checkout", "-q", "-b", "also", "start")
    (repo.root / "f").write_text((repo.root / "f").read_text().replace("line", "also"))
    git(repo.root, "commit", "-q", "-am", "fix: also")
    also = git(repo.root, "rev-parse", "HEAD")
    assert pr_batch.overlaps(
        repo.root, "start", [(1, also), (2, repo.theirs), (3, repo.clean)]
    ) == [(1, 2, ["f"])]
    # On main, `theirs` already conflicts (its verdict says so), so it pairs with nothing; a change main made
    # is no conflict between two pull requests.
    git(repo.root, "checkout", "-q", "-b", "newer", "main")
    newer = commit(repo.root, "elsewhere", "feat: built on the newer main")
    assert pr_batch.overlaps(repo.root, repo.ref, [(1, repo.theirs), (2, newer)]) == []


def test_a_file_name_git_quotes_still_counts_its_hunks(tmp_path: Path) -> None:
    """Without -z, git quotes a name with non-ASCII characters, a quote or a tab, and the hunks went uncounted."""
    repo = scratch(tmp_path)
    name = 'caf\u00e9 "x".txt'
    (repo.root / name).write_text("a\n")
    git(repo.root, "add", name)
    git(repo.root, "commit", "-q", "-m", "chore: a file")
    git(repo.root, "checkout", "-q", "-b", "b")
    (repo.root / name).write_text("b\n")
    git(repo.root, "commit", "-q", "-am", "fix: b")
    theirs = git(repo.root, "rev-parse", "HEAD")
    git(repo.root, "checkout", "-q", "main")
    (repo.root / name).write_text("c\n")
    git(repo.root, "commit", "-q", "-am", "fix: c")
    git(repo.root, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert pr_batch.merge_conflicts(repo.root, repo.ref, theirs) == [(name, 1)]


def test_when_the_default_branch_cannot_be_fetched_no_test_merge_decides(
    tmp_path: Path,
) -> None:
    """Offline or signed out, a stale origin/main would answer every verdict: GitHub's flag decides instead."""
    repo = _conflicting(tmp_path, 1)  # no origin remote: the fetch fails
    probe = pr_batch.git_probe(repo.root, repo.ref, "main")
    assert probe(1, repo.theirs) is pr_batch.UNKNOWN
