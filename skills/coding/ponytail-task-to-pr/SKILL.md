---
name: ponytail-task-to-pr
description: >
  Turns a task into a GitHub PR or a GitLab merge request (MR), then reviews
  and fixes it until nothing is left: worktree, branch, code, tests, PR, and
  up to 10 review rounds, each with a fresh ponytail-review agent that posts
  inline comments, which get fixed, answered and resolved. Pushes and posts on
  GitHub or GitLab, so run it only when the user calls /ponytail-task-to-pr by
  name, never on your own. Accepts a ticket URL or ID, plain text, or the task
  discussed in the chat, or a PR or MR link to continue an open PR or MR.
license: MIT (see LICENSE)
disable-model-invocation: true
---

# Task to PR

Take one task from request to a clean, reviewed PR. Leave the PR open for
the user to merge.

Needs git, a GitHub repo with the `gh` CLI signed in or a GitLab repo with
the `glab` CLI signed in, and the `ponytail-review` skill, which ships with
ponytail. For a GitLab repo, also follow "GitLab merge requests" at the end:
it gives the `glab` command for each `gh` command below.

## 1. Get the task

- Argument is a link to an open PR: continue that PR, open no new one. The
  task is what is still open on it. Read it with `gh pr view <n>` and
  `gh pr view <n> --comments`. When its output goes to a pipe or a file,
  `gh` with `--comments` prints only the comments, not the description.
  Step 2: work on the PR's branch, in the worktree that already has it
  (`git worktree list`), else in a new worktree; create no branch. Skip
  step 3. Step 4: fill the decisions list from findings already rejected on
  the PR, start the round counter one past the highest
  `ponytail-review (round N)` there, do 4b and 4c first, then go on with 4a.
- Argument is a URL or ticket ID: read the ticket. GitHub issue:
  `gh issue view <n>` and `gh issue view <n> --comments`, for the same
  reason. Any other system (BrainJar, Notion, Linear,
  Jira, ...): use the connector or MCP tool for it. No tool for that system:
  ask the user to paste the ticket text. Never guess ticket content.
- Argument is plain text, or there is no argument: the task is that text plus
  what was discussed in the conversation.
- Restate the task in one or two sentences and give the plan in plain words.
  Say that the plan includes pushing the branch, opening the PR, publishing
  reviews, and replying to and resolving comments on GitHub. Wait for the
  user's go, then carry out the approved workflow. Ask before expanding its
  scope.

## 2. Worktree and branch

- When you continue a PR, use the worktree and branch that step 1 gives,
  and create no branch. The rest of this step is for a new PR.
- Run `git fetch origin <default branch>`. Reuse the current checkout if it
  is a linked worktree that holds no other work: both commands succeed,
  `git status --porcelain` prints nothing, and
  `git log --oneline origin/<default branch>..HEAD` prints no commits.
  Compare the absolute paths from
  `git rev-parse --path-format=absolute --git-dir --git-common-dir`.
  Different paths identify a linked worktree.
- Otherwise create a worktree from the up-to-date default branch: with your
  host's worktree tool if it has one, else `git worktree add`. If your host
  can link a worktree or PR to the chat (Codex desktop: `create_attachment`),
  do it.
- Create a feature branch from `origin/<default branch>`. Follow the repo's
  branch naming if it has one, else `feat/<ticket-id>-<short-slug>` or
  `fix/<short-slug>`.

## 3. Implement and open the PR

- Implement the task. Run the tests and linters the repo has. Gate on exit
  code.
- Commit, push, and open the PR with
  `gh pr create --title "<title>" --body-file "<file>"`.
  Follow the repo's PR template. Include what changed, why, how it was tested,
  and a link to the ticket if there is one.

## 4. Review loop

Keep a round counter, starting at 1, and a list of **decisions**: findings
you rejected, each with the reason.

### 4a. Review (fresh agent)

Each round, start a NEW agent that has not seen this conversation, so it
reviews with fresh eyes, and wait for its answer:

- Claude Code: the Agent tool, general-purpose, not a fork.
- Codex: `spawn_agent` with `fork_turns="none"`.
- Another host with sub agents: its sub agent tool, without the conversation.
- No sub agents: a new headless run of your agent CLI with the prompt below
  (for example `claude -p` or `codex exec`). If that is not possible either,
  review it yourself from the diff only, and say in the report that the
  review was not independent.

Its prompt:

> Review PR `<url>`. The code is checked out at `<worktree path>`. This is
> review round `<N>`. Change no code. The user approved posting this review
> on the PR.
> 1. Apply the `ponytail-review` skill to the PR: load it with your skill
>    tool, or read `<path of ponytail-review/SKILL.md, in the same skills
>    folder as this skill>`.
> 2. These decisions are already made. Do not report them again unless you
>    have a new concrete case: `<decisions list, or "none">`.
> 3. Post all findings as ONE GitHub review with event `COMMENT`: write the
>    JSON `{"event":"COMMENT","body":"...","comments":[{"path":"...","line":N,"side":"RIGHT","body":"..."}]}`
>    to a temp file and run
>    `gh api 'repos/{owner}/{repo}/pulls/<n>/reviews' --input <file>`.
>    One inline comment per finding, on the line it is about. `side` is
>    `RIGHT` for an added or unchanged line and `LEFT` for a removed line.
>    For a range, also give `start_line` and `start_side`. Every comment
>    body starts with
>    `**ponytail-review (round <N>): <Must fix|Should fix|Nice to have>**`
>    and then has the four parts of the finding.
> 4. GitHub rejects the whole review if one comment sits on a line that is
>    not part of the PR diff. Check each line against `gh pr diff <n>`. A
>    finding outside the diff goes on the nearest changed line it belongs
>    to, or into the review body.
> 5. No findings: post a review with only the body
>    `ponytail-review (round <N>): no findings.`
> 6. Answer with the number of findings per group and the review URL.

### 4b. Collect everything open

Collect review threads, review bodies, and PR comments from all authors, not
only the review agent's.

```bash
gh api graphql --paginate -F owner='{owner}' -F repo='{repo}' -F pr=<n> -f query='
query($owner:String!,$repo:String!,$pr:Int!,$endCursor:String){repository(owner:$owner,name:$repo){pullRequest(number:$pr){
  reviewThreads(first:100,after:$endCursor){pageInfo{hasNextPage endCursor}
    nodes{id isResolved isOutdated path line
      comments(first:100){nodes{author{login} body url}}
      lastComment:comments(last:1){nodes{author{login} body}}}}}}}'
gh api --paginate 'repos/{owner}/{repo}/pulls/<n>/reviews'
gh api --paginate 'repos/{owner}/{repo}/issues/<n>/comments'
gh api user --jq .login
```

The first command gets every review thread, with the first 100 comments of
each and its last comment (`lastComment`). The next two get every review
body and every plain PR comment; there the author is `user.login`. The last
one prints your own login.

- Unresolved `reviewThreads`: every one needs an answer, except a human
  thread whose last comment is already your answer that rejects the finding
  (step 4c leaves such a thread open). A human thread with your `Fixed in`
  answer that is still open only needs to be resolved.
- Review bodies and plain PR comments: every one that asks for something and
  that you have not answered yet.
- A comment is from the review agent only if its body starts with
  `**ponytail-review` and its author is your own login: the review agent
  posts with your account. Everything else is from a human or another tool.

### 4c. Judge, fix, answer, resolve

For each open item decide one of:

- **Real issue:** fix it at any review severity: must fix, should fix and
  nice to have all get fixed.
- **False positive:** the reviewer is wrong. Prove it with a concrete case
  from the code.
- **Intended:** a product or design decision the reviewer did not know
  (from the ticket, the conversation, the repo docs, earlier PRs).

Do not accept a finding just because it was written down, and do not reject
one just because it is extra work. Cannot tell if something was intended:
ask the user this one question, keep working on the rest.

Then, in this order:

1. Run tests, commit, push. Normal commits, no force push, so comments stay
   on their lines.
2. Answer EVERY item on GitHub, in plain English:
   - fixed: `Fixed in <short sha>: <what changed>.`
   - false positive or intended: the reason in one or two sentences.

   Thread reply:
   ```bash
   gh api graphql -f id='<thread id>' -F 'body=@<file>' -f query='mutation($id:ID!,$body:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$id,body:$body}){comment{url}}}'
   ```
   Review body or plain PR comment (cannot be resolved, only answered):
   write the point and the answer to a file and run
   `gh pr comment <n> --body-file "<file>"`.
3. Resolve the thread:
   ```bash
   gh api graphql -f id='<thread id>' -f query='mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}'
   ```
   One exception: a thread from a **human** that you rejected (false
   positive or intended) gets the answer but stays OPEN, so the person can
   answer back. Threads you fixed, and all review agent threads, get
   resolved.
4. Add every rejected finding to the decisions list.

### 4d. Again or done

- Done when the review agent of the last round reported no findings AND the
  only unresolved threads are human threads you answered and left open.
- Otherwise, if the round counter is below 10: round counter plus 1, back
  to 4a.
- Otherwise, after round 10: stop, also when you fixed every finding of
  round 10. Tell the user what is left, or that no review has checked the
  fixes of round 10, and ask if you should run more rounds.

## 5. Report

PR link, number of rounds, what was fixed, what was rejected and why,
which human threads are still open and waiting for an answer, and that
the PR is open for the user to merge.

## GitLab merge requests

For a GitLab repo, read "GitHub" as "GitLab" and "PR" as "merge request
(MR)" in the steps above, and use the `glab` commands below in place of the
`gh` commands.

Pick the platform before step 1 from the host of the `origin` remote of the
repo (`git remote get-url origin`), or from the link when the argument is a
link to an open PR or MR. GitHub uses `gh`. GitLab (gitlab.com or a
self-hosted GitLab) uses `glab`. If the host is not clear, ask the user. A
ticket link does not pick the platform: read a GitHub issue with
`gh issue view` and a GitLab issue with
`glab issue view <issue number or url> --comments`, whatever the platform of
the repo.

- `<n>` is the MR number, which the GitLab API calls the IID. Take the host,
  the project path, and `<n>` from the MR URL,
  `https://<host>/<project path>/-/merge_requests/<n>`: the link the user
  gave, or the URL that `glab mr create` prints in step 3. `<project URL>` is
  `https://<host>/<project path>`. `<project>` is the project path with each
  `/` written as `%2F`, for example `group%2Fsub%2Frepo`.
- Run every `glab` command in the worktree. Pass `-R <project URL>` to each
  `glab mr` command and `--hostname <host>` to each `glab api` command, so
  that `glab` does not take the project or the host from another remote.
- Step 1: read an open MR with `glab mr view <n> -R <project URL> --comments`.
- Step 3: write the description to a file and open the MR in the project
  that it targets, usually the project of the `origin` remote. If the repo
  has more than one remote and the target is not clear, ask the user. Run
  `glab mr create -R <target project URL> --title "<title>" --description-file "<file>" --target-branch <default branch> --yes`.
  If the branch is in a fork of the target project, also pass
  `--head <fork project path>`. If the repo has MR templates in
  `.gitlab/merge_request_templates/`, follow the one that fits.
- Step 4a: in the agent's prompt, write "MR" for "PR", fill in `<host>`,
  `<project>`, and `<project URL>`, and replace items 3 to 6 with these:

  > 3. Run every `glab` command in `<worktree path>`. Post each finding as
  >    its own diff thread. First read the diff versions:
  >    `glab api --hostname <host> projects/<project>/merge_requests/<n>/versions`.
  >    The first entry is the latest. For each finding, write the JSON
  >    `{"body":"...","position":{"position_type":"text","base_sha":"<base_commit_sha>","start_sha":"<start_commit_sha>","head_sha":"<head_commit_sha>","old_path":"...","new_path":"...","new_line":N}}`
  >    to a temp file and run
  >    `glab api --hostname <host> --method POST projects/<project>/merge_requests/<n>/discussions --input <file>`.
  >    Give `new_line` for an added line, `old_line` for a removed line, and
  >    both for an unchanged line. Every body starts with
  >    `**ponytail-review (round <N>): <Must fix|Should fix|Nice to have>**`
  >    and then has the four parts of the finding. Then post a summary of
  >    the review as one MR comment: write it to a temp file and run
  >    `glab api --hostname <host> --method POST projects/<project>/merge_requests/<n>/notes -F body=@<file>`.
  > 4. GitLab rejects a thread whose line is not part of the MR diff. Check
  >    each line against `glab mr diff <n> -R <project URL> --raw`. A
  >    finding outside the diff goes on the nearest changed line it belongs
  >    to, or into the summary comment. If GitLab still rejects a thread,
  >    put its finding into the summary comment.
  > 5. No findings: post only the summary comment
  >    `ponytail-review (round <N>): no findings.`
  > 6. Answer with the number of findings per group and the MR URL.

- Step 4b: collect all discussions with
  `glab api --hostname <host> --paginate projects/<project>/merge_requests/<n>/discussions`.
  Skip notes with `"system": true`. A discussion with
  `"individual_note": false` is a thread. It is unresolved when one of its
  notes has `"resolvable": true` and `"resolved": false`. A discussion with
  `"individual_note": true` is a plain MR comment. The author of a note is
  `author.username`. Your own username is `username` in the output of
  `glab api --hostname <host> user`.
- Step 4c: write each answer to a file. Reply in a thread with
  `glab api --hostname <host> --method POST projects/<project>/merge_requests/<n>/discussions/<discussion id>/notes -F body=@<file>`.
  Answer a summary or a plain MR comment with a new MR comment:
  `glab api --hostname <host> --method POST projects/<project>/merge_requests/<n>/notes -F body=@<file>`.
  Do not reply in its discussion: a reply turns the comment into a thread.
  Resolve a thread with
  `glab api --hostname <host> --method PUT projects/<project>/merge_requests/<n>/discussions/<discussion id> -F resolved=true`.
