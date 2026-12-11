# Upstream

This skill is copied from the `tailscale` skill by Tailscale Inc & contributors.

- Repository: <https://github.com/tailscale/tailscale-skill>
- Source path: `skills/tailscale/SKILL.md`
- Commit: `4f05d353efc56962546aa26ccc59bb08ca699ad1` (2026-07-09)
- License: BSD-3-Clause. The upstream license text is in `LICENSE` in this
  directory. It is copied from `LICENSE` at the upstream repository root. The
  upstream skill directory has no license file.
- Checkout key: `UPSTREAM_TAILSCALE_TAILSCALE_SKILL`. Set it in `.env` to the
  path of a local checkout of the repository. See `.env.example`.

## Changes

- `SKILL.md`: added the frontmatter line `license: BSD-3-Clause (see LICENSE)`.
  The rest of the file is unchanged.
- `references/cli.md`, `tailscale serve`: the examples use the syntax of
  client 1.52 and later (`--bg`, `--set-path`, `--tcp`,
  `--tls-terminated-tcp`, `--https=443 ... off`) in place of the older form
  `tailscale serve https / http://localhost:3000`. Added one paragraph after
  the examples on the syntax version and on `--bg`. Source:
  <https://tailscale.com/docs/reference/tailscale-cli/serve>.
- `references/cli.md`, `tailscale funnel`: the example is
  `tailscale funnel --bg 3000` in place of
  `tailscale funnel https / http://localhost:3000`, for the same reason.
- `references/cli.md`, `tailscale cert`: the text says that the files are not
  renewed automatically and expire after 90 days. Upstream says that they are
  renewed automatically. Source: the `cert` section of
  <https://tailscale.com/docs/reference/tailscale-cli>.
- `references/access-control.md`, SSH rules: the actions are `accept` and
  `check`, with a sentence that there is no `deny` action. Upstream also lists
  `deny`, which policy validation rejects. Source: the SSH `action` section of
  <https://tailscale.com/docs/reference/syntax/policy-file>.
- `references/access-control.md`, targets and selectors: `autogroup:self`
  means the source user's own devices, not tagged devices. Upstream says "same
  device". Source: the autogroups table of the same page.
- `references/device-management.md`, rollout step 6 (MDM): users sign in on
  their own devices, and tagged auth keys are only for devices that no user
  owns. Upstream recommends tagged auth keys for all managed devices. A tag
  removes the user identity of a device, so a tagged laptop keeps its access
  after its user is removed. Source:
  <https://tailscale.com/docs/features/tags>.
- Not copied: the upstream `README.md` at the repository root. It is not part
  of the skill directory.
