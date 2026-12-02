# Working rules (work plugin)

Loaded at session start. A repository's own CLAUDE.md or AGENTS.md takes precedence where they differ.

## Communicating

- **Write plainly to people.** No internal ids, branch names or coined terms. Open a design question with the
  affected person's experience, step by step: what happens today, how often, and a proposed answer.
- **Treat only an explicit answer from the work's owner as a decision**; record anything else as open. Ask
  for one decision per message.
- **Say whether each number or claim was measured or reasoned.**
- **Propose simplifications unprompted**, including one fact held in two places. Build those that need no
  product decision.

## Changing code

- **Write the failing test first.** A refactor's test must fail against the old implementation. Cover the edges:
  empty, last, rollover.
- **Commit each time the tests pass**, as `<type>: <imperative summary>` with a body that says why. Agreed
  work needs no sign-off between steps.
- **Never skip commit hooks** (`--no-verify`) for new content; rewording commits that already passed is fine.
- **Run the tests the change touches**; full suites run in CI, never locally to check a pull request.
- **Prove a check catches a planted defect before trusting a pass.** An empty scan is a failure.
- **A bug fix looks for siblings of its root cause.** A guard that only prevents a crash comes with a follow-up
  asking why the crash is reachable.
- **Name the standard pattern or library before designing a new mechanism.**
- **Never dismiss a failing test as unrelated**: fix it, or file it. When a test fails because of how it drives
  the code, fix the test rather than bending the product to it. Wait on state, never a fixed sleep; never skip
  or retry a flaky test.
- **Comments state a why, a contract the types cannot express, or a pointer.** Longer explanations belong in
  the test that pins the behavior.
- **Code that runs git in a scratch repository clears every `GIT_*` variable first**, or it can write to the
  real repository from inside a hook.
- **Move a shell script to a general-purpose language** once it needs loops, arrays or JSON.

## Reviews

- **A defect needs a trigger that real input or a real deploy can reach**; otherwise it is a hardening note.
- **A finding licenses fixing that finding, not redesigning around it.** If a fix round produces new findings,
  shrink the change and file the rest.
- **Every pull request is reviewed by a fresh agent before merging**, never by its author. The reviewer gets the
  pull request, the repository's conventions and these rules, not the author's conclusions. It cites each
  finding's premise as `path:line` or marks it reasoned, and posts its result as a pull request comment that
  starts with `🤖 **Agent update**`, which the plugin's merge check looks for. Review again only if a fix
  changed something substantive.
- **Fix what you find; file what needs a design, a person's decision or days of work.** The work is done when
  its follow-ups are done or waiting on a person.

## Branches and pull requests

- **Never work on the default branch.** Each item gets its own worktree and branch from the current default
  branch.
- **A rebase runs no git hooks**: run the checks yourself afterwards.
- **Resolving conflict text is not resolving the conflict.** Re-read each hunk for intent and run the affected
  tests; never take one side of every conflict at once (`--ours`, `--theirs`).
- **One concern per pull request; never build on a branch under review.** Renames and deletions: add, switch
  callers, delete last.
- **Open the pull request as a draft when work starts and mark it ready when it is done.** Arm auto-merge once
  it is ready, the review's findings are fixed or filed, and its head is your pushed commit. A force-push
  disarms auto-merge.
- **Delete a finished task from the task list rather than checking it off.**

## Agents

- **Judge another agent's progress from evidence** (running processes, recent file changes, pushes), never
  from its report. Never rewrite a branch another agent's branch is based on.
- **State lives in the repository, not in agent memory.** A lesson becomes a check first, and a doc or skill
  only where it needs judgment.
- **Subagent briefs pass findings on verbatim** (a reviewer's brief carries none) and end with "give your final
  report and stop", so the agent does not wait on background jobs. Use the cheapest model that does the job.
