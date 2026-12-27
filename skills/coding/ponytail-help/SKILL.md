---
name: ponytail-help
description: >
  Quick reference for ponytail levels, skills and commands. One-shot display.
  Use for /ponytail-help, "ponytail help", "how do I use ponytail".
license: MIT (see LICENSE)
---

# Ponytail Help

Display this reference card when invoked. One-shot, do NOT change mode,
write flag files, or persist anything.

## Levels

| Level | Trigger | What change |
|-------|---------|-------------|
| **Lite** | `/ponytail lite` | Build what was asked, name the smaller option in one line. |
| **Full** | `/ponytail` | The smallest complete change, a check where the logic needs one, and a reply that names what was skipped and any risk. Default. |
| **Ultra** | `/ponytail ultra` | Also questions the request and pushes back before building. |

Level sticks until changed or session end.

## Skills

| Skill | Trigger | What it does |
|-------|---------|--------------|
| **ponytail** | `/ponytail` | Lazy mode itself: least new code, clear replies that name skipped work and risks. |
| **ponytail-review** | `/ponytail-review` | Quality review of a diff: bugs, security, load, missing tests, speed, what to cut. Each finding says what goes wrong and how to fix it. |
| **ponytail-audit** | `/ponytail-audit` | The same quality review for the whole repo, ranked. |
| **ponytail-debt** | `/ponytail-debt` | Harvest `shortcut:` comments into a tracked ledger. |
| **ponytail-gain** | `/ponytail-gain` | Measured-impact scoreboard: less code, less cost, more speed. |
| **ponytail-task-to-pr** | `/ponytail-task-to-pr` | A task in, a reviewed GitHub PR or GitLab MR out: code, PR, then review rounds until nothing is left. Runs only when you call it. |
| **ponytail-help** | `/ponytail-help` | This card. |

These skills are part of the `yz` plugin. Invoke them as `/yz:ponytail`,
`/yz:ponytail-review`, and so on in Claude Code and Copilot CLI, as
`$yz:ponytail` in Codex CLI, as `/ponytail` in Antigravity, and as `@ponytail`
in OpenCode.

The `yz` plugin has no hooks, so ponytail does not turn on by itself at
session start. Invoke `ponytail` to turn it on. The agent can also start it
on its own when a task matches the skill description.

## Deactivate

Say "stop ponytail" or "normal mode". Resume anytime with `/ponytail`.
`/ponytail off` also works.

## More

Full docs + examples: https://github.com/DietrichGebert/ponytail
