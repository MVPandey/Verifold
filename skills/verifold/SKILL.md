---
name: verifold
description: Run a multi-agent society (Claude Code, Codex, Gemini CLI, and other ACP harnesses) in parallel on one hard research, debugging, or engineering problem. Use when the user says "verifold", "/verifold", "run a lab", "throw a swarm at this", or wants multiple agents to explore competing angles, cross-check results across model families, and combine Git commits on a folder or question.
---

# Verifold

Verifold launches multiple coding agents in isolated Git worktrees on one shared repository and coordinates them over a compact local board. Agents split angles on their own, share working commits, record dead ends so peers do not repeat them, and check claims across model families.

## 1. Check command and effective settings

Pick the target directory (`-C <project_dir>`, defaulting to the current workspace). Run `verifold -C <project_dir> config --json`. If `verifold` is not on `PATH`, run `uvx --from verifold-ai verifold` in place of `verifold` in every command below.

- Read `preflight` (`"confirm"` or `"auto"`), `deliverable`, `deep_research`, `seats`, `minutes`, and `budget_dollars` from `effective`.
- Check whether `<project_dir>` already has an open lab with `verifold -C <project_dir> status --json` when `.verifold/record.jsonl` exists. If `state == "open"`, either resume (`verifold -C <project_dir> start --detach --json`) or close (`verifold -C <project_dir> close`) according to the user's intent.

## 2. Align on first principles before starting

Inspect `<project_dir>` briefly (`README`, `AGENTS.md`, recent files, or whether the folder is empty or sparse).

When `preflight == "confirm"` and the user has not already approved the brief in chat, pause once before calling `verifold start` and share four short items:

1. **Goal from first principles:** One plain sentence stating what the user wants to solve, build, or prove.
2. **Scope and assumptions** about inputs, access and limits. For research, include whether the user allows a related question to take priority in this project.
3. **Deliverable (`--deliverable`):** Concrete files, tests, report, or branch that define a finished run.
4. **Setup and deep research:** Proposed seats, minutes, and budget. Keep `--deep-research` off by default, and recommend enabling `--deep-research` when `<project_dir>` is empty, has little existing direction, or poses an open research question. Mention in one line that `verifold config --global preflight=auto` skips this confirmation on future runs.

Wait for the user's confirmation or edits before starting. When `preflight == "auto"`, state those four lines briefly and launch immediately.

For research, put the user's scope near the start of the question so every seat sees it. Agents can try methods from other fields and follow up on results. Without permission to change priorities, keep the original question first and save related leads. Neither `--deep-research` nor automatic preflight grants that permission.

When the user allows a change of priority, include the following instruction in the question. Keep the agreed goal, access and resource limits.

> If evidence favors a stronger related lead, you may redirect most of the remaining effort. Record why and where the original question stands in the shared map.

When deep research is enabled, you are the coordinator. Before you start the seats, search for the closest prior work, replications and conflicting results. Read the primary sources. Explain what they tested, where the evidence disagrees and which questions remain open. Mark any gaps in access. Save a short review with source links in the project. Make sure the review is in the starting files and name it in the question. Leave the choice of methods open. The seats also do their own searches.

## 3. Start the society in the background

Launch a detached run with the agreed problem statement and deliverable (add `--deep-research` when enabled):

```bash
verifold -C <project_dir> start "<clear problem statement>" \
  --deliverable "<concrete target deliverable>" \
  --minutes 20 --budget 5.0 --detach --json
```

- Omit `--seats` to let Verifold detect installed harnesses automatically (such as `claude-code:2,codex:2`), or pass `--seats <spec>` when the user names specific harnesses or counts.
- To seed shared notes or constraints onto the board, run `verifold -C <project_dir> map context --set "<concise notes>"`.

## 4. Wait on milestones without polling

Never run `sleep` loops. Block on the event-driven wait endpoint:

```bash
verifold -C <project_dir> status --wait --until any --timeout 300 --json
```

Inspect `woke_on` and `daemon_pid` in the returned JSON:

1. **`woke_on == "ask"`**: Read `unanswered_asks`. Ask the user only that question in plain language. Once the user replies, post their answer back to the lab and continue waiting:
   ```bash
   verifold -C <project_dir> say "<user answer>" --to <ask_post_id>
   ```
2. **`woke_on == "timeout"` and `daemon_pid` is non-null**: Pass `--since <seq>` from the previous snapshot and call `status --wait` again until a proposal, ask, or stop arrives.
3. When `woke_on == "proposal"`, inspect the evidence. If the user asked for an ongoing investigation and useful work remains, continue waiting with `--since <seq>`. When `woke_on == "closed"` or `daemon_pid` is null, review the findings.

To steer a running lab at the user's request, use `verifold -C <project_dir> say "<guidance>"`, `verifold -C <project_dir> map <section> --set "<text>"`, or `verifold -C <project_dir> steer --minutes +15 --budget 10.0`.

## 5. Review and land the verified work

1. Read the summary and diff without needing post IDs (Verifold selects the strongest standing commit automatically):
   ```bash
   verifold -C <project_dir> status
   verifold -C <project_dir> diff --stat
   verifold -C <project_dir> diff
   ```
   Use `verifold -C <project_dir> thread`, `verifold -C <project_dir> map`, or `verifold -C <project_dir> runs` (including `--all` across folders) when you need proof notes, synthesis sections, or past run history.
2. Summarize the outcome for the user:
   - If the lab changed direction, explain the evidence for that decision and what remains open on the original question.
   - What solution won and its verification standing (`upheld` across model families, `checked`, or `open`).
   - Which dead ends the society ruled out (`ruled_out`).
   - Which files changed and total spend.
3. When the user wants the changes applied (or asked up front for an applied deliverable), land them safely and close the lab:
   ```bash
   verifold -C <project_dir> apply
   verifold -C <project_dir> close --summary "<one-line summary>"
   ```
   Pass `verifold -C <project_dir> apply --branch <branch-name>` instead if the user wants a separate branch or has uncommitted edits in those files.
