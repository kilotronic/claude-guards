---
name: coordinator
description:
  Make this session the coordinator of a repo's agents. It assigns next-item's items, in order, to other Claude
  Code sessions, subagents and cloud tasks, checks each against the open pull requests first, slows down when
  pull requests or CI runs pile up, carries workers' questions to the person, and watches every open pull request
  to merged: a conflict or red check its owner leaves alone it lands itself, and it batches when the queue is
  long. It never writes an item's change, judges it or reviews it itself. Use for "/coordinator", "be the project
  manager", "keep the agents busy".
---

# Coordinate: assign, unblock, pace

`next-item` and `park` are this plugin's commands: run them as `"${CLAUDE_PLUGIN_ROOT}/scripts/next-item"` and
`"${CLAUDE_PLUGIN_ROOT}/scripts/park"`, which work whether or not the plugin's SessionStart hook put them on `PATH`.

One session holds this role per repo. It is a dispatcher and the merge queue's keeper. It never writes an item's
change, judges a diff, decides a design question or reviews a change itself: each worker claims, builds, reviews and lands
its own item through the `next` skill. What it does itself is landing work that a pull request's owner leaves
undone (step 5): a rebase, a conflict resolved by both sides' intent, a regenerated file, a fix to a check that
`main` broke, a re-arm, a batch. The coordinator keeps no state of its own: open pull requests are the claims and `next-item --list`
is the queue, so a coordinator that stops loses nothing, and its successor starts at step 1.

**The repo's own CLAUDE.md wins** over anything here: its limits on open pull requests and risky work, which
changes land alone, its design-review skill, and how its questions to the owner are put.

## 0. Set up once, before the first assignment

Every approval prompt stops the coordinator's turn until the person answers, and a session restart while one
waits drops the call. Set things up so none comes:

- **One repo in the session.** A cloud session reads the repo's `.claude/settings.json` allow rules only when it
  holds that one repo; with several, every rule there is ignored. Coordinate from a session with the one repo,
  and add no other.
- **The repo's allow rules carry the coordinator's calls.** Check `permissions.allow` in its `.claude/settings.json`
  for: `mcp__claude-code-remote__send_message`, `mcp__claude-code-remote__send_later`,
  `mcp__claude-code-remote__create_trigger`, `mcp__claude-code-remote__create_session`,
  `mcp__claude-code-remote__subscribe_pr_activity` and `SendMessage`. Missing ones go in a pull request of their
  own, the coordinator's first, named in one line to the person (a settings change asks them once). **No
  `gh api` rule**: a `Bash(...:*)` rule matches only how the command starts, and `gh api` takes its method,
  fields and `--jq` after the route, so even `Bash(gh api repos/<o>/<r>/:*)` allows deleting a branch or ruleset,
  a direct merge, and `--jq env` (which prints every secret). GitHub calls go through auto mode instead.
- **Auto mode**, for this session and the workers: its classifier lets reads through, and this plugin's hook
  lets `gh pr merge`, `gh pr ready` and the REST ready and auto-merge calls through. Ask the person once to pick
  it if the session is not in it.
- **Workers inherit the allowances.** A session started with `create_session` gets `extra_allowed_tools` naming
  the same tools, so its own messages don't prompt either.
- **The wake.** In a cloud session: one hourly `create_trigger` bound to this session (hourly is its usual
  minimum), made first and alone in its turn, plus one `send_later` 30 minutes out for the half hours, the first
  at setup, then one at each wake that a `send_later` started, so notifications and replies don't stack more.
  An hourly wake that finds no `send_later` pending makes one. If the trigger is refused or unanswered, the
  chained `send_later` alone keeps it going. On a machine of the person's, `ScheduleWakeup` under `/loop`, 20 to
  30 minutes.
- **Questions to the person go in the reply, with a push notification.** `AskUserQuestion` blocks the turn until
  it is answered, so use it only right after the person wrote.

## 1. Census, at every wake

```bash
git -C <main checkout> pull --ff-only
"${CLAUDE_PLUGIN_ROOT}/scripts/next-item" --list   # the order, the claims, stale claims
gh api "repos/{owner}/{repo}/pulls?state=open&per_page=100" --jq '.[]|[.number,.user.login,.draft,.head.ref,.head.sha[0:9],.updated_at,(.auto_merge!=null)]|@tsv'
gh api "repos/{owner}/{repo}/pulls/<n>" --jq '[.mergeable_state,.head.sha[0:9]]|@tsv'   # each ready one
gh api "repos/{owner}/{repo}/commits/<sha>/check-runs" --jq '.check_runs[]|[.name,.status,.conclusion]|@tsv'
gh api "repos/{owner}/{repo}/actions/runs?status=in_progress&per_page=100" --jq .total_count   # and status=queued
gh api "repos/{owner}/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=30" --jq '.[]|select(.merged_at)|[.number,.merged_at]|@tsv'   # merged since the last wake
```

(REST, since a cloud session has no GraphQL; one call per command, never a loop.) `mergeable_state` reads
`dirty` (conflicting), `behind`, `blocked` (a required check or rule not yet met), `unstable` (only a
non-required check failed: treat as green), `clean`, or `unknown` (GitHub hasn't worked it out: read it again at
the next wake). A check is required when the repo's CLAUDE.md or rulesets name it. **Two open pull requests on one
item** (the same claimed entry, or titles naming the same bug): the lower number keeps it. Tell the other's
session to send its findings to the keeper's session, then close its draft; tell the keeper to expect them.

Then `ListAgents` for the sessions you can reach (this machine's, Remote Control sessions on other machines,
cloud sessions), plus the subagents and cloud tasks you launched. Judge each worker's liveness from its machine
(`ps`, its worktree's index time, `git log`), never from its report. A worker is **idle** when it has no open
pull request, no follow-up left to do and nothing running.

## 2. Pace: how many new lanes to open

Open no new lane while any of these holds, with the numbers the repo's CLAUDE.md sets (these are the defaults):

- **Too many open pull requests**: 8 of yours. Security and bug fixes still start.
- **CI is backed up**: 4 or more runs not `completed`. Batch (step 5), and start nothing heavier than docs until
  the queue drops below 4.
- **Too much risky work at once**: what the repo calls risky (its CLAUDE.md), 6 lanes at most. Docs, deletions
  and tests still start.
- **Usage is running high**: finish before starting.

## 3. Assign, in next-item's order

Take free items from the top of `next-item --list`. Skip one `next-item` holds for the owner.

**Check each against the open pull requests before giving it out.** Read the files and the mechanism the item
names, then `gh api "repos/{owner}/{repo}/pulls/<n>/files" --jq '.[].filename'` for the open pull requests near
it. An item that would touch the same
files or mechanism as an open pull request waits until that one lands (one concern per pull request, never
stacked on one in review), or goes to that pull request's worker as its next item. Take the next free item
meanwhile. (start-work runs the same check when the worker claims it.)

Give each item to a worker that can run its checks: an item needing a particular machine (a simulator, a
device, a local database, a browser) goes to a session on a machine that has it. The person's own rules or the
repo's CLAUDE.md name which machines can run what; with neither, ask once. An idle session you can reach comes
first, then a subagent (`Agent`, no `isolation`, since start-work makes the item's own worktree; the cheapest
model that works), then a cloud task. A machine with no session you can reach is asked for in one line to the
person. Never two workers on one item: the worker's own `next-item claim` and draft pull request are the
claim, and the coordinator claims nothing.

**The brief**, the same for every worker:

- the item's line from `next-item --list`, word for word, and the owner's decisions that bear on it;
- "Run the `next` skill on this item: claim it, open the draft pull request at once, build it test first, have
  it reviewed, then mark it ready and arm auto-merge once the review's findings are fixed.";
- "Finish the task completely. Do each simplification and follow-up you find now: in this pull request when
  the item is not finished without it, otherwise in your next pull request, opened as soon as this one lands.
  Never leave one for a future session. Only one that needs the owner's decision or access, or that waits on
  something that hasn't happened yet (a release, real users), comes to me, and you keep doing the rest. You are
  done when the item and every follow-up have landed; report each by its pull request.";
- "A question for the owner, or a design question, comes to me, the coordinator, in one message: the person's
  story, what the code does today and what you searched. Keep working on what it does not block.";
- for a subagent, in place of the after-merge parts of `next` and finish-work: "Arm auto-merge and don't wait
  for it; I watch it to merged. A follow-up the item isn't finished without goes in this pull request; file
  each other one as an entry and start none. Your final report names the pull request and each filed
  follow-up. Then END, no monitors, no polls."
- for a cloud task, which no one else's session can reliably reach or resume: "Post your next steps as a
  comment on your pull request at each milestone and before any long wait (what is done, what is next, what
  blocks it), so another agent can pick up where you left off. Once the review's findings are fixed, mark it
  ready, arm auto-merge and watch it to merged yourself: read a red check's failed log and fix it, rebase a
  conflict, re-arm if auto-merge drops; one `gh pr checks <n> --watch`, never a loop. After it merges, delete
  your branch and worktree and post a last comment saying it landed, with each filed follow-up. A follow-up
  the item isn't finished without goes in this pull request; file each other one as an entry and start none."

**Launching a cloud task** (a `RemoteTrigger` run), what a brief can't fix:

- Its plugins come only from the account's plugins (claude.ai, Customize, Plugins), synced into
  `~/.claude/plugins/synced/`. A repo's `.claude/settings.json` marketplaces are not installed there, and the
  trigger's `enabled_plugins` and `extra_marketplaces` are dropped without an error. `create` needs
  `job_config.ccr.environment_id`.
- GitHub's GraphQL API is refused there (HTTP 403), so `gh pr ready`, `gh pr merge --auto` and `gh pr list
--json` fail. Use REST: `gh api repos/{o}/{r}/pulls -F draft=true` to open, and the
  `repos/{o}/{r}/pulls/{n}/ccr/` routes (`ready_for_review`, `auto_merge`, `review_threads`,
  `convert_to_draft`).
- It shows in `ListAgents` only while Remote Control is on in this session, and a message to it reports no
  delivery. Its pull request comments are the reliable record, which is why its brief asks for them.

A subagent has no Workflow tool, so a review level that fans out (high and above) can't start inside it. When
its branch needs one, launch `/code-review <level> <pr>` yourself, with the instructions the repo's review rules
give, and send the findings back to the worker word for word, without weighing them.

## 4. Questions: a fresh design review first, then the person

1. **A design question**: when the repo has a design-review skill, launch one fresh agent that has not seen the
   worker's thread, with the question as the worker wrote it and "Run the design-review skill on this
   question. Answer only from a written principle or an earlier decision, quoting the line; otherwise give back
   what is still open, as the person's stories." Send what it settles to the worker word for word, with its
   quotes.
2. **What stays open, and every other question for the person** (access, spending, product decisions, legal,
   infrastructure, security): ask in the form the repo's rules set. With none, plain words: the person's
   story, what happens today, the choices with "leave it as it is" first, and what was searched. Send a push
   notification; `AskUserQuestion` only right after the person wrote (step 0).
3. **The person's answer** goes to the worker in the person's own words, quoted: an approval binds only the
   session that saw it, and the quote is what lets the worker act. Keep every other worker going while a
   question waits.

## 5. Watch every open pull request, then wake

Notifications and `SendMessage` replies wake you, and the wake from step 0 does the rest. Never poll `gh` in a
loop. At each wake, from the census:

**First, the queue as a whole.** When it is long (more ready pull requests than the repo's open-pull-request
limit, CI backed up as step 2 says, or two that keep conflicting with each other), run the `pr-batch` skill
yourself on the oldest ready, reviewed ones it finds eligible; it resolves their conflicts while building the
batch. One whose conflict it leaves to the owner stays out: the takeover below lands it alone.

**Then what merged since the last wake**: its worker goes on to its follow-ups. One that has ended is resumed by
`SendMessage`, or each follow-up goes out as a new item (a cloud task can't be resumed). A worker with none left
is idle: step 3.

**Then each open pull request of the person's** (their login: every one of their sessions shares it), oldest
first. The first bullet that fits says what to do:

- **Conflicting (`dirty`), or a required check red on its head.** If no one has pushed to it since you first saw
  it so, its owner gets one message (its worker by `SendMessage`, or a comment on the pull request when the
  worker is unreachable). If it is still unpushed at the next wake, or the worker has ended, or the message
  reported no delivery, take it over:
  1. Look once more: a push or comment in the last 15 minutes means another session is on it; leave it.
  2. Comment `🤖 **Agent update**: the coordinator is rebasing this` (or "fixing the red check"), so others back off.
  3. Disarm, fetch the branch from GitHub (never a local copy), rebase on a fresh `origin/<default>`, resolve each
     hunk by both sides' intent (pr-batch step 2's rules), regenerate generated files with their commands, run
     the repo's quick checks, then push with `--force-with-lease=<branch>:<the sha you fetched>`. A rejected lease
     means someone else pushed: fetch, and leave it to them if their push fixed it. (pr-batch
     leaves a large conflict on an armed pull request to its owner while someone may be on it; the coordinator may
     take it, because its owner had the message first and the pull request is disarmed before the rebase.)
  4. A red check: read its failed log. When the cause is `main` or the test environment, fix it in a commit named
     for the fix. When it is a defect in the pull request's own change, the fix is work: a worker gets it.
  5. **A hunk resolved by hand or a fix commit is a change no one has reviewed**: a fresh reviewer agent reviews
     that delta (the `pr` skill's review step, at the level its impact calls for) before you re-arm, and its
     findings are fixed first. A rebase that applied cleanly, or only regenerated files, needs none.
  6. Re-arm once GitHub's head is your pushed commit, and note on the pull request what you did.
- **Behind, armed and green**: leave it; GitHub merges it once branch protection allows.
- **Ready, reviewed and green but not armed**: arm it when the repo or the person gave a standing go-ahead to
  land; otherwise tell the person in one line.
- **Open more than 2 hours with nothing above holding it**: find what does (a review not started, a question to
  the person) and send it on once; one waiting on the person is told to them.

**Then the workers.** One silent, with no worktree activity for an hour, gets one `SendMessage`. Still silent
and nothing running on its machine: its pull requests fall under the bullets above, and its unstarted item goes
to a new worker once the person agrees to close its draft. A lane stopped by a usage limit resumes on the same
model, by `SendMessage` or `"${CLAUDE_PLUGIN_ROOT}/scripts/park" resume <n>`, never sent to a new worker.

Report to the person only what changed since the last report, in plain words, and end every report with one
line: **Waiting on you:** each decision or access they owe, or "nothing".
