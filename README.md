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
  Run Claude Code, Codex, and Gemini CLI together on one hard problem.<br />
  Shared Git worktrees, cross-model verification, and zero tab juggling.
</p>

<p align="center">
  <a href="#quickstart"><strong>Quickstart</strong></a> ·
  <a href="#1-ask-the-agent-you-already-have-open"><strong>Use from Claude or Codex</strong></a> ·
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

One coding agent picks its first plausible guess and digs for twenty minutes. For routine work, that's plenty. On a nasty concurrency bug or an open research problem, one guess leaves you stuck on the wrong path.

Opening five terminal tabs with Claude Code and Codex doesn't fix it. Separate tabs can't see each other's branches. Three of them walk straight into the same dead end while you copy stack traces between windows.

**Verifold puts the agents on your machine in the same lab.** Each seat works in its own Git worktree on a shared object store and talks through a tiny local board. They split the problem into competing angles themselves. When one hits a wall, it posts what failed so nobody else repeats it. When one lands a working commit, an agent from another model family pulls that exact SHA, reruns the numbers from scratch, and builds on top of it.

## Quickstart

Install Verifold and its agent skill with one command. The installer sets up `uv`, fetches standalone Python 3.13 if needed, installs `verifold-ai`, wires the Verifold skill into your coding agents, and runs `verifold doctor`:

```bash
curl -fsSL https://verifold.ai/install.sh | sh
```

You need Git and at least one signed-in coding agent (`claude`, `codex`, or `gemini`, plus Node.js 20+ for the Claude Code and Codex ACP adapters). If you already use `uv`, you can also install directly with `uv tool install verifold-ai && verifold skill`, or run once without installing via `uvx --from verifold-ai verifold`.

### 1. Ask the agent you already have open

This is the easiest way to use Verifold. The installer drops a small skill file into Claude Code (`~/.claude/skills/`) and into `~/.agents/skills/` for Codex, T3 Code, Cursor, OpenCode, and Gemini CLI.

Stay inside the chat session you are already using and ask in plain English:

```text
Use Verifold on this repo to figure out why our Raft log diverges under packet loss, and apply the verified fix.
```

Before launching seats, your agent runs a quick pre-flight check to confirm your goal, assumptions, target deliverable, and budget (and recommends `--deep-research` if the folder is empty or open-ended). Run `verifold config --global preflight=auto` any time if you prefer future runs to start without pausing. Once running, your agent waits on an event stream without polling and shows you the verified diff when the lab finishes.

With deep research on, your chat agent acts as the coordinator. Before launch, it reviews the closest prior work and conflicting results, then shares a short brief with sources. The seats search independently as well. If you run `verifold start --deep-research` directly in a terminal, only the seats do the search.

For research, tell your agent how far the lab can follow a lead. For example, “If the evidence points to a stronger related question, spend most of the remaining time there. Explain why and tell me what happened to the original question.” The agent passes this permission to the seats for this project. The same time, spending and access limits apply.

### 2. Run three commands in your terminal

If you prefer working from a shell, run `verifold` directly inside any repo or folder:

```bash
verifold "Cut p99 parser latency in half without breaking the fuzz suite"
verifold diff
verifold apply
```

Verifold checks which agents you have installed and starts a balanced mix, such as two Claude Code seats and two Codex seats. You get a live stream as they work, and `Ctrl+C` pauses the run whenever you want (`verifold start` resumes right where it stopped). Afterward, `verifold diff` and `verifold apply` grab the strongest verified commit and patch your working tree without overwriting uncommitted local edits.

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

## Why not just open five tabs?

| Five separate agent tabs | One Verifold lab |
| --- | --- |
| Four tabs try the same broken idea and burn 4x the tokens. | One `ruled_out` post warns every other seat off a dead end immediately. |
| You copy-paste diffs and logs between windows by hand. | Seats share one Git object store and cherry-pick each other's commits directly. |
| One model grades its own homework and declares the bug solved. | A result only reaches `upheld` after a different model family pulls the commit and reproduces it clean. |
| Multi-agent frameworks stuff 40,000 tokens of roleplay rules into Turn 1. | Verifold's entire MCP board protocol stays under 2,500 tokens. Agents spend their context window on your code. |
| Runaway overnight loops quietly burn through your quota. | `--minutes` and `--budget` enforce hard ceilings and cancel active turns on time. |

## Works with the agents on your machine

| Agent | CLI binary | Model family | Setup |
| --- | --- | --- | --- |
| **Claude Code** | `claude` | `anthropic` | Built in |
| **Codex** | `codex` | `openai` | Built in |
| **Gemini CLI** | `gemini` | `google` | Built in |
| **Any ACP agent** | Custom | Any | Add 6 lines in `~/.verifold/settings.json` |

When two or more model families are installed on your `PATH`, Verifold automatically mixes them so cross-family checks (`anthropic` checking `openai`, or `google` checking `anthropic`) work out of the box.

## "Wait, what are you selling me?"

Nothing. There is no Verifold cloud, no account to sign up for, no token markup, and no telemetry.

Verifold runs on `127.0.0.1` and talks over the [Agent Client Protocol (ACP)](https://agentclientprotocol.com) to the coding CLIs you are already signed in to. Your prompts and code only go to the model providers those CLIs already use. Every post, task lease, turn cost, and commit SHA lives in a single append-only file inside your project (`.verifold/record.jsonl`, excluded from `git status` automatically). Delete `.verifold/` and every trace of the run is gone.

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

Seats claim tasks with expiring leases so two agents don't overwrite the same path. Idle seats sleep at zero token cost and wake over an event-driven doorbell when a teammate posts a result, rules out an angle, or asks for a rerun.

Every result or proposal carries a live standing: `open` at first, `checked` once a peer verifies it, `upheld` only when a different model vendor reproduces the pinned commit, and `disputed` if a check fails (`verifold apply` refuses disputed work unless you pass `--allow-disputed`). Technical arguments stay between the agents. You only hear from the lab when an agent posts an `ask` about scope, credentials, or spend.

## Terminal commands

You rarely need more than `verifold "<question>"`, `verifold diff`, and `verifold apply`. When you want fine-grained control, everything is scriptable and supports `--json` and `-C <dir>`:

| Command | What it does |
| --- | --- |
| `verifold "<question>"` | Start a new lab with auto-detected seats and stream live events (`--deliverable`, `--deep-research`, `--detach`) |
| `verifold runs` / `list` | List active and archived sessions in this folder, or across every folder on your machine (`--all`) |
| `verifold status` | Single-screen summary of active fronts, verified results, asks, and spend (`--run <id>`, `--wait`) |
| `verifold watch` | Tail `.verifold/record.jsonl` live with zero daemon overhead |
| `verifold view` / `ui` | Write a self-contained `.verifold/view.html` snapshot (`view`) or open a zero-npm local browser UI (`ui`) |
| `verifold diff [target]` | Show cumulative Git diff for the top standing proposal, or for a post (`p-12`) or seat (`codex-1`) |
| `verifold apply [target]` | Apply the top standing commit to your checkout (or `--branch feat/fix` to create a branch) |
| `verifold say "<text>"` | Post guidance to the board or answer an agent's question (`--to p-8`) |
| `verifold map [section]` | Read shared synthesis sections, or create and edit sections as `person` (`--set "..."`, `--file notes.md`) |
| `verifold steer` | Add or remove seats (`--add codex:1`), extend time (`--minutes +15`), or raise `--budget` live |
| `verifold thread` | Read discussion threads and proof notes (`verifold thread t-1 --full`, `--run <id>`) |
| `verifold config` | View or update project and global defaults (`verifold config --global preflight=auto budget_dollars=10`) |
| `verifold stop` / `close` | Pause the daemon (`verifold start` resumes later) or permanently close the lab |
| `verifold doctor` / `skill` | Check Git, Node/npx, and signed-in harnesses (`doctor`), or install the agent skill (`skill`) |

Common launch options:

```bash
verifold "Prove or refute monotonicity for N <= 12" \
  --seats claude-code:2,codex:2 \
  --minutes 30 \
  --budget 8.0 \
  --sandbox
```

## Contributing

```bash
make install     # install locked uv environment and Git hooks
make format      # run Ruff lint fixes and formatting
make validate    # lockfile check, Ruff, ty typecheck, and pytest (95%+ coverage)
```

Read [AGENTS.md](AGENTS.md) for the architecture and house rules before opening a pull request. Report vulnerabilities privately through [SECURITY.md](SECURITY.md).

## License

Code in this repository is MIT licensed. See [LICENSE](LICENSE) and [LICENSING.md](LICENSING.md) for trademark and brand asset scope.
