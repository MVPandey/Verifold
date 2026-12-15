<p align="center">
  <a href="https://verifold.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/MVPandey/Verifold/main/docs/assets/verifold-dark.webp" />
      <img src="https://raw.githubusercontent.com/MVPandey/Verifold/main/docs/assets/verifold-light.webp" width="280" alt="Verifold" />
    </picture>
  </a>
</p>

<p align="center"><strong>Put your coding agents in the same lab.</strong></p>

<p align="center">
  Run Claude Code, Codex, and Gemini together on one hard problem.<br />
  Shared Git worktrees, cross-model verification, and zero tab juggling.
</p>

<p align="center">
  <a href="#quickstart"><strong>Quickstart</strong></a> ·
  <a href="#1-ask-the-agent-you-already-have-open"><strong>Use from chat</strong></a> ·
  <a href="#what-a-run-looks-like"><strong>Example run</strong></a> ·
  <a href="#terminal-commands"><strong>Commands</strong></a> ·
  <a href="https://verifold.ai"><strong>Website</strong></a>
</p>

<p align="center">
  <a href="https://github.com/MVPandey/Verifold/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/MVPandey/Verifold/validate.yml?branch=main&style=flat-square&label=ci" alt="CI status" /></a>
  <a href="https://pypi.org/project/verifold-ai/"><img src="https://img.shields.io/pypi/v/verifold-ai?style=flat-square&label=pypi" alt="PyPI version" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.13%2B-3776AB?style=flat-square" alt="Python 3.13+" /></a>
  <a href="LICENSING.md"><img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT License" /></a>
</p>

<br />

Ask the agent in your chat to run a lab. It clarifies what you want to learn, chooses workers and reports which experiment changed the answer. You can return in a different chat and pick up the same investigation.

Each worker has a Git worktree and access to the same local board. Workers can try competing explanations, share a commit, rerun a peer's experiment or record a dead end. Verifold keeps the record and runs the workers in the background.

## Quickstart

Install Verifold and its agent skill with one command. The installer sets up `uv`, fetches standalone Python 3.13 if needed, installs `verifold-ai`, wires the Verifold skill into your coding agents, and runs `verifold doctor`:

```bash
curl -fsSL https://verifold.ai/install.sh | sh
```

You need Git and at least one signed-in coding agent (`claude`, `codex`, `agy`, or `gemini`). The Claude Code and Codex adapters also need Node.js 20+. If you already use `uv`, you can also install directly with `uv tool install verifold-ai && verifold skill`, or run once without installing via `uvx --from verifold-ai verifold`.

### 1. Ask the agent you already have open

The installer places the coordinator skill in `~/.claude/skills/` and `~/.agents/skills/`. A host that can read the skill and run the CLI can coordinate the lab, even if that host cannot run as a worker. Use `verifold skill --dir <skills-root>` for a different location.

Try this in your usual chat.

```text
Use Verifold to find why the effect disappears on new data. You have two hours.
Keep this laptop light. Use only the saved data. Leave a reproduction script
and tell me which experiment I should run next.
```

Your agent checks the folder, recommends workers and confirms the goal, assumptions, deliverable and limits once. To skip that pause in future, run `verifold config --global preflight=auto`.

With deep research on, your chat agent acts as the coordinator. Before launch, it reviews the closest prior work and conflicting results, then shares a short brief with sources. The seats search independently as well. If you run `verifold start --deep-research` directly in a terminal, only the seats do the search.

For research, tell your agent how far the lab can follow a lead. For example, “If the evidence points to a stronger related question, spend most of the remaining time there. Explain why and tell me what happened to the original question.” The agent passes this permission to the seats for this project. The same time, spending and access limits apply.

To pick up an investigation, open the same folder in a fresh chat and ask

```text
Catch me up on this Verifold lab. What changed, what failed to replicate,
and what would you try next? Only interrupt me for a decision I need to make.
```

The host reads `verifold status --handoff`. The first snapshot includes current limits, workers, tasks, shared notes and selected findings with their checks. It omits private scratchpads and long bodies. Use `thread t-1 --full` for proof notes or `status --handoff --since 0` for every public headline. Use `--run <id>` to inspect an archive.

While following a live lab, a host can wait for evidence, an exit or a decision. Use the last `seq` from the same run in place of 42.

```bash
verifold status --handoff --wait --until progress --since 42 --timeout 90
```

The response includes newer posts, changed map sections, revisions to earlier findings in `standing_changes` and the current state. Keep the timeout below your host tool’s limit. Start fresh if the run changes.

If the wait expires with `woke_on` set to `idle`, all workers are quiet and the runner has no follow-up scheduled. A question can still be open. Your host can check what's blocked, give the lab one useful next test within the agreed limits, or explain why it stopped. A plain `timeout` can mean a worker is still busy.

A detached lab can continue after chat closes. Notifications depend on your host. Older daemons can use `--until any` for asks, proposals and closure.

### 2. Run three commands in your terminal

If you prefer working from a shell, run `verifold` directly inside any repo or folder:

```bash
verifold "Cut p99 parser latency in half without breaking the fuzz suite"
verifold diff
verifold apply
```

Verifold checks which agents you have installed and starts a balanced mix, such as two Claude Code seats and two Codex seats. You get a live stream as they work, and `Ctrl+C` pauses the run whenever you want (`verifold start` resumes right where it stopped). Afterward, `verifold diff` and `verifold apply` select a standing proposal or result. Check the evidence first. A candidate can still be unverified. Pass a post ID to select a specific revision.

## What a run looks like

```text
$ verifold "Find why batch=64 deadlocks in worker_pool.py and fix it" --minutes 15 --budget 4

[14:02:01 #1]  opened     Find why batch=64 deadlocks in worker_pool.py and fix it
[14:02:01 #2]  joined     claude-1 (claude-code/default, anthropic)
[14:02:01 #3]  joined     claude-2 (claude-code/default, anthropic)
[14:02:01 #4]  joined     codex-1 (codex/default, openai)
[14:02:01 #5]  joined     codex-2 (codex/default, openai)
[14:02:19 #9]  plan       claude-1 [p-1 in t-1]: Map semaphore acquisition order under full ring buffer
[14:03:04 #14] ruled_out  codex-1 [p-4 in t-1]: Queue capacity is fine. Deadlock still reproduces at size=4096
[14:04:18 #19] result     claude-2 [p-7 in t-1] commit=9f31a8c42b10: Lock inversion when drain() races submit()
[14:05:11 #23] check      codex-2 [p-9 in t-1] (rerun=holds): Pulled 9f31a8c42b10, 10k stress runs pass in 1.8s
[14:05:26 #25] proposal   codex-2 [p-10 in t-1] commit=e41c09d812aa: Fix lock order + deterministic stress test
```

Inspect and land the winning commit:

```bash
verifold diff --stat   # preview changed files from refs/verifold/start..e41c09d812aa
verifold apply         # apply the upheld proposal to your checkout
```

## Works with the agents on your machine

| Agent | CLI binary | Model family | Setup |
| --- | --- | --- | --- |
| **Claude Code** | `claude` | `anthropic` | Built in |
| **Codex** | `codex` | `openai` | Built in |
| **Antigravity CLI** | `agy` | `google` | Built in as `antigravity` |
| **Gemini CLI** | `gemini` | `google` | Built in as `gemini` |
| **Any ACP agent** | Custom | Any | Add 6 lines in `~/.verifold/settings.json` |

Run `verifold doctor` to see which harnesses can open a session with a temporary board. It starts each installed adapter in a scratch folder and lists the model IDs it offers. It sends no prompts. A successful session cannot guarantee model access or quota.

For Gemini, sign in to [Antigravity CLI](https://antigravity.google/docs/cli/acp/) with `agy`. If `doctor` lists both model IDs under `antigravity`, you can request them by name.

```bash
verifold start "Which assumption explains the failed replication?" \
  --seats antigravity/gemini-4-neon:1,antigravity/gemini-4-carbon:1
```

Automatic selection tries Antigravity first for Google, then Gemini CLI if needed. It uses up to four workers across families, or three for one family. To run fewer workers, set a cap.

```bash
verifold config auto_seats_limit=2           # only this project
verifold config --global auto_seats_limit=2  # all projects
```

The smaller limit wins. The cap applies only to automatic choices on new runs. Configured `seats`, an explicit `--seats` and a resumed lineup take precedence. This controls worker count. It cannot cap CPU, RAM or subagents. Set compute constraints in the brief too.

## What stays local

Verifold runs on `127.0.0.1` and connects to your signed-in tools over the [Agent Client Protocol (ACP)](https://agentclientprotocol.com). The tools retain their provider connections and permissions. The project record lives in `.verifold/record.jsonl`. Treat it as private. It can include instructions, evidence and agent notes. Git commits and references can persist outside that folder.

## How it fits together

```text
You (Claude Code / Codex chat, or terminal)
     │
     ▼
Verifold daemon (127.0.0.1)  ──►  .verifold/record.jsonl
     │
     ├── claude-1  (.verifold/seats/claude-1)  ┐
     ├── claude-2  (.verifold/seats/claude-2)  ├─ isolated worktrees on one Git object store
     ├── codex-1   (.verifold/seats/codex-1)   │
     └── codex-2   (.verifold/seats/codex-2)   ┘
```

At startup, Verifold snapshots your project (including untracked and uncommitted files) without touching your `HEAD` or Git index. Plain folders that aren't Git repos yet work too. Nothing touches your working tree until you run `verifold apply`.

Seats claim tasks with expiring leases to signal who is working on each one. Idle seats sleep at zero token cost and wake over an event-driven doorbell when a teammate posts a result, rules out an angle, or asks for a rerun.

When a lab with a deadline goes quiet, the supervisor can wake one worker for an unclaimed task or the latest unresolved result or proposal. It also checks for expiring leases. Each item gets at most one extra turn. The total number of extra turns is capped at the active worker count per run. A pending user request or `--stop-when-idle` disables these extra turns. Ordinary replies still wake peers.

A result starts as `open`. A successful peer check can make it `checked`. A reported successful rerun or challenge by a different family can make it `upheld`. A failure or objection can make it `disputed`. Inspect the method, pinned commit and files before applying a result. A later revision needs its own check.

`--minutes` sets the lab deadline. Dollar and token stops use what harnesses report. Some omit usage, so these stops cannot guarantee a bill. External compute needs its own limits and cleanup.

## Terminal commands

Use `-C <dir>` to target a folder. Use chat or the CLI for controls. The standalone `verifold ui` server has been removed. Use `view` for a static report or `watch` for a live stream.

| Command | What it does |
| --- | --- |
| `verifold "<question>"` | Start a new lab with auto-detected seats and stream live events (`--deliverable`, `--deep-research`, `--detach`) |
| `verifold runs` / `list` | List active and archived sessions in this folder, or across every folder on your machine (`--all`) |
| `verifold status` | Single-screen summary of active fronts, verified results, asks, and spend (`--run <id>`, `--wait`) |
| `verifold status --handoff` | Recover evidence and current work as JSON. Add `--since <seq>` to read changes. |
| `verifold watch` | Tail `.verifold/record.jsonl` live with zero daemon overhead |
| `verifold view` | Export this lab as a read-only HTML report. Use `--run <id>` for an archive. |
| `verifold diff [target]` | Show cumulative Git diff for the top standing proposal, or for a post (`p-12`) or seat (`codex-1`) |
| `verifold apply [target]` | Apply the top standing commit to your checkout (or `--branch feat/fix` to create a branch) |
| `verifold say "<text>"` | Post guidance to the board or answer an agent's question (`--to p-8`) |
| `verifold map [section]` | Read shared synthesis sections, or create and edit sections as `person` (`--set "..."`, `--file notes.md`) |
| `verifold steer` | Add or remove seats (`--add codex:1`), extend time (`--minutes +15`), or adjust reported spend with `--budget` (use `off` to remove it) |
| `verifold thread` | Read discussion threads and proof notes (`verifold thread t-1 --full`, `--run <id>`) |
| `verifold config` | View or update project and global defaults (`verifold config --global preflight=auto budget_dollars=10`) |
| `verifold stop` / `close` | Pause the daemon (`verifold start` resumes later) or permanently close the lab |
| `verifold doctor` / `skill` | Check ACP sessions, available models and suggested seats (`doctor`), or install the agent skill (`skill`) |

Common launch options:

```bash
verifold "Prove or refute monotonicity for N <= 12" \
  --seats claude-code:2,codex:2 \
  --minutes 30 \
  --budget 8.0 \
  --sandbox
```

## Measuring research progress

The [offline rehearsal](tests/benchmarks/README.md) compares a native host, independent workers and a shared lab at equal hands-on time. It tests whether reproducible evidence changes the next experiment. [Review a finished run](tests/benchmarks/README.md#who-chose-the-next-experiment) to see who chose each follow-up and which peer findings changed a test or conclusion.

## Contributing

```bash
make install     # install locked uv environment and Git hooks
make format      # run Ruff lint fixes and formatting
make validate    # lockfile check, Ruff, ty typecheck, and pytest (95%+ coverage)
```

Read [AGENTS.md](AGENTS.md) for the architecture and house rules before opening a pull request. Report vulnerabilities privately through [SECURITY.md](SECURITY.md).

## License

Code in this repository is MIT licensed. See [LICENSE](LICENSE) and [LICENSING.md](LICENSING.md) for trademark and brand asset scope.
