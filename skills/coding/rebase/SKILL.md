---
name: rebase
description: Rebases the checked-out Git branch on the default branch of origin, whatever its name (main, master, or another), and finishes the whole job. It resolves conflicts, drops commits that the base already has, fixes code that the new base broke, and runs the checks. Use when the user asks to rebase the current branch, or to put it on top of the latest main, master, or another branch, also when they expect conflicts. Not for a merge, and not for a rebase that the user wants to control step by step.
argument-hint: "[base]"
compatibility: Needs Git 2.27 or later. Needs a remote named origin unless the argument gives another base.
---

# Rebase

Rebase the checked-out branch on its base and finish the job: resolve each
conflict, drop the commits that the base already has, fix the code that the
new base broke, and run the checks of the repository.

Run every step without a pause for progress reports or for permission. The
user asked for a finished rebase and usually does not watch it. Stop only for
a decision that only the user can make (see "When to ask").

Do not run a step that cannot change the result. Before a slow step (a full test
run, a build), find out whether its input differs from an input that was already
checked. If it does not, skip the step and give the reason in the report. Do not
run a step only because the list of steps contains it. This rule never permits
you to skip the fetch of the base (step 2) or the comparison of the old and new
commits (item 3 of step 5).

The request permits a new history for the checked-out branch. It does not
permit a push or a change to any other branch (see "Limits").

## 1. Preflight

1. If the directory is not in a Git work tree, say so and stop.
2. Run `git status`.
   - A rebase is in progress. If you started it in this conversation, or
     the user asks you to continue it, continue it at item 5 of step 4. If
     you no longer have the old tip and the base, read them from the files
     `orig-head` and `onto` in the directory that
     `git rev-parse --git-path rebase-merge` prints, or in `rebase-apply`
     next to it. If the rebase is not yours, the user can be in control of
     it: ask.
   - A merge, cherry-pick, revert, bisect, or `git am` is in progress: ask.
   - No branch is checked out (detached HEAD), or the branch has no commit:
     ask.
3. Record the old tip: `git rev-parse HEAD`. The comparison in step 5 and
   the report need it.

## 2. Find the base

If the user gave a base, use it:

- `<remote>/<name>`, where `git remote` lists `<remote>`: fetch that branch
  from that remote in the way that item 4 below shows for `origin`, then use
  it.
- `<name>` with no remote: use the local branch `refs/heads/<name>`, with no
  fetch.

With no argument, the base is the default branch of `origin`. Ask `origin`
for its name. Do not assume `main` or `master`: a repository can use
`develop`, `trunk`, or any other name, and a rebase on the wrong branch puts
the commits of other people into the branch.

1. If `git remote` does not list `origin`, ask. Offer the remotes that exist.
2. Run `git ls-remote --symref origin HEAD`. The line
   that starts with `ref: refs/heads/<name>` gives the default branch
   `<name>`. If the command fails (network, login), stop and report the
   error. A rebase on an old copy of the base gives a wrong result with no
   warning.
3. If the output has no `ref:` line, `origin` does not tell its default
   branch. Ask. Offer the branches from `git branch -r`, and put the value of
   `git symbolic-ref --short refs/remotes/origin/HEAD` first if it exists.
   That value comes from the time of the clone and can be out of date, so it
   is a suggestion, not an answer.
4. Fetch the branch by its full name, because a clone can be set to fetch
   only some branches:
   `git fetch origin "+refs/heads/<name>:refs/remotes/origin/<name>"`.
   If the fetch fails, stop and report the error. Do not use the copy of
   the branch that is already in the repository.

Then record these values:

- The base SHA: `git rev-parse --verify "refs/remotes/<remote>/<name>^{commit}"`,
  or `"refs/heads/<name>^{commit}"` for a local base. `<remote>` is `origin`,
  or the remote from the argument. The full ref name keeps Git from using a
  tag or a local branch with the same short name. Use this SHA where the
  steps below say `<base>`, so that the base cannot change during the run.
- The merge base: `git merge-base <base> HEAD`. If the command prints
  nothing, first get the full history when
  `git rev-parse --is-shallow-repository` prints `true`
  (`git fetch --unshallow <remote>`). If there is still no merge base, the
  two histories are not related: ask.

If `git merge-base --is-ancestor <base> HEAD` succeeds, the branch is already
on top of the base: report that and stop.

## 3. Read before the rebase

A conflict is easier to resolve correctly when you already know what each
side did.

- `git log --oneline <base>..HEAD` lists the commits that the rebase will
  replay. `git log --oneline HEAD..<base>` lists the new base commits.
- **Commits that are not work of this branch.** If the first list has
  commits that the base side removed or rewrote (a forced update of the
  base), a plain rebase puts them back. Find the commit that the branch
  started from, which is the commit before the first commit of the branch
  (`git merge-base --fork-point <base ref> HEAD` finds it from the reflog
  of the base ref from step 2). Replay only the commits after it:
  `git rebase --onto <base> <fork-point>`. If you cannot tell which commits
  belong to the branch, ask.
- **Changes on both sides.** For the files that both sides changed, read the
  base side: `git log -p <merge-base>..<base> -- <file>`.
- **Commits that the base already has.** Git replays each commit and drops
  one that becomes empty because the base has its change. A squash merge is
  harder: the base then has one commit that holds the changes of several
  branch commits, and those commits can conflict. You can leave them out with
  `git rebase --onto <base> <last such commit>`, but only when both of these
  are true:
  - They are the oldest commits of the branch, with no merge commit, so the
    command leaves out nothing else. This command shows what it leaves out:
    `git log --oneline <merge-base>..<last such commit>`.
  - The tip of the base still has each of their changes. Read the commits one
    at a time. The base can have reverted the squash merge.

  If the whole branch was squash-merged, there is nothing to replay. This is the
  case when both of these are true:
  - The tree of the base tip is equal to the tree of the branch tip:
    `git rev-parse "<base>^{tree}" "<old-tip>^{tree}"` prints the same SHA two
    times.
  - The base tip has one parent, which is the merge base:
    `git rev-parse "<base>^@"` prints only the SHA of the merge base.

  The base then already holds every change of the branch. Say so in the report.
  Save uncommitted changes (item 1 of step 4), and run
  `git rebase --onto <base> <old-tip>` with the options of step 4. This moves
  the branch to the base and replays nothing. If the command fails, follow item
  5 of step 4. Confirm that `git rev-parse HEAD` prints the SHA of `<base>`.
  Then skip step 5, because there is nothing to check: only restore the stash if
  you made one (see "Restore the stash"). Then go to the report.
- **Merge commits.** `git log --merges --oneline <base>..HEAD` lists them. A
  plain rebase removes merge commits. That is correct for a merge of the base
  into the branch, but first read the merge (`git show <merge>`): a change
  that someone made by hand in the merge is in no other commit, and you must
  carry it over. If the branch merges another branch, keep the merges: add
  `--rebase-merges` to each command that starts a rebase in steps 4 and 5.
  Git makes each merge again and does not copy a change that someone made
  by hand in the old merge. After each such rebase, compare each new merge
  with the old one, and carry the change over.

## 4. Rebase

1. Save uncommitted changes. Record `git rev-parse -q --verify refs/stash`
   (it can print nothing), run
   `git stash push --include-untracked -m "yz rebase"`, and read `refs/stash`
   again. A new value means that this run made a stash: record that SHA. The
   stash keeps the uncommitted changes of the user out of the commits that
   you make in step 5. If the command fails, stop. Do not change any other
   stash entry.
2. Protect ignored files. The stash does not hold them, and Git overwrites
   an ignored file with no warning when the base has a file at the same
   path. Run `git diff --name-only --no-renames --diff-filter=A HEAD <base>`.
   If a path in the list, or a parent directory of it, exists in the work
   tree as a file now, copy that file to a directory outside the
   repository, and give the copy in the report.
3. Start the rebase:
   `git -c rebase.updateRefs=false -c rebase.autoStash=false rebase --reapply-cherry-picks <base>`,
   or the `--onto` form from step 3 with the same options. The two `-c`
   options keep Git from changing other branches and from making a second
   stash. `--reapply-cherry-picks` makes Git judge each commit by its
   content: without it, Git leaves out a commit when the base once had the
   same patch, also when the base reverted that patch later. Use these
   options for every command that starts a rebase in this skill.
4. Never let Git open an editor, because the command then waits with no
   end. Set the environment variable `GIT_EDITOR` to `true` for each
   `git rebase --continue`. In PowerShell, first run
   `$env:GIT_EDITOR = 'true'`. In a POSIX shell, run
   `GIT_EDITOR=true git rebase --continue`.
5. Each time the rebase stops, read the message. For a conflict, use the
   conflict loop. For another cause (a hook that fails, commit signing, a
   lock file, a missing object), correct the cause and continue. If you
   cannot correct it, leave the rebase as it is, and stop with a report of
   the cause. If the rebase did not start at all, restore the stash first
   (see "Restore the stash").

### The conflict loop

1. `git status` lists the files with conflicts. `git show REBASE_HEAD` shows
   the branch commit that Git applies.
2. In a rebase, the sides have the opposite meaning from a merge. "Ours"
   (`HEAD`, stage 2, the top part of a conflict block) is the new base plus
   the branch commits already applied. "Theirs" (stage 3, the bottom part)
   is the branch commit. `git checkout --ours` takes the base version.
3. Find the purpose of each side: the message and diff of the branch commit,
   and the base commits that changed the same lines.
4. Write the result that does what both sides intended. Take one side
   unchanged only when it already contains the other change.
5. Keep the commit to its own change. Do not pull changes from later branch
   commits into it. A later commit can conflict on the same lines again;
   resolve it in the same way.
6. Stage each resolved file with `git add`, or with `git rm` for a file that
   the result deletes. Then confirm that `git ls-files -u` prints nothing
   and that `git diff --cached --check` reports no conflict marker.
7. Continue. If Git reports that the commit is now empty, do not skip it at
   once. Compare the original commit (`git show REBASE_HEAD`) with the
   current files. If each of its changes is there, the base already has the
   commit: run `git rebase --skip` and record the commit as dropped. If a
   change is missing, your resolution removed it: put it back, unless a rule
   below permits you to leave it out.

Rules for kinds of conflicts:

- **The base deleted what the commit changes.** Find out why. If the base
  moved or renamed the code, apply the change of the commit at the new
  place, and leave no file at the old path. If the base removed the code for
  good, and the change has no purpose without it, leave that change out and
  list it in the report. If the branch has no purpose without the removed
  code, ask.
- **Both sides added the same file.** Keep both contents if both are needed.
  If they do the same thing, keep the base version and adapt the branch.
- **A generated file or a lock file** (for example `package-lock.json`,
  `uv.lock`, `Cargo.lock`, a snapshot, built output). Do not merge it by
  hand. Take the base version, then run the tool that generates the file so
  that it includes the change of the commit. If the commit changed only the
  generated file (for example, an update of one indirect dependency), do the
  same update again and confirm the result in the file.
- **A value that depends on the base** (a version number, a migration
  number, the next entry in a changelog). Keep the entries of both sides,
  and compute the value of the branch again from the new base with the rule
  of the repository.
- **A binary file.** It cannot be merged by hand. If a tool generates it,
  generate it again. If only the branch intended to change it, take the
  branch version. If both sides changed it in different ways, ask.
- **A submodule.** Find why each side changed it. If both sides moved it
  forward on one history, take the newer commit. If not (for example, the
  branch moved it back on purpose), ask.

You can start again: `git checkout --merge -- <file>` puts the conflict back
in one file, and `git rebase --abort` returns the branch to the old tip. Use
the abort to try a different command, not to end the run.

## 5. Make the result work

A rebase with no conflict can still break the code. For example, the base
renamed a function, and a branch commit adds a new call with the old name.

Before item 1, compare the file tree of the new tip with the tree of the old
tip: `git rev-parse "HEAD^{tree}"` and `git rev-parse "<old-tip>^{tree}"`. If
they are equal, do not run the build, the tests, or the linters, and go to
item 3. The reason is that the files are the same as in the old tip. If no check
ran because the trees are equal, write in the report "checks not run: the
tree <SHA> is the same as the old tip's", and give the result of the last check
run on the old tip if you know it. Run the checks only when the trees differ.

1. Find the checks of the repository: its instruction files (`AGENTS.md`,
   `CLAUDE.md`, `CONTRIBUTING.md`, `README.md`), `Makefile`, `package.json`,
   and CI configuration. Run the build, the tests, and the linters that it
   defines. If it defines none, or a check cannot run here (a missing tool,
   login, or service), say so in the report.
2. For each failure, find the cause.
   - The new base changed something that a branch commit uses: fix the
     branch code, and put the fix in the commit that uses the changed code
     (see "Put a fix in its commit").
   - The failure is also in the base without the branch, or was already in
     the old tip: the rebase did not cause it. Do not fix it. Report it. To
     run a check on the base or on the old tip, do not move `HEAD`. Use a
     temporary work tree, `git worktree add --detach <directory> <commit>`,
     and remove it after with `git worktree remove <directory>`.
3. Compare the old and new commits: `git range-diff <base> <old-tip> HEAD`.
   Also read `git diff <base> HEAD`, which is the whole change of the branch
   on the new base. Each difference from the old commits must have a reason
   that you know: a resolved conflict, a dropped commit, or a fix. A commit
   that is missing with no record, or a difference with no reason, is a
   change that the rebase lost or added. Correct it.
4. Compare the tree of `HEAD` with the tree of the old tip and, if you ran item
   1, with the tree at the start of your last pass through item 1. If it is
   equal to neither of them, go back to item 1.
5. If step 4 made a stash, restore it last (see "Restore the stash").

### Put a fix in its commit

1. Stage only the fix, and run `git commit --fixup=<commit>` with the new
   SHA of the commit that uses the changed code.
2. Run `git log --format=%s <base>..HEAD`. If the branch already had a
   `fixup!`, `squash!`, or `amend!` commit, or two commits have the same
   subject as the target, do not use autosquash: it would also move commits
   that are not yours. Go to item 4.
3. Run the rebase from step 4 with `-i --autosquash <base>`, and with the
   environment variable `GIT_SEQUENCE_EDITOR` set to `true`. If it stops on
   a conflict, run `git rebase --abort`.
4. If the fix is still a separate commit, or no single commit owns the
   failure, keep it as a commit on top. Give it a message that says which
   base change it adapts to (`git commit --amend -m` for your own `fixup!`
   commit). Follow the commit rules of the repository.

### Restore the stash

1. Run `git stash apply --index <recorded SHA>`. The SHA makes sure that
   you restore your stash and not a newer one from another process. If the
   command succeeds and `git rev-parse refs/stash` still gives the recorded
   SHA, remove the entry with `git stash drop`. If it gives another SHA,
   leave the entries as they are and say so in the report.
2. If the apply fails, read the message and `git status` to see what Git
   restored.
   - A conflict in a file: resolve it in the working tree, then run
     `git reset -q -- <file>`, so the file is not left in the conflict
     state.
   - An untracked file that Git did not restore because the path now exists:
     compare it with the saved copy, `git show <recorded SHA>^3:<path>`.
3. After a failure, leave the stash entry in place, and say in the report
   what you restored and what is only in the stash. Staged changes can be
   unstaged after a failure: say that too.

## Limits

- Do not push. The rebased branch differs from its copy on the remote, and a
  push there needs a forced update, which the user decides.
- Do not create, delete, rename, or switch a branch, and do not change any
  branch other than the checked-out one.
- Do not make a conflict go away by taking one side of everything (`-X ours`,
  `-X theirs`, or `git checkout --ours .`). That discards the work of one
  side with no error.
- Do not drop a commit that has changes the base does not have, unless a
  rule in step 4 covers the case or the user picks that option.
- Do not end the run with the rebase aborted, unless the user picks that
  option. If they do, restore the stash after `git rebase --abort`.

## When to ask

Ask only when the request, the code, the commit messages, and the tests do
not decide the matter. The cases:

- The cases in steps 1 to 3 that say "ask".
- Both sides decided the same thing in two incompatible ways, and nothing
  shows which one is correct. For example, each side set the same limit to a
  different value for a stated reason.
- The base removed or replaced what the branch builds on, so the branch
  needs a new design.
- A commit must be dropped that still has changes the base does not have,
  and no rule in step 4 covers it.
- A binary file or a submodule conflict that the rules in step 4 do not
  decide.

For every other choice, take the sensible default and list it in the report.

Ask with the question tool of the harness: `AskUserQuestion` in Claude Code,
`request_user_input` in Codex CLI, or the equivalent tool in another
harness. The user does not read a long reply while a rebase runs, so a
question inside the reply text goes unseen and the rebase stays paused. The
question tool shows a prompt that the user notices.

- First finish all the work that does not depend on the answer.
- Make each question complete without the chat text. Give the file, what
  each side did in one line, and the result of each option. Give the state
  of the repository, for example "the rebase is paused at commit 3 of 7".
- Give two to four options. Put the one you recommend first.
- Put all the questions that are open at that time in one call.
- If the harness has no question tool, end the reply with only the question
  and its options, in at most ten lines.

After the answer, continue to the end. Stop again only if a later commit
brings a new case from the list above.

## Report

End with a short report:

- The base (branch and SHA), the old tip, and the new tip.
- The commits that were replayed, and each commit or change that was
  dropped, with the reason.
- Each conflict: the file, and one line on the resolution.
- The fixes for the new base, and the commit that holds each one.
- The checks that you ran, and their result. Failures that the rebase did not
  cause, and checks that could not run. If no check ran because the trees are
  equal, write "checks not run: the tree <SHA> is the same as the old tip's",
  and give the result of the last check run on the old tip if you know it.
- Each other step that you skipped because it could not change the result, with
  the reason.
- The defaults that you chose without a question.
- How to go back: `git reset --hard <old-tip>` returns the branch to the old
  commits. Say that this command also discards uncommitted changes, so the
  user must commit or stash them first.
- The push. Find the remote copy of the branch:
  `git rev-parse --abbrev-ref "@{push}"`. If it is the base branch, say
  nothing about a push. If there is none, but `refs/remotes/origin/<branch>`
  exists, say that `origin` can have a branch with this name and that you
  did not compare it, and give no command. If there is one, record its SHA
  one time, and use that value for the check and for the command. If
  `git log <old-tip>..<SHA>` lists commits, the remote copy has work that the
  local branch never had: say so, and give no push command, because a forced
  push would delete that work. If not, give this command and do not run it:
  `git push --force-with-lease=<remote branch>:<SHA> <remote> <branch>:<remote branch>`.
- A stash entry that is still in place.
