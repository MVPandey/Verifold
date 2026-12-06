# Security

## Reporting a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/MVPandey/Verifold/security/advisories/new) to report a suspected security issue. Do not put credentials, exploit payloads, or private research in a public issue.

Include the package version or commit hash, operating system, reproduction steps, and expected impact. Use a disposable repository for reproduction.

## Trust model

Verifold supervises user-installed coding agent harnesses (such as Claude Code and Codex) over the Agent Client Protocol (ACP) and connects them to a local coordination server on `127.0.0.1`.

- **Explicit harness definitions.** Built-in harnesses live in `src/verifold/harnesses/`, and user-added harnesses come only from the user's global configuration (`~/.verifold/`), never from an untrusted project directory.
- **Authenticated seats.** Every agent seat receives its own bearer token for MCP calls so authorship and leases are enforced at the server boundary.
- **Workspace isolation.** Each agent works in an isolated Git worktree under `.verifold/` without mutating the user's checked-out working tree, index, or branch. Run Verifold only in repositories and harness modes you trust, and rely on OS or harness sandboxing rather than prompt instructions to restrict filesystem and network access.
- **Durable local state.** Lab records and snapshots stay local in `.verifold/`. Anything sent to an agent harness reaches that harness's configured model provider under your own account settings.
