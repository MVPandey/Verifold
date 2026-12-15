"""ACP session lifecycle for one coding-agent seat."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import acp
from acp import schema
from acp.client.connection import ClientSideConnection

from verifold import DISTRIBUTION
from verifold.harnesses import NPX_PREFIX, HarnessSpec
from verifold.protocol.ids import SeatId
from verifold.runner.acp_client import SeatAcpClient
from verifold.runner.errors import RunnerError
from verifold.runner.sandbox import seat_environment, wrap_sandbox_command

__all__ = (
    'AcpSeatSession',
    'SeatLaunch',
    'TurnOutcome',
    'open_acp_seat',
)


@dataclass(frozen=True, slots=True)
class SeatLaunch:
    """Parameters required to spawn and initialize one ACP seat subprocess."""

    seat: SeatId
    harness: HarnessSpec
    worktree: Path
    common_dir: Path
    mcp_url: str
    bearer_token: str
    model: str = 'default'
    sandbox: bool = False
    allow_permissions: bool = True
    startup_timeout: float = 30.0


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    """Usage and termination summary returned after one ACP prompt turn."""

    tokens: int = 0
    cost_dollars: float = 0.0
    stop_reason: str = 'end_turn'


class AcpSeatSession:
    """Connected ACP session bound to one seat worktree and the lab MCP board."""

    def __init__(
        self, connection: ClientSideConnection, session_id: str, client: SeatAcpClient, models: tuple[str, ...] = ()
    ) -> None:
        """Bind an initialized ACP session and its advertised model IDs."""
        self._conn = connection
        self.session_id = session_id
        self._client = client
        self.models = models

    async def run_turn(self, prompt_text: str, timeout: float | None = None) -> TurnOutcome:
        """Execute one prompt turn, sending ACP `cancel` if interrupted or timed out."""
        cost_before = self._client.latest_cost
        try:
            async with asyncio.timeout(timeout):
                response = await self._conn.prompt(session_id=self.session_id, prompt=[acp.text_block(prompt_text)])
        except TimeoutError:
            with suppress(acp.RequestError, OSError, TimeoutError):
                async with asyncio.timeout(2.0):
                    await self._conn.cancel(session_id=self.session_id)
            delta_cost = max(0.0, self._client.latest_cost - cost_before)
            return TurnOutcome(tokens=0, cost_dollars=delta_cost, stop_reason='turn_timeout')
        except asyncio.CancelledError:
            with suppress(acp.RequestError, OSError, TimeoutError):
                async with asyncio.timeout(1.0):
                    await self._conn.cancel(session_id=self.session_id)
            raise

        tokens = int(response.usage.total_tokens or 0) if response.usage is not None else 0
        delta_cost = max(0.0, self._client.latest_cost - cost_before)
        return TurnOutcome(tokens=tokens, cost_dollars=delta_cost, stop_reason=str(response.stop_reason))


async def _select_model(conn: ClientSideConnection, opened: schema.NewSessionResponse, model: str) -> tuple[str, ...]:
    option = next(
        (o for o in opened.config_options or () if o.type == 'select' and (o.category == 'model' or o.id == 'model')),
        None,
    )
    if option is None:
        if model == 'default':
            return ()
        raise RunnerError(f'The harness has no ACP model selector for {model}.')
    if model not in ('default', option.current_value):
        try:
            updated = await conn.set_config_option(config_id=option.id, session_id=opened.session_id, value=model)
        except acp.RequestError as error:
            raise RunnerError(f'The harness rejected model {model}.') from error
        if not any(o.id == option.id and o.current_value == model for o in updated.config_options):
            raise RunnerError(f'The harness did not confirm model {model}.')
    return tuple(
        choice.value
        for item in option.options
        for choice in (item.options if isinstance(item, schema.SessionConfigSelectGroup) else (item,))
    )


@asynccontextmanager
async def open_acp_seat(launch: SeatLaunch) -> AsyncGenerator[AcpSeatSession]:
    """Spawn `launch.harness` in `launch.worktree`, attach MCP, and stop its process group on exit."""
    if launch.harness.command[0] == 'npx':
        await asyncio.to_thread(NPX_PREFIX.mkdir, parents=True, exist_ok=True)
    cmd = wrap_sandbox_command(
        launch.harness.command,
        worktree=launch.worktree,
        common_dir=launch.common_dir,
        enabled=launch.sandbox,
    )
    client = SeatAcpClient(allow_permissions=launch.allow_permissions)
    env = seat_environment(launch.seat)
    if not launch.allow_permissions:
        env['NO_BROWSER'] = '1'

    try:
        async with acp.spawn_agent_process(
            client,
            cmd[0],
            *cmd[1:],
            env=env,
            cwd=launch.worktree,
            transport_kwargs={'shutdown_timeout': 1.0, 'stderr': asyncio.subprocess.DEVNULL},
            use_unstable_protocol=True,
        ) as (conn, _proc):
            try:
                async with asyncio.timeout(launch.startup_timeout):
                    initialized = await conn.initialize(
                        protocol_version=acp.PROTOCOL_VERSION,
                        client_capabilities=schema.ClientCapabilities(
                            fs=schema.FileSystemCapabilities(read_text_file=False, write_text_file=False),
                            terminal=False,
                        ),
                        client_info=schema.Implementation(name='verifold', version=version(DISTRIBUTION)),
                    )
                    caps = initialized.agent_capabilities
                    if not (caps and caps.mcp_capabilities and caps.mcp_capabilities.http):
                        raise RunnerError('This harness lacks HTTP MCP support. Update the CLI or adapter.')
                    opened = await conn.new_session(
                        cwd=str(launch.worktree),
                        mcp_servers=[
                            schema.HttpMcpServer(
                                type='http',
                                name='verifold',
                                url=launch.mcp_url,
                                headers=[
                                    schema.HttpHeader(name='Authorization', value=f'Bearer {launch.bearer_token}')
                                ],
                            )
                        ],
                    )
                    auto_mode = launch.harness.auto_mode
                    if launch.allow_permissions and auto_mode and opened.modes is not None:
                        available = {mode.id for mode in opened.modes.available_modes}
                        if auto_mode in available and opened.modes.current_mode_id != auto_mode:
                            await conn.set_session_mode(session_id=opened.session_id, mode_id=auto_mode)
                    models = await _select_model(conn, opened, launch.model)
            except acp.RequestError as error:
                if error.code == acp.RequestError.auth_required().code:
                    raise RunnerError(f'Sign in to {launch.harness.title} and try again.') from error
                raise RunnerError(
                    f'Harness rejected ACP startup (code {error.code}). Update the CLI or adapter.'
                ) from error
            except TimeoutError as error:
                raise RunnerError(
                    f'{launch.harness.title} timed out after {launch.startup_timeout:g}s. Check sign-in and try again.'
                ) from error
            yield AcpSeatSession(conn, opened.session_id, client, models)
    except OSError as error:
        raise RunnerError(f'Failed to start harness {launch.harness.name} for {launch.seat}: {error}') from error
