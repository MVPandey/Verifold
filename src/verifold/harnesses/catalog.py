"""Declarative catalog of ACP coding-agent harnesses as pure data."""

import shutil
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import AfterValidator, Field, StringConstraints

from verifold.harnesses.errors import UnknownHarness
from verifold.protocol.events import OneLine
from verifold.protocol.posts import Record, single_line

__all__ = (
    'HARNESS_CATALOG',
    'NPX_PREFIX',
    'HarnessName',
    'HarnessSpec',
    'is_harness_installed',
    'resolve_harness',
)

type HarnessName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    AfterValidator(single_line),
]
type CommandToken = Annotated[
    str,
    StringConstraints(min_length=1, max_length=4_096),
    AfterValidator(single_line),
]

NPX_PREFIX: Final = Path.home() / '.verifold' / 'npx'


def _npx_adapter(package: str) -> tuple[str, ...]:
    return ('npx', '--prefix', str(NPX_PREFIX), '-y', package)


class HarnessSpec(Record):
    """Declarative specification for launching one ACP coding-agent harness."""

    name: HarnessName
    title: OneLine
    executable: CommandToken
    command: tuple[CommandToken, ...] = Field(min_length=1)
    family: OneLine
    auto_mode: OneLine | None = None


HARNESS_CATALOG: Final[Mapping[str, HarnessSpec]] = MappingProxyType(
    {
        spec.name: spec
        for spec in (
            HarnessSpec(
                name='claude-code',
                title='Claude Code',
                executable='claude',
                command=_npx_adapter('@agentclientprotocol/claude-agent-acp@0.101.0'),
                family='anthropic',
                auto_mode='auto',
            ),
            HarnessSpec(
                name='codex',
                title='Codex',
                executable='codex',
                command=_npx_adapter('@agentclientprotocol/codex-acp@2.15.0'),
                family='openai',
                auto_mode='agent',
            ),
            HarnessSpec(
                name='antigravity',
                title='Antigravity CLI',
                executable='agy',
                command=('agy', 'acp'),
                family='google',
            ),
            HarnessSpec(
                name='gemini',
                title='Gemini CLI',
                executable='gemini',
                command=('gemini', '--acp'),
                family='google',
                auto_mode='auto',
            ),
        )
    }
)


def resolve_harness(name: str, custom: Mapping[str, HarnessSpec] | None = None) -> HarnessSpec:
    """Return the `HarnessSpec` for `name` from `custom` overrides or `HARNESS_CATALOG`."""
    if custom is not None and name in custom:
        return custom[name]
    found = HARNESS_CATALOG.get(name)
    if found is None:
        known = ', '.join(sorted({*HARNESS_CATALOG.keys(), *(custom.keys() if custom else ())}))
        raise UnknownHarness(f'Unknown harness {name!r}. Known harnesses: {known}.')
    return found


def is_harness_installed(spec: HarnessSpec) -> bool:
    """Return True when both `spec.executable` and `spec.command[0]` exist on PATH."""
    return shutil.which(spec.executable) is not None and shutil.which(spec.command[0]) is not None
