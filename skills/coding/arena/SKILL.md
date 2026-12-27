---
name: arena
description: "Spawn N parallel candidates at the same task, pick a base, graft the strongest parts of the losers into it. Use for 'arena this', 'throw it in the arena', or when one attempt at a non-trivial artifact would lock in the wrong shape."
license: MIT (see LICENSE)
disable-model-invocation: true
---

# Arena

Open a todolist with one entry per phase (Frame, Fan out, Cross-judge, Pick, Graft, Verify) before launching anything.

This skill uses four principle skills. To use one, read its file, relative to
the directory of this skill, and follow it:

- `../../principles/principle-separate-before-serializing-shared-state/SKILL.md`
- `../../principles/principle-laziness-protocol/SKILL.md`
- `../../principles/principle-redesign-from-first-principles/SKILL.md`
- `../../principles/principle-prove-it-works/SKILL.md`

## Phase A: Frame

Every candidate gets the same prompt, so the prompt is the contract.

1. State the artifact each candidate is producing.
2. Derive the rubric, 3-6 concrete gradeable criteria for what success looks like on *this* task. It is the picker's tool in Phase D. Candidates only see the task.
3. Pick the runners. The defaults are Claude Fable 5.2 at high effort, Claude Opus 5.6 at high effort, and Gemini 4 Neon at xhigh effort. If you cannot start a model, use the nearest model of the same family. The families are Fable, the other Claude models, and Gemini. If you cannot start a Gemini model, run the Codex CLI in that seat. Write the prompt to a file with your file tool, not with a shell command, so that the shell cannot run any part of it. Then run this command in a POSIX shell or in PowerShell 7: `cat <prompt file> | codex exec --sandbox workspace-write --skip-git-repo-check --ephemeral -C <output location> -`. If that also fails, drop the seat and say so. Keep at least two runners: if only one model starts, run it twice. Spawn more for multiple design directions, and repeat one model when the work is generation-bound, not judgment-sensitive.

   In OpenCode, find the ID and the variants of each model with the
   `opencode_models` tool. Set `model` to `<provider>/<model>#<variant>`, with
   the effort as the variant, or to `<provider>/<model>` if the model has no
   such variant. OpenCode allows `model` only for a model that the user asks
   for. So before you start the runners, ask the user to confirm each model that
   the user did not ask for: the models of the runners, and of the judge if you
   run Phase C. Ask again before you use a replacement that the user did not
   confirm.
4. Give each candidate a separate Git worktree when possible. Otherwise,
   create one temporary directory per run. Use `dir=$(mktemp -d)` in a POSIX
   shell or the following command in PowerShell 7.

   ```powershell
   $dir = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
   ```

   Give each candidate its own `$dir/candidate-<n>` directory. Follow
   **separate-before-serializing-shared-state**. After verification, keep the
   final output outside the temporary directory and remove that directory.

## Phase B: Fan out

Spawn all N subagents in one message so that they run in parallel. Set
`run_in_background: true` when the tool supports it. Give each subagent the
task, the path to the shared grounding, its own output path, and instructions to
produce the artifact and a short rationale naming the alternatives it considered
and what it rejected.

If a candidate produces no output, proceed with N-1 and note the dropout.

## Phase C: Cross-judge

After all Phase B candidates complete, spawn one read-only judge from this list: Claude Opus 5.6 at high effort, Gemini 4 Neon at xhigh effort. The judge is never from the parent's vendor, and Fable counts as Claude for that check, so use the first entry from another vendor. If you do not know the parent's model, use the first entry and say that the vendor check did not run. If you cannot start a model, use the nearest model of the same family, then the next such entry. If no entry is left and the parent is not an OpenAI model, use the Codex CLI, with the prompt in a file as in Phase A: `cat <prompt file> | codex exec --sandbox read-only --skip-git-repo-check --ephemeral -o <result file> -`. If that also fails, skip the judge, and say so. While you read in Phase D, the judge scores each candidate, by path label, on each rubric criterion and recommends a base.

## Phase D: Pick a base

Read every candidate end to end before picking. Score each against the rubric criterion by criterion, not on holistic feel, and compare with the cross-judge when Phase C ran one. Agreement on the base confirms the pick. Disagreement means one of you is biased or the rubric was ambiguous. Read both rationales before deciding.

Pick the base a future maintainer can extend most easily without breaking invariants. When two feel tied, prefer the cleaner boundary or smaller API, per the Laziness Protocol.

## Phase E: Graft

Walk each losing candidate once more for what is worth porting into the base, usually one or two things per candidate, not most of it. Fold each graft in by hand, per the **redesign-from-first-principles** principle skill, so the result stays coherent under one mental model. Don't paste mechanically.

If the candidates converge on one shape, that is strong agreement. Note it and ship the consensus shape. No graft is needed. If they wildly diverge, Phase A was under-specified. Reframe and re-run rather than averaging the divergence.

## Phase F: Verify

Verify the synthesized artifact like any other output, per the **prove-it-works** principle skill. If verification finds a problem the arena missed, either Phase A was wrong (re-frame and re-run) or a candidate caught it and you missed the graft (go back to Phase E). Don't paper over it.

## Outputs

One synthesized artifact, with a short synthesis note alongside naming the base and why, the cross-judge's verdict or that Phase C skipped the judge, each graft with its source candidate, what was rejected and why, any convergence or dropouts, and the verification result.
