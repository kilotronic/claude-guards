# claude-guards

Two [Claude Code](https://code.claude.com) plugins for agents working in a repository, often several at once:

- **guards**: hooks that stop risky git, GitHub and shell commands before an agent runs them. Each refusal says
  why and what to do instead, so the agent can fix its own command and carry on.
- **work**: working rules for agents, loaded at session start ([`RULES.md`](plugins/work/RULES.md)); the
  `next-item` command, which answers "what should I work on next?" from what the repo states in writing; the skills that claim an item, build it and land it (`pr` opens the pull request and has a fresh
  agent review it, and `pr-batch` lands several of your own, and Dependabot's and Renovate's patch and minor updates, as one); `coordinator`, which makes one session assign the work to
  other agents and keep their pull requests landing; `add-knowledge`; hooks
  around merging; a hook that refuses a pull request with code and no claim; a hook that puts `next-item`, `park` and `pr-batch` on the Bash tool's `PATH`; and a hook that offers to share what Claude saves to memory. See [The work plugin](#the-work-plugin).

The guards were written for several agents working in one repository at once, each in its own git worktree.
They suit a single agent too. Note that a plain clone is its own main checkout, so the main-checkout guards
apply to it: work in a worktree (`git worktree add ../feature -b feature origin/main`), or opt the repo out
as described below.

## Install

```text
/plugin marketplace add kilotronic/claude-guards
/plugin install guards@claude-guards
/plugin install work@claude-guards
```

Restart Claude Code after installing. Both plugins need `python3` (3.9 or later) and `git` on `PATH`. They use
no other packages; `work` also uses `gh` to open pull requests.

## What each guard does

Each guard has a rule id. It appears in its refusal as `[guards:<id>]`, and you use the id to turn the rule
off for a repo (see below). A plugin that bundles a copy of `guardlib.py` for hooks of its own gets labels
with its own name from its `plugin.json`.

| Hook                        | Rule id                    | Refuses                                                                                                                                                                                                                                                                       |
| --------------------------- | -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `guard-shared-stash.py`     | `no-stash`                 | `git stash`. A repo has one stash, so agents working in parallel take each other's work.                                                                                                                                                                                      |
| `guard-hard-reset.py`       | `no-commit-on-main`        | `git reset --hard` on `main`/`master`, or over uncommitted changes, unless a `git commit -a` (or `git add -A` then a commit) joined to it by `&&` earlier on the line saves them.                                                                                             |
| `guard-no-verify.py`        | `no-commit-on-main`        | `git commit --no-verify` with new content. Rewording or squashing commits that already passed the hooks is allowed.                                                                                                                                                           |
| `guard-commit-on-main.py`   | `no-commit-on-main`        | `git commit` in a worktree that is on `main`/`master`.                                                                                                                                                                                                                        |
| `block-main-edits.py`       | `main-checkout`            | Edit, Write, MultiEdit and NotebookEdit on files in the session's repo, in its main checkout, while it is on `main`/`master`.                                                                                                                                                 |
| `guard-branch-switch.py`    | `main-checkout`            | `git switch`, `git checkout <branch>` and `gh pr checkout` in a repo's main checkout. Going back to `main` and restoring files are allowed, and linked worktrees are not checked.                                                                                             |
| `guard-admin-merge.py`      | `no-admin-merge`           | `gh pr merge --admin`, which merges past branch protection. Plain and `--auto` merges are allowed.                                                                                                                                                                            |
| `guard-github-polling.py`   | `no-github-polling`        | `gh run watch` and `gh pr checks --watch` without `--interval 60` or more, shell loops that call `gh` again and again, and `watch gh ...`. Covers both the Bash and Monitor tools.                                                                                            |
| `guard-secret-print.py`     | `no-secret-print`          | Printing secrets into the transcript: reading `.env` files, `op read`, `gh auth token` or `security ... -w` with output to the terminal, bare `env`/`printenv`/`set`/`export`/`declare -p`, and echoing `*_TOKEN`, `*_KEY` and similar variables. Covers Bash, Read and Grep. |
| `guard-zsh-special-vars.py` | `no-zsh-special-vars`      | Setting `path`, `status`, `UID` or `GID`. In zsh, `path` is tied to `PATH`, and the others are read-only or change the user.                                                                                                                                                  |
| `guard-ours-theirs.py`      | `no-wholesale-ours-theirs` | `git checkout --ours/--theirs`, `-X ours/theirs` and `-s ours`. Each of these takes one side of every conflict at once. One side of a conflicted binary file, which has no hunks, is allowed.                                                                                 |

The guards read a command the way a shell would, closely enough to tell a command that runs from one that is
only quoted, for example in a commit message or a heredoc. They follow `cd`, `git -C`, `bash -c`, `$(...)`
and pipes. Each guard is meant to catch the mistakes agents actually make. None of them is a security
boundary: a determined agent, or a person, can get around any of them.

**A guard that fails never blocks.** If a hook hits an error or can't read its input, it lets the command
through.

**One process per Bash call.** On a Bash call the guards run one after another in one process,
`bash-guards.py`, in a fixed order (its `GUARDS` list), so a call starts one interpreter, not ten. Each guard is still
its own file and runs alone too (an event on stdin). Its refusal reads as it would alone; when several refuse,
the agent gets every refusal, a blank line apart. A guard that fails lets the command through for itself only:
the others still run, and a crash shows as a hook error when none refuses. The polling guard on Monitor, the secret guard on Read and Grep, and the edit guard keep
entries of their own. See [the design note](docs/design/2026-11-26-bash-guard-dispatcher.md).

## Turning a rule off for a repo

Some repos really do work on `main`, a dotfiles repo for example. You can turn a rule off for one repo, or
for a group of repos, in an overrides file:

```json
{
  "my-org/dotfiles": {
    "no-commit-on-main": { "reason": "this repo is worked on its main branch" },
    "main-checkout": { "reason": "this repo is worked on its main branch" }
  },
  "my-org/*": {
    "no-zsh-special-vars": { "reason": "our agents run bash, not zsh" }
  }
}
```

- The key is the `owner/name` that the repo's `origin` remote points to, in lower case. Any host counts, so an
  SSH alias such as `git@github-work:my-org/dotfiles.git` works. When a repo has no entry of its own, the
  first pattern that matches it (`*`, `?`, `[...]`) applies.
- An override counts only when it has a non-empty `reason`.
- The setting that applies is that of the repo the command acts in (after any `cd` or `git -C`), not the repo
  where the session started.
- `no-secret-print`, `no-admin-merge` and `no-github-polling` are never turned off: their guards ignore
  overrides. To stop overrides turning other rules off, list their ids under `"_locked": ["rule-id", ...]` in
  the same file.
- One id can cover several guards: `no-commit-on-main` turns off the hard-reset, `--no-verify` and
  commit-on-main guards together, and `main-checkout` the edit and branch-switch guards. The stash guard
  has had its own id, `no-stash`, since guards 1.1.1; `no-commit-on-main` off still turns it off too, unless
  `no-stash` is locked.
- A `.main-edit-ok` file at a repo's root also lets that repo edit, switch branches and commit in its main
  checkout (`block-main-edits.py`, `guard-branch-switch.py` and `guard-commit-on-main.py`).
- The work plugin's `claim-before-pr` (its refusal reads `[work:claim-before-pr]`; see [The hooks](#the-hooks))
  is turned off the same way, in the same file. The work plugin bundles a copy of `guardlib.py` to read it, so
  for that rule "the plugin's root" below is the work plugin's.

The guards read the first of these files that is set:

1. `overrides.json` at the plugin's root. A plugin that bundles these hooks can ship its own file there.
2. The file named by `$CLAUDE_GUARDS_OVERRIDES`.
3. `~/.config/claude-guards/overrides.json`.

Only the first that is set is read: when `$CLAUDE_GUARDS_OVERRIDES` names a file that doesn't exist, the
file in `~/.config` is not read either. If no file is found, or the one found can't be read, every rule
stays on.

## The work plugin

**Working rules.** A SessionStart hook prints [`plugins/work/RULES.md`](plugins/work/RULES.md) into every session,
including after a compaction: how to communicate, change code, review, branch and delegate. A repository's own
CLAUDE.md or AGENTS.md takes precedence. To give everyone who works in a repository these rules, including cloud
sessions, enable the plugin in the repository's `.claude/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "claude-guards": {
      "source": { "source": "github", "repo": "kilotronic/claude-guards" }
    }
  },
  "enabledPlugins": { "guards@claude-guards": true, "work@claude-guards": true }
}
```

`next-item` reads the repo's working copy, so goals edited locally count right away, and answers in a fixed order:

1. **your own claimed item**: finish it before starting another;
2. **else the top free defect**, one defect fix at a time;
3. **else the top free item**, with a warning when taking it goes over the repo's limit on work in progress;
4. **else a cleanup**: delete code, fix a test or a doc.

A session's own follow-ups come before all of these: the `next` skill does each one it filed, through
`start-work`, before asking `next-item` again. `next-item` doesn't know which follow-ups are whose, since they
carry no claim mark.

Nothing blocks: the limit and the order are warnings and advice. When the repo doesn't say enough, `next-item`
names what is missing and exits 2; it never guesses.

```text
$ next-item
milestone: M2, the phone app (done when: a timer rings on a locked phone)
next: fix "The timer skips a second" (docs/todo.md line 5): the top free defect; defects come before anything new
in progress: 0 of 2
```

`next-item --list` adds every free item in order and every claim, and `--json` gives the same for scripts. Exit
codes: 0 an answer, 1 an error, 2 unclear, 3 no (the item is someone else's, a branch is not merged, or a
branch has code and no claim). Its old
name, `goal`, was removed in work 2.0.0: call `next-item`.

**Call `next-item`, `park` and `pr-batch` by name.** They live in `plugins/work/scripts/`, not a top-level `bin/`, because
claude.ai and Cowork refuse to install a plugin with one ([Check what each app loads](https://claude.com/docs/plugins/build.md)).
A SessionStart hook (`scripts-on-path.py`, since work 3.1.0) puts that folder on the Bash tool's `PATH` by appending
an `export PATH=...` line to `$CLAUDE_ENV_FILE`, which Claude Code runs before each later Bash command
([Persist environment variables](https://code.claude.com/docs/en/hooks#persist-environment-variables)). It adds the line once, so a resume or a compaction adds no second entry, and it does
nothing when the variable is unset. The folder goes first, so these names win over any other `next-item`, `park` or
`pr-batch` on `PATH`. Bash commands only: because the line reads `$PATH`, Claude Code then passes PowerShell commands none
of the variables any hook persisted in that session, not only this one. The plugin's skills run them as `"${CLAUDE_PLUGIN_ROOT}/scripts/next-item"`,
which works with or without the hook. Outside Claude Code, run `plugins/work/scripts/next-item`.

### What the repo states

The facts live in the README, where people read them too, under one heading, as bold-label lines:

```markdown
## How work runs here

- **Mission:** <who this is for and what it does for them>
- **Current milestone:** <name>. **Done when:** <a finish line a person can check>. **By:** <date, or "no date">
- **Work is recorded in:** `docs/todo.md`
- **Claim before starting:** `next-item claim '<the entry's title>'` as the work branch's first commit, with its pull request opened at once, as a draft
- **Work in progress:** at most <N> at once; defect fixes one at a time
- **Defects first:** the Defects section is fixed, top first, before anything new
```

**The record of work** is what the `**Work is recorded in:**` line names, and `next-item` says which (`record` in
`--json`). A todo file, in backticks or a link, is read as below. A line that starts with "GitHub issues"
instead (for example `- **Work is recorded in:** GitHub issues on the team board`) gets `record: issues` and no
item: the
skills then find, claim and finish work through issues, by the repo's own issue-tracking skill or rules when it
has them, else by a few `gh` steps (start-work's "Work kept in GitHub issues"). On a line that starts with GitHub
issues, nothing on it is taken for a todo file, and a link to a web address never is. A line that names
neither is unclear, and `next-item` says so.

For a todo file, `next-item` needs the file, the limit, and the milestone. A `**Current milestone:**` whose value
starts with a link to a file, bare or after "see" (for example `- **Current milestone:** see [the goals](docs/goals.md)`),
points to the goals file that states it, and `next-item` answers `milestone: see docs/goals.md`, with the line's
**Done when:** and **By:** if it has them; words after the link, and its `#` anchor, are not kept. A file the
milestone only mentions (`M3, port [the CLI](docs/cli.md)`),
a backticked name and an address such as `https://` or `mailto:` are read as part of the milestone's name. (The separate `**Goals:**` line was removed in work 2.0.0; move its link into
`**Current milestone:**`.) For GitHub issues it needs neither the limit nor a milestone, and reads no
`.claude/work.toml`; a milestone it does state is checked as below. A milestone whose By date has passed is unclear. A frozen repo has one line instead:
`- **Frozen:** new work goes to <repo>.`

The todo file has a `## Defects` (or `## Bugs`) heading and a `## Next` heading, each a list of entries,
top first, each a line starting with a dash. An entry's title is its bold lead (a leading `(size, tag)` is dropped), else its first sentence.
`###` subheadings belong to the section above them. An entry containing `(owner)` needs the owner: it is
listed apart, and `next-item claim` refuses it.

An optional `.claude/work.toml` sets format details:

```toml
defects = ["Bugs"]                    # the defects heading(s)
next = ["Security", "Next", "Later"]  # the sections taken after defects, in order
skip = ["(owner)", "**Owned by**"]    # text marking an entry that isn't free
merge_method = "squash"               # how pr-skill pull requests merge: squash, rebase or merge
branch_prefix = "work/"               # the work branch is <prefix><slug of the title>
rows = "docs/plan"                    # a plan kept as row files (below)
rows_name = "plan row"                # a row's item title is "<rows_name> <n>"
rows_sections = ["ios=Next"]          # rows of Phase ios come just before Next's entries
docs = ["*.md", "docs/*"]             # changed files that are docs, not code (this is the default)
```

**What counts as code.** A branch whose changed files all match a `docs` pattern is docs only, and its pull
request needs no claim (`next-item claimed`, below). The default is every Markdown file and everything under
`docs/`; the todo file and the plan's row files are never code. A pattern is matched against the file's whole path from the repo's root, and `*` also matches `/`, so
`*.md` is a Markdown file in any folder and `docs/*` is everything below `docs/`. A setting replaces the default,
so list `"*.md"` again to keep it. `next-item` before work 3.3.0 calls `docs` an unknown setting and answers
unclear, so add it once every machine has 3.3.0.

**A plan kept as row files.** With `rows`, the folder holds only row files: each `<n>.md` holds one markdown
table row under its header, with `#` and `Step` columns (and optionally `Home`, `Phase` and `Waits on`). `next-item` offers each row as an
item titled `<rows_name> <n>`, placed by its Phase through `rows_sections` (no match: after every section). A row
whose `Waits on` names a row still in the folder (comma-separated `3`, `7–9` or `3 (why)`, before any `check: …`
part) isn't free, and `next-item claim` refuses it, and a row it waits on moves up to its section. A row containing a `skip` text needs the owner. A row is
claimed by a mark at the end of its table line, the same way as an entry, and built by deleting its file. A file
that isn't one row numbered as its name, with a cell for each header column, is named as unclear (on an open
pull request's branch it is left out). Rows come in number order.

### The work's pull request is the claim

A claim is a mark at the end of the entry's first line saying who has it. The work's own branch commits it first,
and the work's pull request, open from the start, carries it. The entry still starts with its bold lead, so a
repo's own checks of its entries read it as before:

```markdown
- **Add a snooze button.** Five more minutes. [claimed by session-1a2b3c4d on laptop, 2026-11-22]
```

- **Starting:** on the work's new branch, `next-item claim '<title>'` commits the mark, touching only that line.
  Push the branch and open the work's pull request at once, as a draft (`gh pr create --draft`), with auto-merge
  not armed. No separate pull request has to merge first, and the work starts right away. A draft holds the item
  like any open pull request; finish-work marks it ready (`gh pr ready`) when the work is done, then arms
  auto-merge.
- **An item is in progress while an open pull request carries its mark.** `next-item` asks GitHub for the open pull
  requests into the default branch, as GitHub names it, not the local `origin/HEAD`, which can be stale. It asks
  through GitHub's REST API (`gh api`), for the repo the `origin` remote's URL names (its last two parts, so a local
  git proxy's URL works too; after a rename or move, the name GitHub answers with), since Claude Code's cloud
  sessions refuse GitHub's GraphQL API. It reads the todo
  file on each one's branch. The claim is that pull request's, named with
  its number, its author and the mark's holder. finish-work deletes the entry in the same pull request, and the
  claim holds until it merges.
- **Merged:** the entry is gone from the default branch, so the item is too. **Closed without merging:** the
  item is free again, unless a batch pull request carries its mark (below).
- **Ties are settled on GitHub.** `next-item claim` refuses an item an open pull request already marks. Two
  sessions can still both pass that check in the seconds before either pull request opens, so start-work runs
  `next-item claim` again once its pull request is open. The lower pull request number wins: the higher one gets
  exit 3 naming the winner, and closes itself with a comment pointing at it. `next-item` names both pull requests
  while both are open, and tells the later one to stop.
- **A batch carries the claims it lands.** The `pr-batch` skill's combined pull request first commits the marks of
  the pull requests it batches, then their work, and closes them once it is open (a dependency bot's is left
  open, since closing it tells the bot to skip that version): from then on it holds their items. Until they close, `next-item` names both, the lower number (the original) as the holder.
- **Releasing:** to drop the work, close its pull request (a mark on the default branch needs a merged
  `next-item release`, below). To go on under another item, run
  `next-item release '<title>'`, which commits the mark away on the branch, then `next-item claim` on the other one.
- A mark only in your working copy is not counted until its pull request opens. A mark on the default branch,
  made before claims moved to pull requests, still holds (and holds first) until the work deletes its entry, or
  its holder removes it; the owner can with `next-item release '<title>' --holder <their label>`. It goes stale by
  its date. A pull request from a fork never holds an item.
- If GitHub can't be reached, `next-item` says claims weren't checked and answers from the local files, taking
  their marks as they are. `next-item claim` refuses until GitHub answers.
- **In progress** is the number of items claimed this way, so it is stated in one place.
- **A pull request with code needs a claim.** `next-item claimed [<branch>]` says whether a branch's pull request
  may open, from local files (it asks GitHub only for the default branch's name). Exit 0: the branch changes only
  docs; or it carries a claim mark it made (one the default branch didn't have where the branch left it, even on
  an entry the branch has since deleted); or a mark on the default branch is yours; or the repo has no todo file
  to mark (no `## How work runs here` section, frozen, or work kept in GitHub issues). Exit 3: it changes code and
  carries no claim. The `claim-before-pr` hook asks it at `gh pr create` ([The hooks](#the-hooks)).
- **Stale:** a claim whose pull request has had no activity for 3 days is flagged by `next-item`. It is never
  removed by itself.

Who you are comes from `--as`, else `$GOAL_AS`, else the Claude Code session, plus the machine's name
(`$GOAL_MACHINE` overrides it). With none of these, every session of the login shares one name, so
`next-item claim` refuses and `next-item` warns. A session label changes with each session, so to keep a claim yours across
sessions, set a stable `$GOAL_AS`. The mark is public wherever the todo file is: in a public repo, set
`$GOAL_MACHINE` and `$GOAL_AS` to names you are happy to publish.

On a work branch, a pull request's claim is yours only when it comes from that branch: two sessions can share a
name (subagents of one session, or one stable `$GOAL_AS`), never a branch. On the default branch, and for a mark
on the default branch, the name decides.

`next-item merged <branch>` says whether a branch's work is on main: every commit there as the same patch, or a
merged pull request ending at the branch's tip, as a squash merge leaves it. A rebase onto a main that had moved
changes a patch's surrounding lines, so it also counts every commit being on main under the same subject with the
same added and removed lines, and a merge into main that would change nothing (`git merge-tree`; git 2.40 or
later, and no `merge` attribute or `merge.default` on the files that differ). When a same-subject commit shares
only some of the changed lines, the answer stays "not merged" (exit 3) and gives the counts, as a suspect to read
by hand.

### The skills

| Skill           | Does                                                                                                                                         |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `orient`        | What changed on main, `next-item --list`, who else is working, open pull requests, one recommendation. Reads only                            |
| `next`          | Takes `next-item`'s item and does it, start to merged, through `start-work` and `finish-work`, then the follow-ups it filed                  |
| `start-work`    | Proves the item is still open and clear of open pull requests, makes the branch, commits the claim mark, opens the draft pull request        |
| `finish-work`   | Removes the entry in the work's pull request, files follow-ups and does them next, runs the gates, marks it ready; after merge, cleans up    |
| `branch-prune`  | Deletes branches and worktrees whose work is merged, by the same test as `next-item merged`. Dry run by default                              |
| `pr`            | Opens a pull request, has a fresh reviewer agent review it against a five-item checklist, arms auto-merge, confirms it landed                |
| `pr-batch`      | Lands several of your open pull requests, and bots' patch and minor updates, as one, a commit each; arms it at once, says where each landed  |
| `coordinator`   | Makes one session the dispatcher: assigns items in order, paces by the PR and CI queues, relays questions, lands what owners leave stuck     |
| `add-knowledge` | Moves a memory Claude saved into the file every session reads (a repo's CLAUDE.md or the team's rules) by pull request, or marks it personal |

The `pr` skill's checklist leaves out an item turned off for the repo in the guards' overrides file, by the item's
id (`one-concern`, `docs-follow-code`, `risky-change`, `new-dependency`, `threat-model`).

### The hooks

On a Bash call the work plugin's Bash hooks (`allow-merge.py`, `review-check.py`, `claim-check.py`) run in one process,
`bash-hooks.py`, which merges their answers: the strictest permission decision with its reason, and every warning.

- **`next-item`, `park` and `pr-batch` run by name** (`scripts-on-path.py`). At every session start, resume, `/clear` and
  compaction it puts the plugin's `scripts/` on the Bash tool's `PATH`, as [The work plugin](#the-work-plugin) describes.
- **Agents may merge pull requests in auto mode** (`allow-merge.py`). Claude Code's auto mode refuses
  `gh pr merge` even after the person said yes, so in auto mode this hook allows a Bash call that is only
  `gh pr merge …`: nothing chained to it (`;`, `&&`, `|`), no redirection, substitution, wildcard or newline,
  and never `--admin` or `--body-file` (`-F`). It allows every such merge, in any repo the agent can reach: it
  can't see whether the person said yes, so a repo that wants to be asked first says so in its written rules,
  and the agent asks. In other permission modes it says nothing, and the usual prompt asks the person. The
  guards plugin's `no-admin-merge` refuses `--admin` on its own. The same allow covers `gh pr ready <n>` and,
  for a cloud session (which has no GraphQL), exactly the REST calls that mark ready and arm or disarm
  auto-merge: `gh api -X PUT repos/<o>/<r>/pulls/<n>/ccr/auto_merge -f merge_method=<method>`, `-X DELETE` on
  that route, and `-X POST .../ccr/ready_for_review`. A direct merge route, `--input`, `-F`, `--jq` (gh's jq
  reads the environment), a `-R` naming a host, and any other field get no answer.
- **Merges are checked for a fresh review** (`review-check.py`). Before `gh pr merge`, with or without
  `--auto`, and before the REST calls a cloud session merges with (`gh api -X PUT` on a pull request's `merge` or
  `ccr/auto_merge` path), it reads the pull request's comments once and looks for the reviewer's comment from the `pr`
  skill's step 5: one starting with the agent line, `🤖 **Agent update**` (any agent comment counts, even a status update or a review of an older commit, except the notes `pr-batch` posts). With
  none it refuses the merge, unless the pull request changes only Markdown files, which it warns about; when
  GitHub can't be asked within a few seconds it warns and the merge goes ahead (`BLOCKING` in the hook, set to
  False, makes every case a warning). A `pr-batch` combined pull request (a head branch starting `batch/`) needs no review
  comment: its originals were reviewed, and its own CI is the check.
- **A pull request with code and no claim is refused** (`claim-check.py`, rule id `claim-before-pr`). Before
  `gh pr create` (or `gh pr new`), draft or not, it asks `next-item claimed` about the branch: the one checked
  out in the folder the command runs in (after any `cd`), or the one `--head` names. On exit 3 the call is
  refused in one line that says to run `/work:start-work`, or to add the escape line. The escape line is for
  work the owner asked for directly that has no todo entry; the pull request's body carries it on a line of its
  own (case and the final full stop don't matter):

  ```text
  No backlog item: the owner asked for this directly.
  ```

  The hook finds it in `--body`, in a heredoc on the command line, or in a `--body-file` it can read; a body
  only the shell knows (`--body "$(cat body.md)"`, `--body-file "$B"`, `-F -`, `--fill`) is not read, and the
  refusal says so. A docs-only branch ([What counts as code](#what-the-repo-states)) and a repo with no todo file
  to mark open as before; for work kept in GitHub issues nothing is checked, since `next-item` reads no issues.
  **It never blocks on its own failure:** it warns and the pull request opens when `next-item` errors, answers
  unclear or takes over 10 seconds; when only the shell knows the folder or the branch (`cd "$WT"`,
  `--head "$B"`); and when an earlier command in the same call changes the branch (`git commit`, `git switch`,
  `next-item claim` and the like), since the hook runs before the call does. A repo turns it off with
  `claim-before-pr` in the overrides file ([Turning a rule off for a repo](#turning-a-rule-off-for-a-repo)).
  **Not covered:** a pull request opened any other way (a script that calls `gh`, `gh api`, a GitHub tool or the
  website); `--web`, `--dry-run` and `--help`; a pull request into a repo other than the folder's `origin`
  (`--repo`, `GH_REPO`); `--head` with its value attached (`-Hbranch`), which reads as the checked-out branch.
  It judges the local branch against the default branch, whatever `--base` says, and not what was pushed. It
  checks that a mark is there, not that it is on the right entry; the escape line counts anywhere in the call;
  and nothing looks again once the pull request is open.

- **Memories are offered to the team** (`memories.py`). After Claude writes a memory
  (`~/.claude/projects/<folder>/memory/<name>.md`) that is not `type: user` and not decided, Claude ends its reply
  with a one-line offer to share it (`/add-knowledge`). At most once a day (20 hours apart), the first session to start lists memories
  still waiting, and those whose sharing pull request may have merged. `/add-knowledge list` shows every memory still waiting, one per line with a summary. `shared: keep` in a memory's frontmatter
  marks it personal; `shared: <pull request URL>` records that it was sent. Set `$WORK_MEMORY_MATCH` (a regular
  expression, case ignored, for example your team's repo names) to offer only memories whose folder name or text
  matches. A team's own plugin can set this for everyone who installs it instead: its start-up hook copies a file
  of patterns (one per line, `#` for comments) into `~/.config/claude-guards/memory-match/`, named after the
  plugin, and the hook uses every file there together, unless `$WORK_MEMORY_MATCH` is set to a pattern. With
  neither, every project memory is offered. A setting that doesn't compile turns the offers off; a line in a
  plugin's file that doesn't compile is skipped, and when no line compiles the offers are off. Hooks of different
  plugins run at the same time, so the first session after installing may list memories before the file is there.
  Nothing removes the file when the plugin is uninstalled; delete it by hand. The plugin's `hooks/hooks.json` adds
  this under `SessionStart` (it copies to a hidden name first, which the hook skips, so it never reads half a
  file; the name has the process number in it, so two sessions starting at once don't share a copy):

  ```json
  {
    "matcher": "startup",
    "hooks": [
      {
        "type": "command",
        "command": "d=\"$HOME/.config/claude-guards/memory-match\" && mkdir -p \"$d\" && cp \"${CLAUDE_PLUGIN_ROOT}/memory-match\" \"$d/.my-team.$$\" && mv \"$d/.my-team.$$\" \"$d/my-team\"",
        "timeout": 10
      }
    ]
  }
  ```

- **Work stopped by a usage limit is parked on its pull request** (`scripts/park.py`). When a session stops on a
  usage limit, the hook commits the changes to files git already tracks on the work's branch as `wip: parked
at a usage limit` (without the commit hooks, which can't run there; new files stay put and are counted in the
  comment, so nothing unreviewed is published), pushes it, adds the `parked` label to the branch's pull
  request and comments with the machine, the session id and the reason. Nothing happens on the default branch or mid-merge,
  and a branch with no open pull request is only pushed. git and gh never wait for a password, and one run
  stops after 50 seconds in all. At start-up, a session lists the repo's open pull requests
  labeled `parked`. `park resume <n>` takes the label off, so the work is yours, and says how to check out its
  branch; on the same machine, `claude --resume <session id>` from the comment continues the session itself.
  Taking a label off is not atomic, so two sessions can rarely both take the same work. The comments, and the
  notes `pr-batch` posts, name the machine as `$GOAL_MACHINE` when it is set, as `next-item` does.

## Development

```sh
uvx pytest -q tests           # the tests
prek run --all-files          # format and lint (https://github.com/j178/prek)
claude plugin validate .      # the plugin and marketplace manifests
```

Each test runs the hooks the way Claude Code runs them, with a JSON event on stdin. A refusal exits with
code 2 and writes its reason to stderr. Add a test that fails before you change a guard. The `next-item` tests
build a made-up project with a local `origin` and a stand-in `gh`, so none reaches GitHub.

To release a plugin, raise `version` in its `plugin.json`. When that lands on main, the `tag-releases`
workflow tags the commit as `<plugin>--v<version>` (for example `work--v2.0.0`). Claude Code checks a
dependency's version constraint, such as `work ^2.0.0`, against these tags, so a version with no tag leaves
every plugin that needs it turned off. The workflow tags only each plugin's current version, so if a run fails,
fix it and run it again (or add the tag by hand) before the next version lands.

## Licence

MIT. See [LICENSE](LICENSE).
