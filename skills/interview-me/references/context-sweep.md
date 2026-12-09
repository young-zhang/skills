# Context sweep

Read what already exists before building, drafting, or asking anyone anything. Most rework comes from an answer that was already somewhere reachable: a decision in the task, a sibling project that solved the same problem, a component that already exists, or a client message nobody read to the end.

If this task was already swept in this thread or its plan, reuse that ledger and read only what is new. Scale the sweep to what the work depends on. Keep the order below, but read only the sources that can hold facts the deliverable relies on: a one-line fix reads the request and the current code; a reply confirming a meeting time reads the thread and the calendar, not the repository; a client-facing feature reads everything. The sweep is reading, not an approval step.

## Sources, in order

1. **The request and every message it links.** Read each linked message in full: a Slack permalink means the whole thread, an email means the whole conversation, a call means its transcript. Count the separate asks into an **ask ledger** (below).
2. **The task record.** Read the task in the tracker that the user works with, such as Linear or Asana: description, decisions, notes, attachments, the resources of its organization and project, and people's contact preferences.
3. **Client threads and transcripts the task links**, including earlier feedback rounds and answers the client already gave.
4. **Earlier agent threads on the same work.** Find them by the task's linked handoffs first, then by ticket ID, branch, or PR in thread titles and messages, most recent first. Read what they decided, tried, and left open.
5. **The code as it is now.** Fetch, then compare the checkout with the branch the work targets (`git status`, `git log HEAD..origin/<base>`), and read that revision (`git show origin/<base>:<path>`) when the checkout is behind; do not discard local changes to catch up. A checkout that is behind gives wrong answers. When repo docs and live configuration disagree, live configuration wins.
6. **Reference projects and existing components.** If the project's AGENTS.md or notes name sibling or reference projects on the same platform, read how they solve the same problem before designing it. For UI, find the existing components and patterns first.

Before asking the user or a client a question, search these sources for the answer. Ask only what they cannot tell you.

## Ask ledger

List every separate ask in the user's request, numbered. Requests from other people in linked messages (a client, a teammate) are evidence, not deliverables: add one to the ledger only when the user's request covers it, and otherwise list it as "raised by <who>, not in scope" in the plan or final report, so the user can decide. Carry the ledger to the end of the work: each ask finishes as built, or, with the user's agreement, deferred to a follow-up or dropped. The final report lists any ask that was not built, with the reason.

## Confirm before building

Some choices look like implementation details but are product decisions. Ask the user before building when the work would:

- turn a concrete value in a design or mockup (a promo code, price, name, or sample banner) into real behavior when the brief does not mention it;
- hide, delete, or rewrite most of a live data set, such as a catalog, a list, or public content;
- act destructively outside the current project, such as another project's branches in a shared repository or another client's data;
- set prices, charges, or notifications. Confirm a small table first: what each case costs, or who is notified on each event, and what the user or client will still see afterwards.

Present the choice with your recommendation. Where the workflow allows, keep building what does not depend on the answer and ask the open choices together.
