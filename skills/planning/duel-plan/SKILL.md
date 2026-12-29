---
name: duel-plan
description: Use for a two-agent plan or a debate about a complex change. The primary and secondary agents draft plans independently and resolve differences before implementation. Use for requests such as "duel plan", "plan this with Codex", "have Claude and Codex argue out a plan", "co-plan this", or "two-agent plan". Use duel-consult for a single opinion.
argument-hint: "[--secondary <harness>] <task>"
compatibility: Requires Python 3.9 or later and the selected CLI, installed and authenticated.
license: MIT (see LICENSE)
---

# Duel Plan

You are the primary agent and chair, regardless of the host. Read
`../../coding/duel-consult/SKILL.md` and follow "Select the secondary" and
"Ask the secondary" for every read-only call. The choices are `codex`
(default), `claude`, `agy`, `copilot`, and `opencode`. Stop on failure.

Do steps 1 to 4 before you turn on plan mode.

1. Draft your own plan first. Include steps, files, decisions, and risks.
2. Send the task, constraints, and relevant source to the secondary. Ask for
   an independent plan with the same details. Withhold your own plan.
3. Debate for at most two rounds. Compare the plans, explain the risks,
   and revise your position where the evidence supports a change. Send the
   task, source, both plans, and all critiques and responses so far each
   time. Ask the secondary to defend or revise its plan and identify any
   remaining disagreements. Stop early when both sides agree.
4. Combine the plans into one set of steps, files, decisions, and risks.
   For each unresolved point, mark it as contested and give both positions.
5. Present the plan and wait for user approval before implementation.
