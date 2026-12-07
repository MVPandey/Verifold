---
name: verifold
description: Run a multi-agent society (Claude Code, Codex, Gemini CLI, and other ACP harnesses) in parallel on one hard research, debugging, or engineering problem. Use when the user says "verifold", "/verifold", "run a lab", "throw a swarm at this", or wants multiple agents to explore competing angles, cross-check results across model families, and combine Git commits on a folder or question.
---

# Verifold

Verifold launches multiple coding agents in isolated Git worktrees on one shared repository and coordinates them over a compact local board. Agents split angles on their own, share working commits, record dead ends so peers do not repeat them, and check claims across model families.

## 1. Check command availability

Run `verifold --version`. If `verifold` is not on `PATH`, run `uvx --from verifold-ai verifold` in place of `verifold` in every command below.

## 2. Start the society in the background

Pick the target directory (`-C <project_dir>`, defaulting to the current workspace) and start a detached run with sensible bounds unless the user asked for different limits:

```bash
verifold -C <project_dir> start "<clear problem statement>" --minutes 20 --budget 5.0 --detach --json
```

- Omit `--seats` to let Verifold detect installed harnesses automatically (such as `claude-code:2,codex:2`), or pass `--seats <spec>` when the user names specific harnesses or counts.
- If an open lab already exists in `<project_dir>`, check `verifold -C <project_dir> status --json` first and either resume (`verifold -C <project_dir> start --detach --json`) or close (`verifold -C <project_dir> close`) according to the user's intent.

## 3. Wait on milestones without polling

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
3. **`woke_on == "proposal"`, `woke_on == "closed"`, or `daemon_pid` is null**: Inspect the society's findings.

To steer a running lab at the user's request, use `verifold -C <project_dir> say "<guidance>"` or `verifold -C <project_dir> steer --minutes +15 --budget 10.0`.

## 4. Review and land the verified work

1. Read the summary and diff without needing post IDs (Verifold selects the strongest standing commit automatically):
   ```bash
   verifold -C <project_dir> status
   verifold -C <project_dir> diff --stat
   verifold -C <project_dir> diff
   ```
   Use `verifold -C <project_dir> thread` or `verifold -C <project_dir> map` when you need full proof notes or synthesis sections.
2. Summarize the outcome for the user:
   - What solution won and its verification standing (`upheld` across model families, `checked`, or `open`).
   - Which dead ends the society ruled out (`ruled_out`).
   - Which files changed and total spend.
3. When the user wants the changes applied (or asked up front for an applied fix), land them safely and close the lab:
   ```bash
   verifold -C <project_dir> apply
   verifold -C <project_dir> close --summary "<one-line summary>"
   ```
   Pass `verifold -C <project_dir> apply --branch <branch-name>` instead if the user wants a separate branch or has uncommitted edits in those files.
