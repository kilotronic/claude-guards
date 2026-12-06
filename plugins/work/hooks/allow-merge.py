#!/usr/bin/env python3
# SPDX-License-Identifier: MIT

"""Let agents land pull requests: a PreToolUse hook that allows a Bash call that only merges, marks ready or arms one.

Claude Code's auto mode blocks `gh pr merge` as a destructive action even after the person said yes. In auto
mode only, this hook answers "allow" for that one command, so an agent told to merge can. It can't see whether
the person said yes, and it does not decide whether a merge is wanted: the repo's written rules still say when
to ask first (for example, when a merge deploys). In every other mode it says nothing, so the usual permission
prompt asks the person.

Allowed only when the whole command is `gh pr merge` with its own arguments: no `;`, `&&`, `|`, redirection,
`$(…)`, backticks or newlines, so nothing else can ride along. Never for `--admin` (it merges past required
checks) or `--body-file`/`-F` (it reads a local file into the merge commit). Anything else gets no answer and the
normal permission check runs.

A cloud session has no GraphQL, so `gh pr merge --auto` and `gh pr ready` fail there and it uses REST routes
instead. The same allow covers `gh pr ready <n>` and exactly these calls, with no other field or flag:
`gh api -X PUT repos/<o>/<r>/pulls/<n>/ccr/auto_merge -f merge_method=<squash|rebase|merge>`, `-X DELETE` on
that route (disarm), and `-X POST .../ccr/ready_for_review`. A direct merge route, `--input`, `-F` (which reads
files), `--jq` (gh's jq reads the environment), `--hostname`, a `-R` naming a host, and any other field get no
answer. Standard library only; never fails the call.
"""

from __future__ import annotations

import json
import re
import shlex
import sys

# Characters that would let a second command, a substitution or a filename wildcard ride along with the merge
# (`^` and `#` are wildcards in zsh with extendedglob).
UNSAFE = set(";&|<>`$\n\r(){}*?[]^#")
# Long flags that never get an allow: --admin merges past required checks; --body-file reads a local file.
REFUSED_LONG = ("--admin", "--body-file")
# The short form of --body-file, alone or in a cluster such as -sF.
REFUSED_SHORT = "F"


def is_refused_flag(word: str) -> bool:
    if word.startswith("--"):
        return word.split("=", 1)[0] in REFUSED_LONG
    return word.startswith("-") and REFUSED_SHORT in word[1:]


def is_plain_merge(command: str) -> bool:
    if UNSAFE & set(command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if words[:3] != ["gh", "pr", "merge"]:
        return False
    return not any(is_refused_flag(word) for word in words[3:]) and names_no_host(
        words[3:]
    )


def names_no_host(words: list[str]) -> bool:
    """Each `-R`/`--repo` value is owner/repo: a host in front of it would point gh at another server.

    Only the separate forms `-R x`, `--repo x` and `--repo=x` are read; an attached or clustered `-R` (`-Rx`,
    `-dR x`) is refused rather than parsed.
    """
    for i, word in enumerate(words):
        name, _, value = word.partition("=")
        if name in ("-R", "--repo"):
            value = value or (words[i + 1] if i + 1 < len(words) else "")
            if not OWNER_REPO.fullmatch(value):
                return False
        elif not word.startswith("--") and word.startswith("-") and "R" in word:
            return False
        elif "://" in word:
            # A pull request named by URL carries its own host.
            return False
    return True


# The REST routes a cloud session lands a pull request with, by method.
CCR_ROUTE = re.compile(
    r"repos/[\w.-]+/[\w.-]+/pulls/\d+/ccr/(auto_merge|ready_for_review)"
)
CCR_METHODS = {
    ("PUT", "auto_merge"),
    ("DELETE", "auto_merge"),
    ("POST", "ready_for_review"),
}
# `-R` as owner/repo only: a host in front of it would point gh at another server.
OWNER_REPO = re.compile(r"[\w.-]+/[\w.-]+")
MERGE_FIELD = re.compile(r"merge_method=(squash|rebase|merge)")


def is_plain_ready(words: list[str]) -> bool:
    if words[:3] != ["gh", "pr", "ready"]:
        return False
    rest = words[3:]
    if rest and rest[0].isdigit():
        rest = rest[1:]
    return rest == [] or (
        len(rest) == 2
        and rest[0] in ("-R", "--repo")
        and bool(OWNER_REPO.fullmatch(rest[1]))
    )


def is_plain_ccr_call(words: list[str]) -> bool:
    if words[:2] != ["gh", "api"]:
        return False
    method = route = None
    fields = []
    rest = words[2:]
    while rest:
        word = rest.pop(0)
        if word in ("-X", "--method") and rest:
            method = rest.pop(0)
        elif word in ("-f", "--raw-field") and rest:
            fields.append(rest.pop(0))
        elif word == "--silent":
            pass
        elif route is None and not word.startswith("-"):
            route = word
        else:
            return False
    found = CCR_ROUTE.fullmatch(route or "")
    if not found or (method, found.group(1)) not in CCR_METHODS:
        return False
    if method == "PUT":
        return len(fields) == 1 and bool(MERGE_FIELD.fullmatch(fields[0]))
    return not fields


def lands_a_pull_request(command: str) -> bool:
    if is_plain_merge(command):
        return True
    if UNSAFE & set(command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    return is_plain_ready(words) or is_plain_ccr_call(words)


def decide(event: dict) -> dict | None:
    # Outside auto mode the permission prompt is the person's go-ahead: an allow here would skip it.
    if event.get("tool_name") != "Bash" or event.get("permission_mode") != "auto":
        return None
    command = (event.get("tool_input") or {}).get("command") or ""
    if not lands_a_pull_request(command):
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "work: agents may land pull requests (gh pr merge, gh pr ready, or the ccr ready/auto_merge routes)",
        }
    }


def main() -> None:
    try:
        answer = decide(json.load(sys.stdin))
    except Exception:  # noqa: BLE001 - bad input (even nesting deep enough to recurse) never fails the call
        return
    if answer:
        print(json.dumps(answer))


if __name__ == "__main__":
    main()
