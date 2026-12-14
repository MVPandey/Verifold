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
