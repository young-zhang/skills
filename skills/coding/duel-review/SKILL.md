---
name: duel-review
description: Use for a two-agent review of a GitHub pull request or GitLab merge request. Both agents review the same diff independently and challenge the findings. The primary agent reports the result without posting it. Use for requests such as "duel review", "duel review this PR", "duel review this MR", "have Claude and Codex review this pull request", "review this PR with Codex", or "two-agent PR review".
argument-hint: "[--secondary <harness>] <PR or MR link, number, or branch>"
compatibility: Requires Python 3.9 or later and the selected CLI. Use gh for GitHub or glab for GitLab. Authenticate the required CLIs.
license: MIT (see LICENSE)
---

# Duel Review

You are the primary agent and chair, regardless of the host. Read
`../duel-consult/SKILL.md` and follow "Select the secondary" and "Ask the
secondary" for every read-only call. The choices are `codex` (default),
`claude`, `agy`, `copilot`, and `opencode`. Stop on failure.

## Collect the change

If the calling skill supplies a local diff and description, use those and
skip the remote commands. Otherwise, use the link, number, or branch from
the user. Identify the host from the link or `git remote get-url origin`.
Ask if the host is unclear. Stop if the required CLI is missing or fails.

For GitHub, check `gh auth status`, then run these commands.

```sh
gh pr view <pr> --json title,body,author,baseRefName,headRefName
gh pr diff <pr> --patch
```

For GitLab, check `glab auth status`. Give `glab` the MR number or branch.
For a link, extract the number and add `-R <project URL>` to both commands.

```sh
glab mr view <mr> --output json --jq '{title, description, author: .author.username, target_branch, source_branch}'
glab mr diff <mr> --raw
```

## Review

1. Review the diff independently. Give each finding a path, line number,
   reason, and severity. Use `blocker` for a required fix before merge,
   `major` for a recommended fix, `minor` for a small improvement, and `nit`
   for style. Prioritize bugs, security, and correctness.
2. Send the same title, description, diff, relevant source, and review
   criteria to the secondary. Withhold your findings. If the diff is too
   large, identify any omitted sections and report the coverage limit.

   Pass the local checkout with `--repo`. If the calling skill supplied a local
   diff, use the current files. Otherwise, fetch the head commit of the change
   and pass it with `--rev`: `git fetch <remote> pull/<number>/head` for GitHub,
   or `git fetch <remote> merge-requests/<number>/head` for GitLab. Without a
   local checkout, include the callers of each changed function in the prompt.
3. Challenge false positives, missed issues, and incorrect severities.
   Accept valid findings. Send the full context, both reviews, and all
   challenges and responses so far in each round. Ask the secondary to
   withdraw incorrect findings, defend or revise the others, and report
   new issues or disagreements. Stop when the findings stabilize or after
   two rounds.
4. Report confirmed findings by severity with paths, line numbers, and
   reasons. Mark unresolved findings as contested and give both positions.
   Recommend approval, approval with minor comments, or changes. Present
   the review to the user or calling skill. Do not post it to the host.
