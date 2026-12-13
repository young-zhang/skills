# Upstream

This skill is copied from the `ponytail-task-to-pr` skill of the Ponytail
plugin by DietrichGebert.

- Repository: <https://github.com/DietrichGebert/ponytail>
- Source path: `skills/ponytail-task-to-pr/SKILL.md`
- Commit: `5cc61361772831d090f2f4c37129580d3be692ff` (2026-12-13)
- License: MIT. The upstream license text is in `LICENSE` in this directory. It
  is copied from `LICENSE` at the root of the upstream repository. The upstream
  skill directory has no license file.
- Checkout key: `UPSTREAM_DIETRICHGEBERT_PONYTAIL`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: MIT (see LICENSE)`.
- `SKILL.md`: added support for GitLab merge requests through the `glab` CLI.
  Upstream supports only GitHub pull requests through `gh`. The commands were
  checked with glab 1.136.0 and the GitLab discussions API
  (<https://docs.gitlab.com/api/discussions/>).
  - `description`: names GitLab merge requests, says that the skill posts on
    GitHub or GitLab, and accepts an MR link.
  - The "Needs" paragraph: a GitHub repo with `gh`, or a GitLab repo with
    `glab`, and a pointer to the new section.
  - Added the section "GitLab merge requests" at the end of the file. It
    picks the platform from the host of the `origin` remote, or from the link
    to an open PR or MR, but not from a ticket link. It gives the `glab`
    command for each `gh` command in steps 1, 3, 4a, 4b, and 4c. The host and
    the project come from the MR URL. Each `glab mr` command gets
    `-R <project URL>`, and each `glab api` command gets `--hostname <host>`
    and the URL-encoded project path, not the `:fullpath` placeholder.
    Otherwise `glab` can take the project or the host from another remote of
    the repo, for example in a fork setup. Step 3 opens the MR with an
    explicit target project (`-R`), and with `--head` when the branch is in a
    fork. It uses `glab mr create --description-file`, because in
    PowerShell `--description "$(cat <file>)"` joins the lines of the
    description. In step 4a, the review agent posts each finding as its
    own diff thread with a `position` from the MR `versions` endpoint, then
    one summary comment. GitLab has no single review call with inline
    comments, as GitHub does. In step 4b, a discussion with
    `"individual_note": false` is a thread, and one with
    `"individual_note": true` is a plain comment. In step 4c, a plain comment
    gets a new MR comment as its answer, because a reply in its discussion
    turns it into a thread.
- `SKILL.md`: fixed problems in the upstream text that a review of the import
  found.
  - Step 1 reads an open PR with `gh pr view <n>` and
    `gh pr view <n> --comments`, and a GitHub issue with `gh issue view <n>`
    and `gh issue view <n> --comments`. Upstream uses only the `--comments`
    form. When its output goes to a pipe or a file, that form prints only the
    comments, so the agent gets no description. Checked with gh 2.106.1.
    `glab mr view --comments` and `glab issue view --comments` print the
    description too (glab 1.136.0), so the GitLab commands stay as they are.
  - Step 2 first fetches the default branch, then reuses the current linked
    worktree only when it holds no other work: no uncommitted changes, and no
    commits that are not on `origin/<default branch>`. Upstream reuses any
    linked worktree, so unrelated changes or commits can end up in the new
    PR. The feature branch starts from `origin/<default branch>`, so a
    reused worktree that is behind the default branch does not matter.
  - Step 2 starts with the case of a PR that the skill continues: use the
    worktree and branch from step 1, and create no branch. Upstream step 2
    says "Always create a feature branch", which contradicts step 1.
  - Step 3 opens the PR with `gh pr create --title "<title>" --body-file
    "<file>"`. Upstream gives no title. Without a terminal, `gh pr create`
    cannot prompt for one and fails (gh 2.106.1 help: "Use `--title` and
    `--body` to skip this").
  - Step 4a, review prompt, item 3: `side` is `RIGHT` for an added or
    unchanged line and `LEFT` for a removed line, and a range also gives
    `start_line` and `start_side`. Upstream always uses `RIGHT` and gives no
    `start_side`. Then a comment on a removed line either fails, and GitHub
    rejects the whole review, or lands on the line with the same number in
    the new file. Source:
    <https://docs.github.com/en/rest/pulls/comments#create-a-review-comment-for-a-pull-request>.
  - Step 4a, review prompt, item 3: the `gh api` endpoint is in single
    quotes, `'repos/{owner}/{repo}/pulls/<n>/reviews'`. PowerShell parses
    an unquoted `{owner}` as a script block, so the upstream command fails
    there. `gh` still fills in `{owner}` and `{repo}`.
  - The rest of `SKILL.md` is unchanged.
- Added `agents/openai.yaml` with `allow_implicit_invocation: false`. Codex CLI
  ignores the `disable-model-invocation` frontmatter field, so without this file
  Codex could start the skill on its own. With it, the skill runs only when
  invoked, as upstream intends.
- Not copied: the upstream plugin manifests and marketplace files, the
  Gemini CLI command `commands/ponytail-task-to-pr.toml` and the OpenCode
  command `.opencode/command/ponytail-task-to-pr.md` (each one a prompt that
  tells the agent to follow `SKILL.md`), the copy of the skill in
  `.openclaw/skills/`, `skills/plugin.json`, the Node.js hooks in `hooks/`, the
  benchmarks, and the tests. The `yz` plugin manifests in this repository
  package the skill instead. `SKILL.md` refers to the `ponytail-review` skill,
  which is in `skills/coding/ponytail-review/`. That is the same group folder,
  so the path that the review prompt gives ("in the same skills folder as this
  skill") is correct.
