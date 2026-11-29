"""The harnesses that a lab can start over ACP: the ones that Verifold knows, and the ones in the person's settings."""

import shutil
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from pydantic import Field

from verifold.protocol.agents import Label
from verifold.protocol.record import Record
from verifold.protocol.settings import HarnessSettings
from verifold.protocol.usage import MetaLimits


class HarnessEntry(Record):
    """
    One harness: the command that starts its ACP agent, and what Verifold needs to know about it.

    The harness keeps the person's own settings. Verifold sets a model, an effort, or the auto mode only when the lab
    asks for it, and it finds the model and effort options by their ACP category.
    """

    name: Label
    title: Label
    """The name that people know the harness by."""
    executable: str
    """The harness's own command. It must be on the PATH."""
    command: tuple[str, ...] = Field(min_length=1)
    family: Label
    """The model family of the harness's default models. An independent rerun compares families."""
    auto_mode: str | None = None
    """The ID of the harness's own auto mode, set when the person allows auto mode for the lab's agents."""
    auto_mode_before: str | None = None
    """
    The auto mode that Verifold set for this harness before each agent's record kept its own. An agent of a lab in
    auto mode whose record holds none goes on with this one, so a lab that resumes runs as it ran.
    """
    names_mcp_server: bool = False
    """
    Whether the harness itself writes the MCP server's name into a tool call's input, as `server`, beside `tool`.

    Verifold then knows a call to the lab's own board and allows it. Where the model writes the input, the name
    proves nothing, so the default is off. A harness in the person's settings sets it in the same way.
    """
    limits: MetaLimits | None = None
    """
    Where the harness reports its provider's usage limits by itself over ACP, as data. `None` means that it reports
    none, and the record says so for its seats. A harness in the person's settings says the same in its entry.
    """


NPX_PROJECT = Path.home() / '.verifold' / 'npx'
"""
The folder that the built-in adapters' `npx` takes as its project. Verifold starts an adapter in the project or in an
agent's worktree, and `npx` would run a package from that folder's `node_modules` and read its `.npmrc`. This folder
holds neither, so `npx` runs the pinned adapter from its own cache.
"""


def _adapter(package: str) -> tuple[str, ...]:
    return ('npx', '--prefix', str(NPX_PROJECT), '-y', package)


CLAUDE_LIMITS = MetaLimits(
    key='_claude/rateLimit',
    windows=('unifiedWindows', ''),
    name='rateLimitType',
    used='utilization',
    scale=1,
    resets='resetsAt',
    status='status',
    statuses={'allowed': 'allowed', 'allowed_warning': 'warning', 'rejected': 'reached'},
    labels={
        'five_hour': '5-hour',
        'seven_day': 'weekly',
        'seven_day_opus': 'weekly Opus',
        'seven_day_sonnet': 'weekly Sonnet',
        'seven_day_overage_included': 'weekly extra usage',
        'overage': 'extra usage',
    },
)
"""
The Claude adapter passes each `rate_limit_event` of Claude Code in the `_meta` of a `usage_update`, after the turn's
first answer. Claude Code sends one when the state of a limit changes: the share of a window is a fraction there.
"""

CATALOG: Mapping[str, HarnessEntry] = MappingProxyType(
    {
        entry.name: entry
        for entry in (
            HarnessEntry(
                name='claude-code',
                title='Claude Code',
                executable='claude',
                command=_adapter('@agentclientprotocol/claude-agent-acp@0.101.0'),
                family='anthropic',
                auto_mode='auto',
                limits=CLAUDE_LIMITS,
            ),
            HarnessEntry(
                name='codex',
                title='Codex',
                executable='codex',
                command=_adapter('@agentclientprotocol/codex-acp@2.7.0'),
                family='openai',
                # The adapter's own default mode: Codex works in its sandbox, and Codex's own reviewer decides each
                # request to leave it, as when the person runs Codex with auto review. Not `workspace-write`: that
                # mode sends each such request to Verifold, and the only "no" that the adapter offers for many of
                # them stops the agent's turn. In both modes the adapter turns the sandbox's network off.
                auto_mode='agent',
                auto_mode_before='workspace-write',
                names_mcp_server=True,
                # The adapter passes on Codex's usage limits only in its answer to a command, and Verifold sends a
                # harness no command. So the entry names no place for them.
                limits=None,
            ),
        )
    }
)
"""The harnesses that Verifold knows, with the adapter versions that it was tested against."""


def catalog_with(
    harnesses: Mapping[str, HarnessSettings], base: Mapping[str, HarnessEntry] = CATALOG
) -> Mapping[str, HarnessEntry]:
    """Return `base` with the person's harnesses added. An entry with the name of a harness in `base` replaces it."""
    added = {
        name: HarnessEntry(
            name=name,
            title=entry.title or name,
            executable=entry.executable or entry.command[0],
            command=entry.command,
            family=entry.family,
            auto_mode=entry.auto_mode,
            names_mcp_server=entry.names_mcp_server,
            limits=entry.limits,
        )
        for name, entry in harnesses.items()
    }
    return MappingProxyType({**base, **added})


def available(entry: HarnessEntry) -> bool:
    """Return whether this computer has the harness and the command that starts its ACP agent."""
    return shutil.which(entry.executable) is not None and shutil.which(entry.command[0]) is not None
