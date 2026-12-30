#!/usr/bin/env python3
# SPDX-License-Identifier: MIT

"""Refuse a merge of code that has no fresh review: a PreToolUse hook on Bash calls that merge a pull request.

The `work:pr` skill's step 5 has a fresh reviewer agent post its findings as a pull request comment that starts
with the agent line. Before `gh pr merge` (with or without `--auto`), and before the REST calls that do the same
(`gh api -X PUT repos/<owner>/<repo>/pulls/<n>/merge` or `.../pulls/<n>/ccr/auto_merge`, the only way a cloud
session can merge), this hook reads the pull request's comments once. None starts with the agent line: it refuses
the merge and says to run step 5 first. Any agent comment counts, since the reviewer's has no mark of its own,
except the notes the `pr-batch` command posts. A batch pull request (the `work:pr-batch` skill's, on a branch
that starts `batch/`) needs none: its originals were already reviewed, and its own CI is the check. A pull
request that changes only Markdown files is warned about, never refused. GitHub can't be asked (offline, `gh`
missing or failing, too slow): it warns that it could not check, and the merge goes ahead. Set BLOCKING to False
to warn in every case. Standard library only; never fails the call.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

# True: refuse a merge whose pull request carries code and has no review comment. False: only warn.
BLOCKING = True

# How the reviewer's comment starts (the agent line from the `work:pr` skill's step 5).
MARKER = "🤖 **Agent update**"
# How `pr-batch`'s own notes start (note_body in scripts/pr_batch.py): they say where a pull request went, not
# that anyone reviewed it, and one can be merged after its note (handed back by a batch, or a bot's left open).
BATCH_NOTE = MARKER + " — Claude Code, pr-batch "
# The head branch of a `work:pr-batch` combined pull request: it gets no fresh review.
BATCH_PREFIX = "batch/"
# Seconds for one GitHub lookup, and for all of them in one command; the hook's limit in hooks.json is longer.
GH_TIMEOUT = 5
BUDGET = 9

# `gh pr merge` flags that take a value, so the next word is not the pull request.
VALUE_FLAGS = {
    "-A",
    "--author-email",
    "-b",
    "--body",
    "-F",
    "--body-file",
    "-t",
    "--subject",
    "--match-head-commit",
}
REPO_FLAGS = {"-R", "--repo"}
PUNCTUATION = ";&|()"
# A redirection and its target (`2>&1`, `> out`, `2>/dev/null`): not an argument of the command.
REDIRECTION = re.compile(r"\d*(?:>>|>&|<&|>|<)\s*[^\s;&|()]+")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# A redirection whose target is quoted: the operator ends the unquoted text before the quote.
REDIRECTION_BEFORE_QUOTE = re.compile(r"\d*(?:>>|>&|<&|>|<)\s*$")
# A `#` that starts a word, to the end of its line: a comment. In text that follows a quote, only after a space.
COMMENT = re.compile(r"(?:(?<=[\s;&|()])|\A)#[^\n]*")
COMMENT_AFTER_QUOTE = re.compile(r"(?<=[\s;&|()])#[^\n]*")
# A quoted string, left as it is when redirections are taken out.
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
# A `cd` to a folder only the shell knows (`cd "$WT"`, `cd $(...)`): which repo gh merges in is unknown.
UNKNOWN = "<unknown folder>"
# A pull request named by `$N` or `$(...)`: only the shell knows which.
UNKNOWN_PR = "<unknown pull request>"
# The REST paths that merge a pull request, or set it to merge when its checks pass.
# The pull request may be `$N` (only the shell knows it); the path may be a full address and carry a query.
API_MERGE = re.compile(
    r"^(?:https://api\.github\.com)?/?repos/([^/\s]+)/([^/\s]+)/pulls/([^/\s?]+)/(?:merge|ccr/auto_merge)/?(?:\?\S*)?$"
)
# `gh api` flags that name the HTTP method.
METHOD_FLAGS = {"-X", "--method"}
# What a pull request's file list is cut at: one this long may have more, so it is taken to carry code.
FILES_PAGE = 100
# Words that start a command without changing it.
WRAPPERS = {"env", "command"}

Fetch = Callable[[list[str], "str | None", float], "dict | None"]


def merges(command: str, cwd: str | None) -> list[tuple[list[str], str | None]]:
    """Each `gh pr merge` in the command: the `gh pr view` arguments naming the same pull request, and the
    directory it runs in (after any `cd` before it)."""
    text = command.replace("\\\n", " ")
    parts = QUOTED.split(text)
    quoted = QUOTED.findall(text) + [""]
    pieces = []
    for i, part in enumerate(parts):
        quote = quoted[i]
        # A comment runs to the end of its line, and a line ends a command; neither inside quotes.
        part = (COMMENT if i == 0 else COMMENT_AFTER_QUOTE).sub("", part)
        part = REDIRECTION.sub(" ", part.replace("\n", " ; "))
        if quote and REDIRECTION_BEFORE_QUOTE.search(part):
            part, quote = REDIRECTION_BEFORE_QUOTE.sub(" ", part), " "
        pieces.append(part + quote)
    text = "".join(pieces)
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
        lexer.whitespace_split = True
        lexer.commenters = ""
        words = list(lexer)
    except ValueError:
        return []
    # Each command's words, and the subshell brackets between them: a `cd` inside `( )` ends with it.
    items: list[list[str] | str] = [[]]
    for word in words:
        if word and set(word) <= set(PUNCTUATION):
            items.extend(c for c in word if c in "()")
            items.append([])
        else:
            items[-1].append(word)  # type: ignore[union-attr]
    found = []
    outer: list[str | None] = []
    for segment in items:
        if segment == "(":
            outer.append(cwd)
            continue
        if segment == ")":
            cwd = outer.pop() if outer else cwd
            continue
        assert isinstance(segment, list)
        env_repo: list[str] = []
        while segment and (segment[0] in WRAPPERS or ASSIGNMENT.match(segment[0])):
            if segment[0].startswith("GH_REPO="):
                env_repo = ["--repo", segment[0].split("=", 1)[1]]
            if segment[0] == "env":
                segment = segment[1:]
                while segment and segment[0].startswith("-"):
                    segment = (
                        segment[2:]
                        if segment[0] in ("-u", "--unset", "-C", "--chdir")
                        else segment[1:]
                    )
                continue
            segment = segment[1:]
        if segment[:1] == ["cd"] and len(segment) > 1:
            where = os.path.expanduser(segment[1])
            if "$" in where or "`" in where:
                cwd = UNKNOWN
            elif os.path.isabs(where):
                cwd = os.path.normpath(where)
            elif cwd and cwd != UNKNOWN:
                cwd = os.path.normpath(os.path.join(cwd, where))
            continue
        if not segment or os.path.basename(segment[0]) != "gh":
            continue
        if segment[1:2] == ["api"]:
            merged = api_merge(segment[2:])
            if merged:
                shell = "$" in merged[0] or "`" in merged[0]
                found.append((merged, UNKNOWN_PR if shell else cwd))
            continue
        if segment[1:3] != ["pr", "merge"] or "--disable-auto" in segment:
            continue
        target: list[str] = []
        repo = env_repo
        args = iter(segment[3:])
        for word in args:
            name = word.split("=", 1)[0]
            if name in REPO_FLAGS:
                repo = [
                    "--repo",
                    word.split("=", 1)[1] if "=" in word else next(args, ""),
                ]
            elif name in VALUE_FLAGS:
                if "=" not in word:
                    next(args, None)
            elif not word.startswith("-") and not target:
                target = [word]
        if target and ("$" in target[0] or "`" in target[0]):
            found.append((target + repo, UNKNOWN_PR))
            continue
        found.append((target + repo, cwd))
    return found


def api_merge(args: list[str]) -> list[str]:
    """The `gh pr view` arguments for the pull request a `gh api` call merges, or [] when it merges none: only
    a PUT to a pull request's `merge` or `ccr/auto_merge` path does (a DELETE takes auto-merge off)."""
    method = "GET"
    target: list[str] = []
    words = iter(args)
    for word in words:
        name, _, value = word.partition("=")
        if name in METHOD_FLAGS:
            method = value or next(words, "")
        elif word.startswith("-X") and len(word) > 2:
            method = word[2:]
        elif not word.startswith("-") and not target:
            match = API_MERGE.match(word)
            if match:
                target = [
                    match.group(3),
                    "--repo",
                    f"{match.group(1)}/{match.group(2)}",
                ]
    return target if method.upper() == "PUT" else []


def gh_json(args: list[str], cwd: str | None, timeout: float) -> Any:
    """What a `gh` call printed, parsed, or None when it failed."""
    if timeout <= 0:
        return None
    done = subprocess.run(
        ["gh", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return json.loads(done.stdout) if done.returncode == 0 else None


def fetch_rest(number: str, repo: str, cwd: str | None, timeout: float) -> dict | None:
    """The same answer from the REST API, which a cloud session's `gh` serves where it refuses `gh pr view`."""
    base, each = f"repos/{repo}", timeout / 3
    pull = gh_json(["api", f"{base}/pulls/{number}"], cwd, each)
    comments = gh_json(
        ["api", f"{base}/issues/{number}/comments?per_page=100"], cwd, each
    )
    files = gh_json(
        ["api", f"{base}/pulls/{number}/files?per_page={FILES_PAGE}"], cwd, each
    )
    if pull is None or comments is None or files is None:
        return None
    return {
        "comments": [comment["body"] for comment in comments],
        "head": pull["head"]["ref"] or "",
        "files": [changed["filename"] for changed in files],
    }


def fetch_pr(selector: list[str], cwd: str | None, timeout: float) -> dict | None:
    """The pull request's comment bodies, head branch and changed files, or None when GitHub could not be
    asked. `gh pr view` first; where it fails and the selector names a number and a repo, the REST API with
    the time that is left."""
    start = time.monotonic()
    try:
        answer = gh_json(
            ["pr", "view", *selector, "--json", "comments,headRefName,files"],
            cwd,
            timeout,
        )
        if answer is not None:
            return {
                "comments": [comment["body"] for comment in answer["comments"]],
                "head": answer.get("headRefName") or "",
                "files": [changed["path"] for changed in answer.get("files") or []],
            }
        if len(selector) == 3 and selector[0].isdigit() and selector[1] == "--repo":
            left = timeout - (time.monotonic() - start)
            return fetch_rest(selector[0], selector[2], cwd, left)
        return None
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        return None


def has_review(pr: dict) -> bool:
    """A review comment, or a batch pull request, which needs none."""
    if str(pr.get("head") or "").startswith(BATCH_PREFIX):
        return True
    bodies = [body.lstrip() for body in pr["comments"]]
    return any(b.startswith(MARKER) and not b.startswith(BATCH_NOTE) for b in bodies)


def carries_code(pr: dict) -> bool:
    """Whether the pull request changes anything but Markdown. An answer with no file list, an empty one or a
    full page of files (more may follow) is taken to carry code."""
    files = pr.get("files") or []
    if not files or len(files) >= FILES_PAGE:
        return True
    return not all(str(name).lower().endswith(".md") for name in files)


def describe(selector: list[str]) -> str:
    target = selector[0] if selector and selector[0] != "--repo" else "for this branch"
    return target + (f" in {selector[-1]}" if "--repo" in selector else "")


def warn(text: str) -> dict:
    return {
        "systemMessage": text,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": text,
        },
    }


def decide(
    event: dict, fetch: Fetch = fetch_pr, clock: Callable[[], float] = time.monotonic
) -> dict | None:
    if event.get("tool_name") != "Bash":
        return None
    command = (event.get("tool_input") or {}).get("command") or ""
    found = merges(command, event.get("cwd"))
    if not found:
        return None
    start = clock()
    unchecked, unreviewed, unknown = [], [], []
    refused = False
    for selector, cwd in found:
        if cwd == UNKNOWN_PR:
            unknown.append(describe(selector))
            continue
        if cwd == UNKNOWN:
            if "--repo" not in selector:
                unknown.append(describe(selector))
                continue
            cwd = None
        left = BUDGET - (clock() - start)
        pr = fetch(selector, cwd, min(GH_TIMEOUT, left)) if left > 0 else None
        if pr is None:
            unchecked.append(describe(selector))
        elif not has_review(pr):
            unreviewed.append(describe(selector))
            refused = refused or carries_code(pr)
    lines = (
        [
            f"work: could not check pull request {name} for a fresh-review comment (GitHub did not answer). "
            "Make sure the `work:pr` skill's step 5 ran: a fresh reviewer agent posted its findings as a comment."
            for name in unchecked
        ]
        + [
            f"work: could not check pull request {name} for a fresh-review comment: only the shell knows its "
            "folder or number. Make sure the `work:pr` skill's step 5 ran: a fresh reviewer agent posted "
            "its findings as a comment."
            for name in unknown
        ]
        + [
            f"work: pull request {name} has no fresh-review comment (one starting with the agent line). "
            "Run the `work:pr` skill's step 5 first: a fresh reviewer agent reviews it and posts its findings as a comment."
            for name in unreviewed
        ]
    )
    if not lines:
        return None
    text = "\n".join(lines)
    if BLOCKING and refused:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": text,
            }
        }
    return warn(text)


def main() -> None:
    try:
        answer = decide(json.load(sys.stdin))
    except (ValueError, AttributeError, TypeError):
        return
    if answer:
        print(json.dumps(answer))


if __name__ == "__main__":
    main()
