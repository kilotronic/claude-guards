# Working rules (work plugin)

Loaded at session start. A repository's own CLAUDE.md or AGENTS.md takes precedence where they differ.

## Communicating

- **Write plainly to people.** No internal ids, branch names or coined terms. Open a design question with the
  user's step-by-step story, what happens today and how often, with a proposed answer.
- **Only an explicit decision by the person who owns the work is a decision.** Ask one decision per message.
- **Say whether each number or claim was measured or reasoned.**
- **Propose simplifications unprompted**, including one fact held in two places. Build those that need no
  product decision.

## Changing code

- **Write the failing test first.** A refactor's test must fail against the old implementation. Cover the edges:
  empty, last, rollover.
- **Commit after each green step**, as `<type>: <imperative summary>` with a body that says why.
- **Run the tests the change touches**; full suites run in CI.
- **Prove a check catches a planted defect before trusting a pass.** An empty scan is a failure.
- **A bug fix looks for siblings of its root cause.** A guard that only silences a crash comes with a follow-up
  asking why the crash is reachable.
- **Name the standard pattern or library before designing a new mechanism.**
- **Fix every failing test you see**, or its flakiness; never report a failure as unrelated. Fix the test
  driver, not the product, to make a test pass. Wait on state, never a fixed sleep; never skip or retry a
  flaky test.
- **Comments state a why, a contract the types cannot express, or a pointer.** Longer explanations belong in
  the test that pins the behavior.
- **Code that runs git in a scratch repository clears every `GIT_*` variable first**, or it can write to the
  real repository from inside a hook.
- **Script in Python once a script loops** or handles JSON; keep single commands in the shell.

## Reviews

- **A defect needs a trigger that real input or a real deploy can reach**; otherwise it is a hardening note.
- **A finding licenses fixing that finding, not redesigning around it.** If a fix round produces new findings,
  shrink the change and file the rest.
- **Every pull request is reviewed by a fresh agent before merging**, never by its author. The reviewer gets the
  pull request, the repository's conventions and these rules, not the author's conclusions. It cites each
  finding's premise as `path:line` or marks it reasoned, and posts its result as a pull request comment that
  starts with `🤖 **Agent update**`. Review again only if a fix changed something substantive.
- **Fix what you find; file what needs a design, a person's decision or days of work.** The work is done when
  its follow-ups are done or waiting on a person.

## Branches and pull requests

- **Never work on the default branch.** Each item gets its own worktree and branch from the current default
  branch.
- **A rebase runs no git hooks**: run the checks yourself afterwards.
- **Resolving conflict text is not resolving the conflict.** Re-read each hunk for intent and run the affected
  tests.
- **One concern per pull request; never build on a branch under review.** Renames and deletions: add, switch
  callers, delete last.
- **Open the pull request as a draft when work starts and mark it ready when it is done.** Arm auto-merge once
  it is ready, the review's findings are fixed or filed, and its head is your pushed commit. A force-push
  disarms auto-merge.
- **Delete a finished backlog item rather than ticking it.**

## Agents

- **Judge another agent's progress from evidence** (processes, worktree times, pushes), never from its report.
- **State lives in the repository, not in agent memory.** A lesson becomes a check first, and a doc or skill
  only where it needs judgment.
- **Subagent briefs pass findings on verbatim** (a reviewer's brief carries none) and end with "give your final
  report and stop; no monitors or polls". Use the cheapest model that does the job.
