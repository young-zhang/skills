---
name: commit-often
description: Do a task in small commits. Ask a secondary agent to review each staged change with duel-consult. Run pony-review on all commits and fix confirmed findings. Use when the user, an instruction file such as CLAUDE.md, or another skill asks for commit-often, in a request or in an answer, or when the user asks for small commits with a second opinion on each one. Do not use it for a plain request to commit, because it runs many reviews.
argument-hint: "[--secondary <harness>] <task>"
compatibility: Claude Code only. Uses the Skill and AskUserQuestion tools. Needs Git. The secondary reviews need Python 3.9 or later and the selected CLI, installed and authenticated.
---

# Commit Often

Get a read-only second opinion before each commit. Review all the commits
together when the task is complete.

Run every step without a pause for progress reports or for permission. Stop
only for a decision that the user must make (see "When to ask").

## 1. Start

1. Follow "Select the secondary" in `../duel-consult/SKILL.md`. Choose
   `codex` (default), `claude`, `agy`, `copilot`, or `opencode`. Check that
   Python 3.9 or later and the selected CLI are installed, and that the CLI is
   authenticated. If the secondary cannot run, use AskUserQuestion: continue
   without the secondary, or stop.
2. Run `git status --short`. If it shows changes, they are not part of the
   task yet, and a commit could take them in. Use AskUserQuestion: they
   belong to the task, or stop so that the user can commit or stash them.
3. Record the start commit: `git rev-parse HEAD`. The final review covers
   every commit after it.
4. Commit on the branch that is checked out. Do not create, switch, merge,
   or rebase branches unless the user asks.
5. Read the commit rules of the repository (for example `AGENTS.md`,
   `CLAUDE.md`, `CONTRIBUTING.md`), and follow them for every commit.
6. Split the task into work units. A work unit is the smallest change that
   leaves the code in a working state: it builds, and the existing tests
   pass. One work unit is one commit.

## 2. The commit loop

If the user chose to continue without the secondary, skip steps 4 and 5.

For each work unit:

1. Make the change.
2. Run the tests and checks that the repository has. Fix what fails.
3. Stage the change with `git add`.
4. Run `git diff --cached`. Invoke `duel-consult` with
   `--secondary <harness>`, the task summary, the staged diff, and relevant
   callers. Pass the repository with `--repo`, and the output of
   `git write-tree` with `--rev`, so that the secondary reads the staged
   version. Ask about bugs, broken callers, missing tests, and whether the
   commit does one thing. Stop if the review fails.
5. Evaluate the findings. Fix confirmed issues, rerun the checks, and stage
   again. Repeat the review only if the fix was large.
6. Commit. The message says what the commit changes and why.

Include the findings and fixes in the final report.

## 3. Final review

Invoke `pony-review` with `--secondary <harness> <start>..HEAD`. Use the
same selection and the start commit from step 1. Commit the fixes from
each review stage with the commit loop in step 2, including the review by
the selected secondary.

If the user chose to continue without the secondary, do not invoke
`pony-review`. Invoke `ponytail` with the argument `ultra`, then
`ponytail-review` on `<start>..HEAD`. Fix the confirmed findings with the
commit loop in step 2.

## Act on findings

Judge each finding on its merits. A finding from a review is a claim, not an
order.

- Fix it if you can confirm the problem in the code and the fix is clear.
- Skip it if it is wrong, or if the cost of the fix is larger than the risk.
  Record a one-line reason.
- Never remove or change behavior that the user asked for without asking
  first.

## When to ask

Use AskUserQuestion only when you cannot decide from the request, the code,
or a sensible default. For example:

- The task is unclear in a way that changes what you build.
- A finding proposes to remove or change something the user asked for.
- A contested review finding has a real trade-off that only the user can
  judge.

For any other choice, take the sensible default, and list it in the final
report. Collect questions and ask them together, up to four in one
AskUserQuestion call, so that you stop as few times as possible.

## Report

End with a short report:

- The commits that you made, one line each, with the short SHA.
- What the selected secondary found, and what you changed because of it. If you
  worked without the secondary, say so.
- The `pony-review` report, or the `ponytail-review` report if you worked
  without the secondary: findings fixed, findings skipped with reasons, and
  contested findings that are still open.
- The defaults that you chose without asking.
- The tests and checks that you ran, and their result.
