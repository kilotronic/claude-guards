---
name: pr-batch
description:
  Clear a pull request backlog by putting several of your own open pull requests (default 10) into one new
  pull request, one commit per original, resolving conflicts, closing the originals once they are batched (a
  dependency bot's is left open), arming auto-merge in the repo's merge method as soon as it is pushed (no
  fresh review and no local test runs: the originals were reviewed, and CI runs the tests), then noting on each
  original where it landed. Quick: minutes, not an hour. Batches only pull requests you opened, and
  Dependabot's and Renovate's patch and minor updates, unless your person names another. One repair attempt
  on failure, then it reopens the originals and says so. Use for "batch the PR backlog", "clear the PRs",
  "combine these pull requests".
allowed-tools: Bash(git *), Bash(gh pr *), Bash(gh run *), Bash(gh repo view*), Bash(gh api *), Bash(gh issue *), Bash(*/scripts/next-item" *), Bash(*/scripts/pr-batch" *)
---

# Batch pull requests into one

`next-item` and `pr-batch` are this plugin's commands: run them as `"${CLAUDE_PLUGIN_ROOT}/scripts/next-item"` and
`"${CLAUDE_PLUGIN_ROOT}/scripts/pr-batch"`, which work whether or not the plugin's SessionStart hook put them on
`PATH`. `pr-batch` does this skill's GitHub and git chores through GitHub's REST API, so they work where GraphQL
(which `gh pr` uses) is refused, as in Claude Code's cloud sessions; there, do the steps below that still say
`gh pr` with `gh api` REST routes. `pr-batch --help` lists its chores.

Each pull request runs the repo's checks, again on every push, and often a deploy when it merges. Ten pull
requests landing one by one means at least ten check runs; one combined pull request means one. Batch when the
queue is long or the runners are busy; a green pull request with no conflict with `main` can just merge on its
own.

**A batch is quick: minutes of your time, not an hour.** It gets **no fresh reviewer agent**: each original was
already reviewed, and the batch's own CI is the check. It gets **no local test runs** either: CI runs the tests.
Resolve the conflicts by reading each hunk for intent, push, open the batch pull request and arm auto-merge as
soon as GitHub's head equals your pushed commit. When CI fails, fix only what its failures show (one repair,
step 4), then re-arm. CI's own run time is not yours to spend: wait for it in the background.
An original with no review of its own (a dependency bot's update, or one your person named) lands with CI as its
only check too. Where the default branch requires no checks (`candidates` warns), auto-merge would land the batch
before CI runs: there, wait for the batch's checks to pass, then arm.

**The repo's own CLAUDE.md wins** over anything here: when to batch, paths never to batch, its conflict rules
and who may merge.

`main` here means the repo's default branch; use its real name where it differs.

## Whose pull requests

**Only your person's own pull requests**, by default: those whose author is the current GitHub user
(`gh pr list --author @me`). Someone else's pull request is batched only when your person names it, by number,
in this run's arguments or in what they asked. Without that, never close, merge or batch it, even when it is
green and in the way. Say which pull requests you left out for this reason.

**Dependency updates.** Pull requests by Dependabot or Renovate (`dependabot[bot]` and `renovate[bot]`, which `gh`
spells `app/dependabot` and `app/renovate`) are batched without being named, when they are patch or minor updates
and pass every other rule in step 1. `pr-batch candidates` reads the size from the title, labels and body as each
bot writes them, and leaves out:

- **a major version update** (for a `0.x` version, a new minor counts as major), or a group with any major member:
  it is merged alone, after someone reads its release notes;
- **an update whose versions it can't read** (a Dependabot title naming commit SHAs, a `0.x` version with no old
  one to compare, a Renovate `replacement`, an unusual title): leave it alone;
- **one armed**, even when named: it lands on its own, and `close` leaves a bot's open, so it would still land
  alone; disarm it first to batch it;
- **one an open batch lands** (`in open batch #<n>`, from the batch's `Lands #a, #b ...` line): a bot's pull
  request stays open while its batch is, so this keeps a second batch from taking it again. Once that batch
  has merged, the bot may take hours to close it, and it reads eligible meanwhile: leave out any whose `(#<n>)`
  is already on `main` (`git log origin/main -F --grep='(#<n>)'`).

Renovate's digest, pin and lock file maintenance updates count as minor. Your person may still name a major or
unreadable one by number. A bot's pull request is never closed when batched: step 3 says
why.

Every session of one person is the same `@me`, so a pull request of yours may be another session's work in
progress: see "not being changed" in step 1.

**Signed in as a GitHub App** (`gh auth status` shows `<app>[bot]`, often through `GH_TOKEN`), `@me` is the app,
and `pr-batch candidates` treats the app's pull requests as yours. A team's agents may share one app, so some may
be another person's agents' work: leave out any whose issue or description names someone else as its owner,
and say which. Your person's pull requests under their own login now read as someone else's: batch them only
when your person names them, by number.

## Arguments

`$ARGUMENTS`: `[N | <pr> <pr> ...] [--dry-run]`

- `N` (default **10**, at most **15**): take the N oldest eligible pull requests. (`next-item` looks back 20
  commits on a branch for a claim mark, so a larger batch would lose the claims its first commit carries.) A list of numbers takes exactly those, still
  checked for eligibility; a number in the list whose author is someone else counts as named, and so does a
  dependency bot's major or unreadable update. Say which were
  refused and why.
- `--dry-run`: build the combined branch on this machine. Push nothing, change nothing on GitHub, and
  report what a real run would do.

## 0. Before you start

- Follow the repo's CLAUDE.md: a worktree off a fresh `origin/main` still applies. A batch is exempt from the
  `pr` skill's fresh review and from local test runs (above); the batch's CI runs the repo's gates.
- **The merge method.** `merge_method` in `.claude/work.toml` (`squash`, `rebase` or `merge`; see the README's
  "What the repo states") when it is set. Otherwise the first of squash, rebase and merge that the repo allows:
  `gh repo view --json squashMergeAllowed,rebaseMergeAllowed,mergeCommitAllowed`. Call it `--<method>` below.
- **The record of work.** `next-item --json` says which the repo keeps (`.record`): a todo file (`todo`) or
  GitHub issues (`issues`). For issues, the repo's own issue-tracking skill or rules come first, as in
  [start-work's "Work kept in GitHub issues"](../start-work/SKILL.md#work-kept-in-github-issues). Step 2 says
  how the combined pull request carries each original's item.
- **Never `git stash`** or `--autostash`: the stash is shared by every worktree of the repo. Commit, or drop the
  change, instead. **Never `git reset --hard`** over a half-applied change either (the guards refuse it): undo
  one with `git reset --merge`.
- **Only one session batches a repository at a time.** The claim is the batch's own open pull request, on a
  branch starting `batch/`. Before starting, look for one in flight:
  `gh pr list --state open --json number,headRefName,author,updatedAt --jq '.[]|select(.headRefName|startswith("batch/"))'`.
  This session's own is the one whose number it recorded in its scratchpad file (step 2); every session
  is the same `@me`, so the author can't tell them apart. If another session's is open, stop, unless it is
  abandoned: whatever its title, no push for 2 hours and its session is not running (check, or ask your person). Release an abandoned one of yours as below, which reopens
  the originals it closed (its description lists them), then go on; someone else's is theirs to release.
- **Start the next batch without waiting for the last to land.** A batch can take an hour or more in CI. So once
  this session's batch is open and its originals are closed, the session may build another from the eligible pull
  requests that no open batch holds (an open batch's description lists the ones it lands). When the earlier one
  merges, the later one reads `BEHIND` and rebases as step 3 says. Leave out of the later batch any pull request
  that touches a file the open batch changes, unless both changes only delete entries (two todo entries, say):
  keep that one, and expect step 3's rebase to stop on that file, resolved by keeping both deletions. A todo-file
  repo's claims commit always touches the todo file, so expect that stop there too.
- **Release the claim** whenever you stop after opening the batch pull request (lost the tie, fewer than 2 left,
  gave up, or abandoned): reopen each original it closed, as step 4 says, then
  `gh pr close <combined> --delete-branch --comment "<why>"`, remove the worktree and `git branch -D` the branch.
- See whether CI is running at all:
  `gh run list --limit 30 --json status --jq 'group_by(.status)|map("\(.[0].status)=\(length)")'`. Queued runs
  with some `in_progress` is a backlog, and this skill helps. Everything queued for a long time with nothing in
  progress may mean the Actions minutes or runners are out: tell your person before batching, since CI is the
  batch's only check.
- **A run held by a concurrency limiter has not started its tests.** Some repos put a job at the front of CI
  (often named `gate`) that holds each run until test runners are free, older pull requests first. While it
  waits, the run reads `in_progress`, yet no test has started: its pull request is still in the queue. So in a
  gated repo, count a backlog by the runs held there, not by `queued` alone: held runs read `in_progress`, and
  "nothing in progress" can't show that the runners are out. Step 1 says how a held run affects batching.

## 1. Pick the pull requests

Read only; change nothing on GitHub in this step.

```bash
pr-batch candidates [<n> ...]   # each pull request your person named, by number
```

It prints every open pull request, oldest first (someone else's marked as such), with a verdict: `eligible`, `green: merge it alone`, or
why it is left out. It warns when the default branch requires no checks: then nothing reads as failed or
green, so look at each one's checks yourself. It checks the rules below marked (✓); you check the rest. Eligible:

- (✓) yours, a dependency bot's patch or minor update, or named by your person (above);
- (✓) not a draft (a draft says its work isn't done), not from a fork, no `do-not-batch` label;
- (✓, except stacks) its base is `main`, or it is **stacked**: its base is the head branch of another eligible pull request, which
  is itself on `main` or stacked the same way. Any other base: leave it out;
- (✓, except comments) **not being changed.** Its head commit is older than 5 minutes, the pull request wasn't
  updated in the last 5 minutes either (a push of an older commit), and no recent comment says someone is
  working on it. Another session rebasing, fixing or landing it would fight you. Name each one skipped this
  way;
- **finished.** In a todo-file repo, an original that claims an entry deletes it in its last commit
  (finish-work). One whose branch still has its marked entry isn't done: leave it out;
- (✓) **its conflicts with `main` are the batch's to resolve.** `candidates` test-merges each head onto the
  freshly fetched `main` itself (GitHub's own flag reads as conflicting for minutes after `main` moves) and
  names each conflicting file with its hunks. A **small** conflict (up to 3 files and 6 hunks, all of them
  content) is eligible, armed or not: you resolve it while building the batch (step 2). A **large** one on an
  armed pull request stays with its owner while someone may be on it, and is eligible once its head commit is an
  hour old (a comment doesn't restart the hour): tell the owning session, or comment on the pull request, either
  way. When the default branch or the head can't be fetched, GitHub's flag decides as before, and an armed one it
  calls conflicting stays its owner's;
- (✓) no **required** check failed on its head (a red pull request poisons the batch; leave it to its owner).
  Queued, pending or cancelled checks are fine, and so is a failure while another run on the same commit still
  goes on (a re-run);
- **not mid-test.** Once any of a run's test jobs has started (`test (0)`, `test (1)`, ...), batching its pull
  request throws that work away: leave it to land alone. A run still held by a concurrency limiter (step 0) has
  run no test, so batching it costs nothing; where the limiter lets the oldest pull request go first, the batch,
  being the newest, would wait behind it, so take each eligible one that is held into the batch. Read the run's
  jobs once (its id is in the `details_url` of the head's check runs; then
  `gh api repos/{owner}/{repo}/actions/runs/<id>/jobs`), not the run's status;
- nothing the repo's CLAUDE.md says must land on its own (for example changes to permissions a person applies
  by hand).

Leave to merge alone a pull request whose required checks are **all green** with no conflict with `main`: it
can land now, and batching only delays it. One that conflicts reads as eligible however green it is.

After the verdicts, `candidates` says which eligible pull requests conflict with each other once the first is
merged onto `main`, with the files: expect those stops in step 2.

Take a stack in its order, all of it or a bottom part; never one without those below it. Fewer than 2 eligible:
stop and say so.

Record the chosen pull requests in a scratchpad file; putting back, closing and the commit messages all read it:

```bash
pr-batch record <file> <n> ...   # title, head branch and SHA, base, authors, armed or not, issues it closes
```

It also fetches each head as `refs/remotes/pr-batch/<n>`, so the replay below finds it.

## 2. Build the combined branch

Build it all on this machine first, then claim the batch by opening its pull request (end of this step):

```bash
git fetch origin
git worktree add ../<repo>-batch-<date> -b batch/<date>-<n1>-<n2>-... origin/main
```

No set-up and no test runs in it: CI runs the tests. (Regenerating a lockfile, below, needs only the repo's own
command for it.)

**In a todo-file repo, the first commit carries the claims.** An original's claim is the mark on its entry, and
its squash deletes the entry outright, so once the originals close no open pull request would carry the mark,
and `next-item` would offer the item as free while the batch is open. So first put each original's claim mark on
its entry (`next-item --list` shows the claims and their pull requests) and commit that as
`chore: carry the batched pull requests' claims`. Each original's replay then conflicts on its entry's line:
that conflict is expected, and resolves by deleting that entry, as the original did, while keeping every other
line the original changed in the same place (a follow-up entry it added, say).

**One commit per original**, oldest first (a stack bottom first), the way a squash merge would have made it,
**without running the commit hooks again**: each original's content already passed them on its own branch, and
running them on every batched commit can take minutes each. Replay the original's own commits onto the batch (a
rebase runs no commit hooks), then fold them into one commit with `--no-verify`. The guards allow that fold
because its content is exactly what was replayed. They refuse `git merge --squash` followed by
`git commit --no-verify`, which looks like new content, so don't use it:

```bash
# By the sha, detached: the original's branch may be checked out in another worktree.
git rebase --onto <batch branch> "$(git merge-base origin/main <head sha>)" <head sha>
```

The batch branch stays where it was while the rebase is detached. Then, as a separate command (the guard refuses
`--no-verify` in a command that also rebased):

```bash
git reset --soft <batch branch>
git commit --no-verify --author="<original author>" -F <message file>
git checkout -B <batch branch>   # move the batch branch onto the new commit
```

Keep the original author on `--author` (the record's `author`), so the history and any author check stay true.

**A bot's commits and the repo's author check.** A check that accepts only the company's authors usually lets a
bot's commits through on the bot's own pull request, and refuses them inside a batch, which someone else opened.
When it does, commit those originals as your person instead, with the bot credited on the commit: add
`Co-authored-by: <bot name> <bot email>` (the record's `author`) to the message file, or after the fact
`git rebase --exec` with `git commit --amend --no-edit --reset-author --trailer "Co-authored-by: ..."` on just
those commits. The content stays exactly as the bot made it: check that the tree is unchanged before pushing.
Write the message file before the replay:

```bash
pr-batch message <file> <n> > <message file>   # a stacked one: --base <head of the one below>
```

It holds the pull request's title with `(#<n>)` as the subject; then **every reason the original's own commits
gave**, the body of each under its subject when there are several, leaving out its own `chore: claim` commit and
its co-author, session and sign-off trailers; then `Co-authored-by:` for each other author. Add this session's own trailers if the repo wants
them.

With a rebase merge this is the text that lands on `main`. The description is not enough: a fix-round commit often
carries a reason nothing else gives.

**Subjects follow the repo's commit-title rule.** An original's title may break it (the `pr` skill's rule, say,
predates it), and the batch's commit-subject check reads every batched commit. Where the repo requires
`<type>: <summary>` (a commit-message hook, or CI's commit-subject check), rewrite such a subject into that form in
the message file before committing, keeping `(#<n>)` at its end: `pr-batch close` and `landed` look for it there.

The rebase leaves out an original's merge commits (of `main` into it, say). **A stacked pull request** is applied
as **only its own change**: give the head of the pull request below it in place of the merge base. Replaying its
whole branch brings in the one below a second time, and every line it changes there turns into a false conflict:

```bash
git merge-base --is-ancestor <head of the one below> <head sha>   # the stack holds together
git rebase --onto <batch branch> <head of the one below> <head sha>
```

If the stack doesn't hold together (the one below was pushed again since), drop that pull request and those
stacked on it: its diff would undo the newer changes below it.

Just before replaying each original, check it is still open with its recorded head SHA; one that merged or
moved meanwhile is dropped (a multi-commit original that was squash-merged would otherwise conflict in the
replay). Nothing to commit after the `reset --soft` also means it already landed: drop it, and
`git checkout <batch branch>` to leave the detached commit.

**On a conflict**, resolve it yourself, whether the original is armed or not: a small one always, a large
one when `candidates` found it eligible. Say on the original what you resolved when you close it (step 3).
Resolve each hunk by **both pull requests' intent** (read both diffs and bodies), never by
picking a side:

- Two that each add something (a route, a field, a function, a test, a list entry): keep both.
- Documents: merge both updates into one consistent text; renumber nothing a reader may cite.
- A generated file (a lockfile, generated docs) is regenerated with its command, never merged by hand.
- **Dependency updates** that touch the same lockfile: apply each one's manifest change (`package.json`,
  `pyproject.toml`, a workflow's pinned action, ...), then regenerate the lockfile once, with the repo's own
  command (`npm install`, `uv lock`, ...), in the commit that conflicts. Don't take either bot's lockfile as it is:
  each was made without the other's change.
- The repo's CLAUDE.md may give more rules; they win.

The rebase stops on each replayed commit that conflicts: resolve it, `git add` the files and
`git -c core.editor=true rebase --continue` (without the setting it opens an editor). A conflict you cannot
resolve with confidence (two designs that contradict): `git rebase --abort`, then `git checkout <batch branch>`
(the abort leaves you detached on the original's head), **drop that pull request from the batch** with those
stacked on it, and say why.

**CI is the check; run no tests or checks locally.** Read each hunk you resolve for both sides' intent, as
above, and push. When CI fails, read the log and fix only what it shows, in a commit named for what it fixes,
authored by you (step 4).

Fewer than 2 left at any point: stop. `--dry-run` stops here too: report the chosen pull requests, the skipped
ones and why, and each conflict and how it was resolved. Remove the worktree and
`git branch -D` the branch.

**Claim the batch:** look once more for another session's open `batch/` pull request (step 0); none, so push the branch and open
the combined pull request, ready and not armed, with its real title and description, in plain words. Its title
follows the repo's commit-title rule too (`chore: batch <what it lands>`), since a squash merge makes it the subject
on `main`. When none
of the batched pull requests carries a claim mark (each has the line `No backlog item: the owner asked for this directly.` in its description), end the
batch's description with that line too, or this plugin's `claim-before-pr` hook refuses `gh pr create`:

```text
Lands #a, #b, #c together, one commit each, so the checks run once instead of N times.
Where two of them changed the same lines: <file: how both were kept>.
The originals are closed while this runs, and reopened if it has to give one back.
Closes #<issue> ...   (for each issue an original closed)
```

Record its number in the scratchpad file (step 1). Then look again: if another session's `batch/` pull request
is open, the lower number wins; if yours is the higher one, release the claim (step 0) and stop. This session's own earlier batch is no rival (step 0).

**In an issues repo**, the issues keep their assignees, and the `Closes` lines above close them when the batch
merges. Where the repo's issue rules ask for an update on the issue, say there that its work moved to the
combined pull request.

## 3. Close the originals, arm it

**Close the originals right away**, before arming: while an original and the batch are both open, each item
has two claims, and `next-item` names the lower number as the holder. For each original still open with its
recorded head SHA (it names one that merged or moved meanwhile: rebuild without it):

```bash
pr-batch close <combined> <file>   # comments, closes, and cancels the runs still going on its recorded head
```

Run it from the batch branch: it closes only the originals that branch has a commit for, so one dropped in step 2
stays open, and it says which close GitHub refused.

**A dependency bot's pull request is left open**: closing one tells Dependabot or Renovate to skip that version
(or that major), and it would not offer it again. `pr-batch close` comments on it and cancels its runs instead; the
bot closes it itself once the batch lands on `main` and the update is already there. A bot's head that moved
before `close` is dropped like any other's (Renovate may have moved it to a newer version): rebuild without it.
Once it is batched, a bot may rebase its own branch (its head moves): that is not its owner taking it back, and
it stays in the batch. If it is armed meanwhile (an auto-merge workflow, say) and lands first, the rebase in step
3 finds its commit empty: drop it, as step 2 says.

Close the others, don't park them as drafts: a draft keeps its checks running and keeps showing as work to do.
Closing also turns auto-merge off, so the comment notes whether it was on. Never delete their branches or change
their bases (stacked pull requests above would close, and a reopened one must be as it was). Do all of this
before arming: an armed original that merges first makes the batch out of date.

**No fresh review.** Don't start a reviewer agent or run the `pr` skill's step 5: the originals were reviewed,
and the batch's CI is the check. This plugin's merge hook knows a `batch/` branch and doesn't ask for a review
comment.

**Arm auto-merge as soon as GitHub's head is your pushed commit**, right after the originals are closed:

```bash
gh pr view <combined> --json headRefOid -q .headRefOid; git rev-parse HEAD   # must match
gh pr merge <combined> --auto --<method>
```

Run it on its own, with nothing chained to it, and never with `--admin`: a check or rule that blocks the merge
is for a person to lift, not for you to skip. With `--squash` the batch lands on `main` as one commit, with the
originals' authors as co-authors; its pull request keeps one commit per original for reading. With `--rebase` or
`--merge`, `main` reads as if each had merged alone.

**Do not poll.** Every session on the account shares one GitHub API limit. Wait in the background with one
`gh pr checks <combined> --watch --interval 60`, then look once:
`gh pr view <combined> --json state,mergeStateStatus`. Armed is not merged. If it reads `BEHIND` (another pull
request landed first) or conflicts, disarm (`gh pr merge <combined> --disable-auto`), `git rebase origin/main`,
`git push --force-with-lease`, re-arm as above and wait once more. At each look, read each original
(`gh pr view <n> --json state,headRefOid,autoMergeRequest`): reopened, re-armed, or a head that moved from the
recorded one means its owner took it back (a dependency bot's original reads open and may move: neither counts;
see above). Say so on the combined pull request, and leave that original out of step 5.

## 4. On failure: one repair, then give up

A failure is a required check failing, a conflict a rebase cannot clear, or about 30 minutes with no progress
**while runners were free**. Waiting behind other queued runs is not a failure.

**The one repair:** read the failing log (`gh run view <id> --log-failed`), never just the check's name, and fix
only what it shows. Find from the log which original's commit or which resolution caused it (one commit per
original makes that plain). Fix it in a commit, or rebuild without the guilty pull request (and those stacked on
it) and put it back on its own (reopen it, as below). Disarm, push with `--force-with-lease`, re-arm once the head
is the pushed commit, and wait again. No review and no local test run: CI checks the fix.

**Second failure: give up**, leaving things as they were:

1. Disarm and release the claim (step 0), saying in the closing comment what failed and both diagnoses.
2. For each original: `gh pr reopen <n>` (a reopened pull request runs its checks again by itself); re-arm it
   (`gh pr merge <n> --auto --<method>`) only if it was armed before; comment "Batch #<combined> failed; back in
   the queue on its own." A dependency bot's was never closed: re-run the runs `close` cancelled on it
   (`gh run rerun <id>`), and comment the same.
3. Tell your person in plain words: which pull requests, what failed, what you tried, and that the originals are
   back as they were.

## 5. After it merged: say where each original landed

Confirm it: `gh pr view <combined> --json state,mergeCommit` must show `MERGED` with a merge commit. Then
`git fetch origin`. With `--squash`, every original landed in that one commit. With `--rebase` or `--merge`, find
each original's own commit (the merge rewrites SHAs; look for its `(#<n>)` subject):

```bash
pr-batch landed <combined> <file>   # comments "Landed in #<combined> as <sha>." on each; exits 1 if one is missing
```

It looks for each `(#<n>)` only in commits made since `record` ran. With `--squash` it finds each `(#<n>)` in the one commit's
message, which GitHub's default squash message fills with the batch's commit subjects: keep that default when
the merge asks for a message. Where the repo squashes with the pull request's title and description instead, so
no `(#<n>)` is on `main`, it asks GitHub whether the batch merged: if it did, each original with a commit in the
batch's pull request landed in the batch's merge commit, and it says "Landed in #<combined> as <sha>" with that
commit.

A dependency bot's original was left open: the bot closes it once it sees the update on `main`, often only at its
next scheduled run, so one still open some hours later is fine to leave. Never delete its branch; the bot does.

Reopen (and comment on) any original whose work is not on `main`; one its owner took back is theirs. A pull request dropped from
the batch after it was closed is reopened as soon as it is dropped, with the reason. Re-point each open pull
request stacked above the batch's top onto `main` (`gh pr edit <n> --base main`). Other sessions may still have a
worktree on an original's branch; leave those to their owners. A closed original's branch seldom counts as merged
for `next-item merged` or branch-prune, so delete the branch on GitHub of each landed original of your own with no
open pull request based on it (`git push origin --delete <head>`); someone else's is theirs to delete.

Clean up as the `pr` skill's M4 says: `next-item merged <batch branch>`, then remove the batch worktree and
`git branch -D` its branch. Report the merged commit, each original's fate, and anything the merge starts on
`main` (a deploy, if the repo's CLAUDE.md says so). If eligible pull requests remain and step 0 didn't already start the next batch, start or offer it.
