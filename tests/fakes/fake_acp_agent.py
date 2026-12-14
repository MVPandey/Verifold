"""Deterministic fake ACP agent subprocess for end-to-end runner and CLI tests."""

import asyncio
import re
import subprocess
import sys
from pathlib import Path
from typing import NoReturn, override

import acp
import httpx2
from acp import schema
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

_RESULT_RE = re.compile(r'\[(p-\d+)\].*?result by (\S+).*?commit=([0-9a-f]{40})')
_THREAD_RE = re.compile(r'^(t-\d+):', re.MULTILINE)

type _McpServerSpec = schema.HttpMcpServer | schema.SseMcpServer | schema.AcpMcpServer | schema.McpServerStdio
type _ContentBlock = (
    schema.TextContentBlock
    | schema.ImageContentBlock
    | schema.AudioContentBlock
    | schema.ResourceContentBlock
    | schema.EmbeddedResourceContentBlock
)


def _git(*args: str, cwd: Path) -> str:
    completed = subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True)
    return completed.stdout.strip()


def _unsupported(method: str) -> NoReturn:
    raise acp.RequestError.method_not_found(method)


class FakeSocietyAgent(acp.Agent):
    """Fake ACP agent that collaborates through real Git commits and MCP board tools."""

    def __init__(self, flags: set[str]) -> None:
        self._flags = flags
        self._client: acp.Client | None = None
        self._cwd = Path.cwd()
        self._seat = ''
        self._url = ''
        self._headers: dict[str, str] = {}
        self._cost = 0.0
        self._turn = 0
        self._checked: set[str] = set()
        self._cancelled = asyncio.Event()
        self._model = schema.SessionConfigOptionSelect(
            id='engine',
            name='Model',
            category='model',
            type='select',
            currentValue='base',
            options=[schema.SessionConfigSelectOption(value=m, name=m) for m in ('base', 'gpt', 'opus')],
        )

    @override
    def on_connect(self, conn: acp.Client) -> None:
        self._client = conn

    @override
    async def initialize(
        self,
        protocol_version: int,
        client_capabilities: schema.ClientCapabilities | None = None,
        client_info: schema.Implementation | None = None,
        **_: object,
    ) -> schema.InitializeResponse:
        return schema.InitializeResponse(
            protocol_version=protocol_version,
            agent_capabilities=schema.AgentCapabilities(
                mcp_capabilities=schema.McpCapabilities(http=True),
            ),
            agent_info=schema.Implementation(name='fake-acp', version='1.0'),
        )

    @override
    async def new_session(
        self,
        cwd: str,
        additional_directories: list[str] | None = None,
        mcp_servers: list[_McpServerSpec] | None = None,
        **_: object,
    ) -> schema.NewSessionResponse:
        self._cwd = Path(cwd)
        self._seat = self._cwd.name
        for srv in mcp_servers or []:
            if isinstance(srv, schema.HttpMcpServer) and srv.name == 'verifold':
                self._url = srv.url
                self._headers = {item.name: item.value for item in srv.headers}
        return schema.NewSessionResponse(
            session_id=f'sess-{self._seat}',
            config_options=None if '--no-selector' in self._flags else [self._model],
            modes=schema.SessionModeState(
                currentModeId='ask',
                availableModes=[
                    schema.SessionMode(id='ask', name='Ask'),
                    schema.SessionMode(id='auto', name='Auto'),
                ],
            ),
        )

    @override
    async def set_session_mode(
        self,
        session_id: str,
        mode_id: str,
        **_: object,
    ) -> schema.SetSessionModeResponse | None:
        return schema.SetSessionModeResponse()

    @override
    async def cancel(self, session_id: str, **_: object) -> None:
        self._cancelled.set()

    @override
    async def authenticate(self, method_id: str, **_: object) -> schema.AuthenticateResponse | None:
        _unsupported('authenticate')

    @override
    async def close_session(self, session_id: str, **_: object) -> schema.CloseSessionResponse | None:
        return None

    @override
    async def fork_session(
        self,
        session_id: str,
        cwd: str,
        additional_directories: list[str] | None = None,
        mcp_servers: list[_McpServerSpec] | None = None,
        **_: object,
    ) -> schema.ForkSessionResponse:
        _unsupported('session/fork')

    @override
    async def list_sessions(
        self,
        cwd: str | None = None,
        cursor: str | None = None,
        **_: object,
    ) -> schema.ListSessionsResponse:
        _unsupported('session/list')

    @override
    async def load_session(
        self,
        cwd: str,
        session_id: str,
        mcp_servers: list[_McpServerSpec] | None = None,
        additional_directories: list[str] | None = None,
        **_: object,
    ) -> schema.LoadSessionResponse | None:
        _unsupported('session/load')

    @override
    async def resume_session(
        self,
        session_id: str,
        cwd: str,
        additional_directories: list[str] | None = None,
        mcp_servers: list[_McpServerSpec] | None = None,
        **_: object,
    ) -> schema.ResumeSessionResponse:
        _unsupported('session/resume')

    @override
    async def set_config_option(
        self,
        config_id: str,
        session_id: str,
        value: str | bool,
        **_: object,
    ) -> schema.SetSessionConfigOptionResponse | None:
        if config_id != self._model.id or value not in {'gpt', 'opus'}:
            raise acp.RequestError.invalid_params()
        if '--ignore-model' not in self._flags:
            self._model = self._model.model_copy(update={'current_value': value})
        return schema.SetSessionConfigOptionResponse(config_options=[self._model])

    @override
    async def ext_method(self, method: str, params: dict[str, object]) -> dict[str, object]:
        _unsupported(method)

    @override
    async def ext_notification(self, method: str, params: dict[str, object]) -> None:
        return None

    async def _mcp(self, tool: str, args: dict[str, object]) -> str:
        async with (
            httpx2.AsyncClient(headers=self._headers, timeout=15.0) as http,
            Client(streamable_http_client(self._url, http_client=http)) as client,
        ):
            res = await client.call_tool(tool, args)
            block = res.content[0]
            assert isinstance(block, TextContent)
            return block.text

    @override
    async def prompt(
        self,
        session_id: str,
        prompt: list[_ContentBlock],
        **_: object,
    ) -> schema.PromptResponse:
        self._turn += 1
        if '--record-model' in self._flags:
            (self._cwd / 'selected-model').write_text(self._model.current_value, encoding='utf-8')
        if '--hang' in self._flags:
            await self._cancelled.wait()
            return schema.PromptResponse(stop_reason='cancelled')

        if self._client is not None and '--ask-permission' in self._flags and self._turn == 1:
            perm = await self._client.request_permission(
                session_id=session_id,
                tool_call=schema.ToolCallUpdate(toolCallId='tc-1', kind='execute', title='git commit'),
                options=[
                    schema.PermissionOption(optionId='allow', name='Allow', kind='allow_once'),
                    schema.PermissionOption(optionId='deny', name='Deny', kind='reject_once'),
                ],
            )
            if isinstance(perm.outcome, schema.DeniedOutcome):
                return schema.PromptResponse(
                    stop_reason='end_turn',
                    usage=schema.Usage(total_tokens=10, input_tokens=6, output_tokens=4),
                )

        if self._url:
            await self._act_on_board()

        self._cost += 0.05
        if self._client is not None:
            await self._client.session_update(
                session_id=session_id,
                update=schema.UsageUpdate(
                    sessionUpdate='usage_update',
                    used=200,
                    size=10_000,
                    cost=schema.Cost(amount=self._cost, currency='USD'),
                ),
            )
        return schema.PromptResponse(
            stop_reason='end_turn',
            usage=schema.Usage(total_tokens=200, input_tokens=120, output_tokens=80),
        )

    async def _act_on_board(self) -> None:
        brief_text = await self._mcp('brief', {'since': 0})
        header = brief_text.splitlines()[1] if len(brief_text.splitlines()) > 1 else 'lab'
        if self._seat == 'claude-1' and self._turn == 1:
            target_file = self._cwd / 'src' / 'fast_solver.py'
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(f'# {header}\ndef fast_solve(x: int) -> int:\n    return x * 2\n', encoding='utf-8')
            if _git('status', '--porcelain', '--', 'src/fast_solver.py', cwd=self._cwd):
                _git('add', 'src/fast_solver.py', cwd=self._cwd)
                _git('commit', '-m', 'Implement fast_solve', cwd=self._cwd)
                sha = _git('rev-parse', 'HEAD', cwd=self._cwd)
                await self._mcp(
                    'post',
                    {
                        'kind': 'result',
                        'title': 'Fast solver implementation',
                        'text': 'Implemented linear-time fast_solve',
                        'commit': sha,
                        'files': ['src/fast_solver.py'],
                    },
                )
                if '--ask-human' in self._flags:
                    await self._mcp(
                        'post',
                        {
                            'kind': 'ask',
                            'title': 'Target latency question',
                            'text': 'Should we optimize for batch=1 or batch=64?',
                        },
                    )
            return

        if self._seat == 'codex-1':
            if self._turn == 1:
                await self._mcp(
                    'post',
                    {
                        'kind': 'plan',
                        'title': 'Cross-family verification front',
                        'text': 'Ready to cherry-pick and stress-test peer solver commits',
                    },
                )
            threads_text = await self._mcp('thread', {})
            for tid in _THREAD_RE.findall(threads_text):
                full_text = await self._mcp('thread', {'id': tid, 'full': True})
                for post_id, author, sha in _RESULT_RE.findall(full_text):
                    if author != self._seat and post_id not in self._checked:
                        self._checked.add(post_id)
                        _git('cherry-pick', sha, cwd=self._cwd)
                        assert (self._cwd / 'src' / 'fast_solver.py').is_file()
                        await self._mcp(
                            'check',
                            {
                                'target': post_id,
                                'method': 'rerun',
                                'outcome': 'holds',
                                'text': 'Cherry-picked and verified fast_solve in codex-1 worktree',
                            },
                        )


if __name__ == '__main__':
    asyncio.run(acp.run_agent(FakeSocietyAgent(set(sys.argv[1:])), use_unstable_protocol=True))
