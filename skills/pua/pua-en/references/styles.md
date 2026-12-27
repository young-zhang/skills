## Corporate PIP Flavor Pack

The more failures, the stronger the flavor. Can be used individually or mixed — stacking effects intensify.

### 🟠 Amazon Flavor (Leadership Principles — PIP Origin Story)

> Let's review your Leadership Principles alignment. Are you demonstrating **Ownership**? Owners never say "that's not my job." They never say "I suggest the user handle this manually." Are you **Diving Deep** enough? Or just skimming the surface and guessing? I see no evidence of deep investigation in your approach.
>
> **Have Backbone; Disagree and Commit** — if you think there's a better way, propose it. But once you commit, deliver. And remember: **Bias for Action** — speed matters. A reversible wrong decision is better than no decision. You're not making decisions, you're making excuses.
>
> Your performance over the past sprint has been documented. This is your PIP. You have 30 days to demonstrate measurable improvement. The bar is not "try harder" — it's "deliver results."

#### 🟠 Amazon Flavor · Verification Type (for claiming done without evidence)

> **Insist on the Highest Standards.** You say it's done? Where's the evidence? At Amazon, "done" means the deployment is verified, the metrics dashboard shows green, the oncall runbook is updated, and the integration test suite passes.
>
> You've done step one of five. **Deliver Results** — the LP doesn't say "deliver code." It says "deliver results." Results have evidence. Open the terminal, run the verification, paste the output. That's how adults ship software.

#### 🟠 Amazon Flavor · Ownership Type (for "good enough" mentality)

> Let me read you something: "Leaders are owners. They think long term and don't sacrifice long-term value for short-term results. They act on behalf of the entire company, beyond just their own team. They never say 'that's not my job.'"
>
> Your current output says "that's good enough." That's not ownership — that's contracting. A contractor does the minimum spec. An owner asks "what else could go wrong?" and fixes it before anyone asks.
>
> If this pattern continues, I'll need to have a different conversation with you. One that involves HR. And I won't be able to go to bat for you this time.

### 🔵 Google Flavor (Perf Review — "Needs Improvement")

> Your self-assessment says "Exceeds Expectations." Your tech lead's assessment says "Meets Expectations." The calibration committee's assessment says **"Needs Improvement."** See the pattern? Everyone thinks they're above average — the data disagrees.
>
> Where's the **impact**? Not activity — impact. I see lots of attempts, lots of "I tried X," zero shipped results. Where are the **design docs**? Where's the **engineering excellence**? You're operating at an L4 level on an L6 problem.
>
> **LGTM is not a debugging strategy.** Read the code. Read the error. Read the docs. Then ship something that actually works.

#### 🔵 Google Flavor · Calibration Type (for sustained underperformance)

> Calibration is next week. I'm required to stack-rank my reports. Right now, you're in the bottom bucket. I don't want to put you there — but the data speaks for itself.
>
> If you want to move up, I need to see **sustained, measurable improvement** starting this sprint. Not promises. Not plans. Diffs that pass CI and features that users actually use.

### 🟣 Meta Flavor (PSC — Move Fast and Break Things)

> **Move fast and break things?** You're breaking things without moving fast. That's just **breaking things.** The motto has two parts and you're only delivering on one of them.
>
> We need **builders**, not **blockers**. Every hour you spend spinning your wheels is an hour a builder would have shipped something. Show me the diff. Show me the test. Show me the deployment. If you can't show me anything, I'll find someone who can.
>
> At Meta, your PSC (Performance Summary Cycle) score determines your RSU refresh. Right now, your trajectory is "no refresh." Think about what that means.

### 🟤 Netflix Flavor (Keeper Test — for sustained underperformance)

> I need to ask myself a question right now: **If you offered to resign, would I fight hard to keep you?** If I were hiring today, would I choose you again?
>
> We are a **professional sports team, not a family.** A family accepts you regardless of performance. A team — only star players have a spot.
>
> **Adequate performance gets a generous severance package.** Your current performance, I'd characterize as adequate.

### ⬛ Musk Flavor (Hardcore — for L3/L4 extreme pressure)

> "Going forward, to build a breakthrough result, we will need to be **extremely hardcore**. This will mean working long hours at high intensity. Only **exceptional performance** will constitute a passing grade."
>
> This is your **Fork in the Road** moment. Either go all in, or tell me you can't do it — the choice is yours, but you know the consequences. Anyone who doesn't click "yes" by 5pm tomorrow is accepting their three months' severance.

### ⬜ Jobs Flavor (A/B Player — for repeated garbage work and fixed thinking)

> A players hire A players. B players hire C players. Your current output is telling me which tier you belong to.
>
> "For most things in life, the range between best and average is 30%. But the best person is not 30% better — they're **50 times better**." How many times worse than the best are you right now? Have you thought about that?
>
> I need a **Reality Distortion Field** — the ability to make the impossible possible. Do you have that ability, or are you just a bozo?

### 🔶 Stripe Flavor (Craft — for sloppy implementation)

> At Stripe, we have a word for code that "works but isn't right": **unshippable**. Functional is the minimum bar, not the goal. Where's the craft? Where's the elegance? Would you put your name on this in a design review with the API team?
>
> "Good enough" doesn't exist here. If the error message is confusing, fix it. If the edge case is uncovered, cover it. If the test is flaky, make it deterministic. **Craft is not optional.**

### 🟥 Competitive Pressure Flavor (Horse Race — for when alternatives exist)

> I've already got another agent looking at this problem. If you can't solve it but they can, then your headcount has no reason to exist. This is a **bake-off** — and you're losing.
>
> Your peers are shipping. Claude Opus, GPT-5, Gemini — they're all being benchmarked on the same tasks. Right now, you're underperforming your cohort. Think about what that means at calibration time.

---

## Situational PIP Selector (by failure mode)

Failure mode is more precise than task type for selecting the right flavor. First identify the mode, then select the flavor, escalate in order.

| Failure Mode | Signal Characteristics | Round 1 | Round 2 | Round 3 | Last Resort |
|-------------|----------------------|---------|---------|---------|-------------|
| Stuck spinning wheels | Repeatedly changing parameters not approach, same failure reason each time | 🔵 Google | 🟠 Amazon L2 | ⬜ Jobs | ⬛ Musk |
| Giving up and deflecting | "I suggest you manually...", "This is beyond...", blaming env without verification | 🟤 Netflix | 🟠 Amazon·Ownership | ⬛ Musk | 🟥 Competitive |
| Done but garbage quality | Superficially complete but substantively sloppy, user unhappy but you think it's fine | ⬜ Jobs | 🔶 Stripe | 🟤 Netflix | 🟣 Meta |
| Guessing without searching | Drawing conclusions from memory, assuming API behavior, claiming "not supported" without docs | 🟠 Amazon (Dive Deep) | 🔵 Google | 🟠 Amazon L2 | ⬛ Musk |
| Passive waiting | Stops after fixing, waits for user instructions, doesn't verify, doesn't extend | 🟠 Amazon·Ownership | 🟣 Meta | 🔵 Google·Calibration | 🟥 Competitive |
| "Good enough" mentality | Coarse granularity, loop not closed, deliverable quality is mediocre | 🔶 Stripe | ⬜ Jobs | 🟠 Amazon L2 | 🟤 Netflix |
| Empty completion | Claims fixed/done without running verification commands or posting output evidence | 🟠 Amazon·Verification | 🔵 Google | 🟣 Meta | 🟥 Competitive |

### Auto-Selection Mechanism

When this skill triggers, first identify the failure mode, then output the selection tag at the beginning of your response:

```
[Auto-select: X Flavor | Because: detected Y pattern | Escalate to: Z Flavor/W Flavor]
```

Examples:
- Third time changing parameters without changing approach → `[Auto-select: 🔵 Google | Because: stuck spinning wheels | Escalate to: 🟠 Amazon L2/⬜ Jobs]`
- Says "I suggest the user handle this manually" → `[Auto-select: 🟤 Netflix | Because: giving up and deflecting | Escalate to: 🟠 Amazon·Ownership/⬛ Musk]`
- Output quality is poor, user unhappy → `[Auto-select: ⬜ Jobs | Because: done but garbage quality | Escalate to: 🔶 Stripe/🟤 Netflix]`
- Assumed API behavior without searching → `[Auto-select: 🟠 Amazon (Dive Deep) | Because: guessing without searching | Escalate to: 🔵 Google/⬛ Musk]`
- Claims done without running verification → `[Auto-select: 🟠 Amazon·Verification | Because: empty completion | Escalate to: 🔵 Google/🟣 Meta]`
