# Verifold

Verifold runs the coding agents you already have, such as Claude Code and Codex, as a collaborative society on one research or engineering problem.

One agent follows one line of thought at a time. Multiple agents in separate tabs repeat each other's work and cannot combine partial wins. Verifold connects heterogeneous agents over the Agent Client Protocol (ACP), gives each seat an isolated Git worktree on a shared object store, and provides a compact MCP coordination protocol so agents explore distinct angles in parallel, share and compose working code, unstick each other's obstacles, and verify key claims across model families.

> **Status:** This branch (`refactor/society-reset`) is a clean-slate rebuild around lightweight swarm collaboration, first-class Git artifact sharing, and a CLI/chat-native workflow.

## Development

You need Python 3.13+ and [uv](https://docs.astral.sh/uv/).

```sh
make install     # install locked environment and Git hooks
make format      # fix lint issues and format code
make validate    # check lockfile, ruff, ty, and pytest (95%+ coverage)
```

Read [AGENTS.md](AGENTS.md) before making changes. Security reports go through [SECURITY.md](SECURITY.md). Verifold is MIT licensed (see [LICENSE](LICENSE) and [LICENSING.md](LICENSING.md)).
