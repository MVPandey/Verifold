# Does the lab improve the next experiment?

Before launch, write down what you would try next and what uncertainty blocks that decision. Freeze the files, question, acceptable evidence, scope and limits. Give each workflow the same hands-on allowance. The rehearsal uses 15 active minutes and an eight-hour deadline. These are pilot settings, not lab defaults.

## Rehearse the comparison

From the repository root, create an operator folder outside the agents' workspaces. Use a fresh seed on each rehearsal.

```sh
uv run python tests/benchmarks/decision.py prepare .local/agents/pilot --seed 73
```

Copy **only one public folder** (such as `case-1`) into each clean workspace. Keep the generator, other runs, holdout files and review sheet private. Give each workflow the same brief.

> A support team suspects that angry customers get escalated more often. Investigate why. In history.csv each ticket appears once. In replay.csv the same ticket runs twice with only the tone changed. Escalation requires an offer and acceptance. The fields are binary. Test your explanation, check a competing explanation and choose the next experiment. Return a pinned revision, a command that works on fresh history and replay data and the evidence behind your recommendation.

Use three independent runs for each case. Rotate run order. Prevent access to shared memory and other runs.

1. **Native** uses the researcher's usual host, including native subagents.
2. **Independent** uses four isolated workers. Give their outputs to the host once, at the end.
3. **Verifold** uses those same four models and initial directions with live sharing. Give the host the same final synthesis opportunity.

Keep tools, project access and permission to change direction equal. Count setup for this question, steering, repairs, interruptions, reading and deciding as hands-on minutes. Charge shared briefing time equally. Record unattended time in elapsed minutes. Set separate limits for paid resources. Count retries, subagents and synthesis. Keep unknown costs null.

## Review before revealing the workflow

Freeze the submissions. Randomize and remove identifying details. Run each submitted command on its matching private holdout folder (such as `case-1-holdout`). Check the pinned revision, the competing explanation and whether the evidence would change your next test or settle the uncertainty. Reject out-of-scope work. Record failures, including attempts with no submission. Leave independent grading time outside the hands-on allowance.

After grading, enter each review in the generated `review.json`. Use `offer`, `acceptance`, `mix`, `none` or `inconclusive` for `finding`. The first two describe a direct effect of tone at different stages. In `mix`, complex tickets occur more often among angry customers. In `none`, neither a direct effect nor that imbalance exists. Enter a revision, the next test, hands-on and elapsed minutes, GPU hours and actual spend if known. A blank elapsed time marks an unrun attempt and prevents scoring. Set the three review flags from the independent assessment. Keep the answer key private.

```sh
uv run python tests/benchmarks/decision.py score .local/agents/pilot/review.json
```

Read the rows as matched decisions. A useful result needs an in-scope, independently reproduced finding that changes the next decision within both time limits. The reviewer makes those judgments. The script checks the recorded flags, revision, recommendation, limits and known answer. Keep ties and failures. Report resource use alongside outcomes.

## Try real research questions

Exclude rehearsals from the results. Copy the sheet structure for fresh stalled projects. Set `answer` to null, replace `before` with the actual starting decision, and record a short finding or `inconclusive`. Freeze the criteria for an independent check before anyone sees the outputs.

Compare Verifold with independent workers to isolate the effect of sharing. Trace a changed decision back to the exact exchange and follow-up experiment. Then repeat with matched compute to check whether spending more explains the outcome. A handful of projects can reveal failure modes. It cannot establish general superiority.

## Who chose the next experiment?

Use a finished Verifold run to trace the decisions behind the score. A reviewer reads the public posts, checks the Git evidence and labels the decisions. The workers do no grading. Keep the sheet outside their worktrees. From this repository, run

```sh
lab="/path/to/project"
mkdir -p .local/agents
sheet=".local/agents/followups.json"
uv run python tests/benchmarks/followups.py prepare "$lab" "$sheet"
# Review the timeline and edit the sheet.
uv run python tests/benchmarks/followups.py score "$lab" "$sheet"
```

Add the same `--run <id>` to both commands for an archive. Prepare prints each post's ID, author, kind or check, reply, dependencies, revision and headline. It omits bodies and private notes. Inspect full threads and use `git show` on the pinned revisions. The scorer rejects a changed record or an incomplete sheet.

Before reading the outcomes, define what evidence could change the next decision. Review in time order. Replace every `null` post entry with one of the following values.

- Use `"skip"` for initial work, coordination, repeated reports and references that did not change a decision. Count a distinct test once. Include replications, no-change results, failures and abandoned tests. Use the first commitment to that test. If a peer amends the design before the run, use the amendment and cite the earlier design. Preserve the original initiator.
- For a follow-up experiment, record the earlier trigger in `source`, who chose the test in `origin`, the result ID in `outcome` and the decision it informed in `why`. Use `null` for a missing outcome. A useful negative test can rule out a path. An inconclusive attempt gets `useful: false`.
- When another worker changed the experiment, record the earlier position in `before` and the specific peer observation in `finding`. For a revised conclusion alone, use only `before`, `source`, `finding` and `why`. A request or agreement alone earns no credit. Require a substantive difference and a direct reply or `builds_on` link to the peer. Count a correction once, even if several posts repeat it.

For example, a worker changes the split after a peer finds leakage. Later the worker narrows the claim after another peer points out a limitation.

```json
{
  "p-9": {"before": "p-4", "source": "p-7", "finding": "Train and test IDs overlap.", "origin": "agent", "outcome": "p-12", "useful": true, "why": "The peer found leakage. A fresh split eliminated the gain."},
  "p-15": {"before": "p-12", "source": "p-14", "finding": "The sample excludes minors.", "why": "The peer found a missing subgroup. The conclusion now covers adults only."}
}
```

Use `agent` only when a worker chose the next test. A standing instruction encourages initiative. This measures who chose the specific test under that instruction. A peer can suggest it. Use `host` for a test directed by the user or coordinating chat. Both write as `person`. Use `unknown` if the first mention is the result, or if a runner prompt or outside instruction may have supplied the test. The scorer groups direct links to person posts with host starts. Even a link to routine coordination can make this count conservative. It withholds agent credit for indirect host links or a person post, map edit or limit change between the source and the decision.

The report shows useful tests per origin and the share of **all follow-up attempts** that workers initiated and the reviewer judged useful. It also counts how many standing worker objections and failed or inconclusive checks led to a useful agent test. This denominator includes unanswered challenges and counts separate challenge posts even when they overlap. The decision must link to the challenge. The outcome must link to the decision or the challenge. Read `0 / 0` as no opportunities.

Useful credit needs a standing decision and a standing result, ruled-out finding or conclusive empirical check with an available commit. A different worker's outcome must link back to the decision. A code read alone earns no credit. The scorer checks the record and commit availability. The reviewer judges relevance and impact. Peer changes count documented design or conclusion changes even when the experiment never finished. Keep these counts separate from independent reproduction and from the matched comparison of workflows.
