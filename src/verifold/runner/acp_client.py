"""Minimal `acp.Client` adapter tracking turn cost and answering permission prompts."""

from typing import NoReturn, override

import acp
from acp import schema

__all__ = ('SeatAcpClient',)


def _unsupported(method: str) -> NoReturn:
    raise acp.RequestError.method_not_found(method)


class SeatAcpClient(acp.Client):
    """Receives ACP session updates and permission requests for one seat."""

    def __init__(self, *, allow_permissions: bool = True) -> None:
        """Initialize the client with its permission policy."""
        self._allow = allow_permissions
        self.latest_cost: float = 0.0

    @override
    def on_connect(self, conn: acp.Agent) -> None:
        return None

    @override
    async def request_permission(
        self,
        session_id: str,
        tool_call: schema.ToolCallUpdate,
        options: list[schema.PermissionOption],
        **_: object,
    ) -> schema.RequestPermissionResponse:
        if self._allow:
            preferred = next((opt.option_id for opt in options if opt.kind in {'allow_always', 'allow_once'}), None)
            if preferred is not None:
                return schema.RequestPermissionResponse(
                    outcome=schema.AllowedOutcome(option_id=preferred, outcome='selected')
                )
        return schema.RequestPermissionResponse(outcome=schema.DeniedOutcome(outcome='cancelled'))

    @override
    async def session_update(self, session_id: str, update: object, **_: object) -> None:
        if isinstance(update, schema.UsageUpdate) and update.cost is not None:
            self.latest_cost = float(update.cost.amount)

    @override
    async def read_text_file(
        self,
        session_id: str,
        path: str,
        line: int | None = None,
        limit: int | None = None,
        **_: object,
    ) -> schema.ReadTextFileResponse:
        _unsupported('fs/read_text_file')

    @override
    async def write_text_file(
        self,
        session_id: str,
        path: str,
        content: str,
        **_: object,
    ) -> schema.WriteTextFileResponse | None:
        _unsupported('fs/write_text_file')

    @override
    async def create_terminal(
        self,
        session_id: str,
        command: str,
        args: list[str] | None = None,
        env: list[schema.EnvVariable] | None = None,
        cwd: str | None = None,
        output_byte_limit: int | None = None,
        **_: object,
    ) -> schema.CreateTerminalResponse:
        _unsupported('terminal/create')

    @override
    async def terminal_output(self, session_id: str, terminal_id: str, **_: object) -> schema.TerminalOutputResponse:
        _unsupported('terminal/output')

    @override
    async def release_terminal(
        self,
        session_id: str,
        terminal_id: str,
        **_: object,
    ) -> schema.ReleaseTerminalResponse | None:
        _unsupported('terminal/release')

    @override
    async def wait_for_terminal_exit(
        self,
        session_id: str,
        terminal_id: str,
        **_: object,
    ) -> schema.WaitForTerminalExitResponse:
        _unsupported('terminal/wait_for_exit')

    @override
    async def kill_terminal(
        self,
        session_id: str,
        terminal_id: str,
        **_: object,
    ) -> schema.KillTerminalResponse | None:
        _unsupported('terminal/kill')

    @override
    async def create_elicitation(
        self,
        message: str,
        mode: schema.ElicitationMode,
        **_: object,
    ) -> schema.CreateElicitationResponse:
        return schema.CancelElicitationResponse(action='cancel')

    @override
    async def complete_elicitation(self, elicitation_id: str, **_: object) -> None:
        return None

    @override
    async def ext_method(self, method: str, params: dict[str, object]) -> dict[str, object]:
        _unsupported(method)

    @override
    async def ext_notification(self, method: str, params: dict[str, object]) -> None:
        return None
