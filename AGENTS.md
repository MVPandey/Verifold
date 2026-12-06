# Repository instructions

These instructions apply to the whole repository. Instructions from the user take precedence over this file.

## What Verifold is

Verifold is a headless runtime and protocol that runs the coding agents a person already uses (such as Claude Code and Codex) as a collaborative society on one research or engineering problem.

One coding agent explores one path at a time. Ten coding agents in ten terminal tabs repeat each other's work and cannot combine partial wins. Verifold turns heterogeneous agents into a cohesive group that explores distinct angles in parallel, shares working code and data across Git worktrees, tracks open obstacles and active fronts, recombines partial findings into compound solutions, and checks critical claims across model families.

Verifold is the environment, not a harness:

- **Harnesses stay autonomous.** Verifold starts each agent's own harness over the Agent Client Protocol (ACP) with the person's own sign-in, tools, subagents, and settings. `harnesses/` holds each harness entry as data, and the runner never branches on a harness name.
- **Collaboration happens through Git artifacts and a thin MCP board.** Each seat works in its own `git worktree` sharing one object store. Agents publish commits, inspect or pull teammates' branches and files directly, claim concrete tasks with expiring leases, post concise plans, results, and ruled-out obstacles, and link what they build on. Cross-family reproduction and out-of-sample challenge checks ground key results without turning the society into a courtroom.
- **Small protocol budget.** The entire agent-facing protocol (instructions, tool schemas, and initial `brief`) stays under 3,000 tokens. Agents spend their context window on code, experiments, and synthesis rather than board rules. Do not add cosmetic votes, badges, reviewer-seat gates, dual manager seats (`desk`), HTML dashboard leases, or trading allowances.
- **CLI and chat-native control.** People start, inspect, steer, and merge lab work from the CLI or from inside the coding agent chat session they already use. Verifold runs the background daemon that manages worktrees, event-driven wakeups (the doorbell), leases, and time or spend budgets. Any live viewer (`verifold watch` or status output) is a read-only projection of the record. Never add a protocol concept, post kind, or agent task just to feed a UI.

## Target layout

```text
src/verifold/
  cli.py        the verifold command
  protocol/     Pydantic schemas for the durable record and the MCP protocol (no I/O)
  society/      pure state folding, shared map, task leases, obstacles, and attention (no I/O)
  harnesses/    ACP harness definitions as data
  runner/       ACP session lifecycle, Git worktrees and branch sharing, sandboxing, doorbell, budgets
  store/        append-only record and settings files
  server/       MCP server for member agents and local control endpoints
tests/          mirrors src/verifold/
```

`protocol` and `society` perform no I/O and import nothing from `harnesses`, `runner`, `store`, or `server`. Adapter packages depend on domain packages, never the reverse.

## Plan-build-review-and-reduce workflow

This branch starts from a clean Python skeleton so every module earns its place under the collaborative-society design. The earlier Python implementation remains on `main` (`0ef4d863`). Pull and adapt proven components from `main` (`git show main:src/verifold/...`) when a slice needs them, and strip out legacy ceremony as you bring them in.

Follow a four-step loop across development:

1. **Plan.** Write a short slice plan in `.local/agents/plans/` before coding. State the collaborative capability the slice unlocks, which `main` module (if any) to adapt, and what stays out (`ponytail` ladder).
2. **Build.** Implement the smallest end-to-end Python (`>= 3.13`) slice that works, with mirrored unit and integration tests under `tests/verifold/`.
3. **Review (every 2 to 3 PRs, never more than 3 PRs without a gate).** Pause feature work after at most three PRs and run a dedicated review agent against the `python` skill (`~/.claude/skills/python/SKILL.md` and `references/REVIEW-CHECKLIST.md`) and `ponytail-review` (`.agents/skills/ponytail-review/SKILL.md`). Check five criteria:
   - **No reinventing the wheel.** Replace custom helpers with Python 3.13 stdlib, native Git commands, or OS sandboxing primitives.
   - **Full SDK use.** Use built-in capabilities of `pydantic` v2 (`BaseModel`, `model_validate`, `model_dump`, discriminated unions), `mcp`, `agent-client-protocol`, and `fastapi` (`lifespan`, native validation) instead of custom wrappers or middleware workarounds.
   - **No unnecessary definitions.** Delete single-caller wrappers, pass-through layers, and speculative abstractions. Keep one responsibility per file (around 200 lines max).
   - **Strict typing and immutability.** Annotate every parameter and return value. Use built-in generics (`list`, `dict`, `tuple`), `X | None`, `type Alias = ...`, `Final`, and `@dataclass(frozen=True, slots=True)` with `dataclasses.replace` for domain values. Ruff bans `typing.Any` and `ty check` enforces type safety.
   - **Focused scope and meaningful tests.** Keep coverage at 95% or higher through behavioral, invariant, and error-path tests (`@pytest.mark.parametrize`, `pytest-mock`, fake ACP harnesses, injected short timings). Delete tautological or brittle tests that add lines without catching real bugs.
4. **Reduce.** Land the deletions and simplifications from that review in a dedicated `refactor:` or `test:` PR before starting the next feature slice.

## Required skills

Read each applicable `SKILL.md` before your first change of that kind:

| Work | Skill |
| --- | --- |
| Python code, reviews, and package design | `python` (`~/.claude/skills/python/SKILL.md` when installed; otherwise follow the code rules below) |
| Implementation and refactoring | [ponytail](.agents/skills/ponytail/SKILL.md) |
| Complexity review at each 3-PR gate | [ponytail-review](.agents/skills/ponytail-review/SKILL.md) |
| Documentation, comments, protocol text, and errors | [asd-ste100](.agents/skills/asd-ste100/SKILL.md), then [humanizer](.agents/skills/humanizer/SKILL.md) |

## Code rules

- Give every module one responsibility. Keep domain logic free of I/O, HTTP, logging, and environment variables. Services and CLI entrypoints own I/O, logging, and exit codes.
- Define a custom exception hierarchy per package and chain raised exceptions with `from`.
- Define Pydantic schemas for every record, message, and structured payload that crosses a boundary (disk, CLI/API, MCP, ACP). Validate at the boundary and pass typed immutable objects inside.
- Do not use `Any`, untyped `dict` payloads, mutable default arguments, or inline imports inside functions (`PLC0415`).
- Define `__all__` in public `__init__.py` files. Write proper sentence docstrings on public modules, classes, and functions. Explain *why* in comments, never *what*.
- Use `pytest` with `tests/verifold/` mirroring `src/verifold/` and keep coverage at 95% or more. Tests use fake harnesses and never call a live model.
- Keep tests fast and isolated: wait on events rather than fixed sleeps, inject millisecond timings for quiet windows or timeouts, use `tmp_path` and ephemeral ports, and touch only processes started by the test.

## Validation and Git hooks

Run `make install` once in each clone to install the locked `uv` environment and point Git at `.githooks/`.

- Before a commit, `.githooks/pre-commit` checks `uv.lock`, runs Ruff fixes and formatting, restages fixed Python files, and runs `ty check`.
- Before a push, `.githooks/pre-push` runs `make validate`: `uv lock --check`, `ruff check --no-fix`, `ruff format --check`, `ty check`, and `pytest` with coverage. CI runs `make lint`, `make test`, wheel build verification, and `pip-audit`.

Never bypass a hook or weaken a lint, type, or coverage gate to get a pass. Fix the code or report what blocks it.

## Commits

- Commit at each working checkpoint with a Conventional Commits prefix: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`, or `ci:`.
- Do not add AI attribution (`Co-Authored-By` or "Generated with" lines).
- Stage only the files that belong to the change.

## Releases

On PyPI the distribution name is `verifold-ai`, while the Python import and CLI command remain `verifold`. `DISTRIBUTION` in `src/verifold/__init__.py` holds the PyPI name.

1. Set the new version in `pyproject.toml` in a pull request.
2. After merge, tag the merge commit as `v<version>` (for example `v0.13.0`) and push the tag.
3. `.github/workflows/publish.yml` verifies the tag matches `pyproject.toml`, builds the package, and publishes to PyPI through trusted publishing.

## Private work

Keep research, plans, reviews, and coordination notes under `.local/agents/`, which Git ignores. Do not commit those files or link to them from public docs.

## Writing

Write docs, comments, protocol descriptions, and error messages in plain technical English. Use short sentences in the active voice, one idea per sentence, and no semicolons or marketing adjectives. Then reread the text and strip out any signs of AI phrasing.
