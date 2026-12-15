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
_PROPOSAL_RE = re.compile(r'\[(p-\d+)\].*?proposal by (\S+).*?commit=([0-9a-f]{40})')
_OPEN_TASK_RE = re.compile(r'\[(p-\d+)\]\s+(t-\d+)\s+\(open\)')
_IDLE_TARGET_RE = re.compile(r'^Idle recovery: (?:task|post) (p-\d+)')
_RECORDED_RE = re.compile(r'Recorded (p-\d+) in (t-\d+)')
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
        self._claimed_once = False
        self._cancelled = asyncio.Event()
        choices = [schema.SessionConfigSelectOption(value=m, name=m) for m in ('base', 'gpt', 'opus')]
        self._model = schema.SessionConfigOptionSelect(
            id='engine',
            name='Model',
            category='model',
            type='select',
            currentValue='base',
            options=[schema.SessionConfigSelectGroup(group='g', name='Group', options=choices)]
            if '--probe' in flags
            else choices,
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
                mcp_capabilities=schema.McpCapabilities(http='--no-http' not in self._flags),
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
        if '--auth-required' in self._flags:
            raise acp.RequestError.auth_required()
        if '--reject-board' in self._flags:
            raise acp.RequestError.invalid_params({'headers': self._headers})
        if '--probe' in self._flags:
            await self._mcp('thread', {})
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
        if '--probe' in self._flags:
            (Path.home() / 'unexpected-prompt').touch()
        self._turn += 1
        prompt_text = '\n'.join(block.text for block in prompt if isinstance(block, schema.TextContentBlock))
        if '--record-prompts' in self._flags:
            first_line = prompt_text.splitlines()[0] if prompt_text else ''
            with (self._cwd / 'prompts.log').open('a', encoding='utf-8') as log_file:
                log_file.write(first_line + '\n')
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
            await self._act_on_board(prompt_text)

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

    def _commit_file(self, rel_path: str, content: str, message: str) -> str:
        target = self._cwd / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')
        _git('add', rel_path, cwd=self._cwd)
        _git('commit', '-m', message, cwd=self._cwd)
        return _git('rev-parse', 'HEAD', cwd=self._cwd)

    async def _verify_matching_posts(self, pattern: re.Pattern[str], expected_rel: str | None, outcome: str) -> None:
        threads_text = await self._mcp('thread', {})
        for tid in _THREAD_RE.findall(threads_text):
            full_text = await self._mcp('thread', {'id': tid, 'full': True})
            for post_id, author, sha in pattern.findall(full_text):
                if author == self._seat or post_id in self._checked:
                    continue
                self._checked.add(post_id)
                if expected_rel is not None:
                    _git('cherry-pick', sha, cwd=self._cwd)
                    assert (self._cwd / expected_rel).is_file()
                await self._mcp(
                    'check',
                    {
                        'target': post_id,
                        'method': 'rerun',
                        'outcome': outcome,
                        'text': f'Checked {post_id} with outcome={outcome}',
                    },
                )

    async def _act_on_idle_scenario(self, prompt_text: str, brief_text: str) -> bool:
        if '--idle-task-owner' in self._flags:
            if self._turn == 1:
                await self._mcp(
                    'post',
                    {'kind': 'task', 'title': 'Recovery task thread', 'text': 'Implement recovered_solver'},
                )
            elif (match := _IDLE_TARGET_RE.match(prompt_text)) is not None:
                task_id = match.group(1)
                await self._mcp('claim', {'task': task_id})
                sha = self._commit_file(
                    'src/recovered_solver.py',
                    'def recovered_solve(x: int) -> int:\n    return x + 1\n',
                    'Implement recovered_solver',
                )
                rec = await self._mcp(
                    'post',
                    {
                        'kind': 'result',
                        'reply_to': task_id,
                        'text': 'Completed recovered_solver',
                        'commit': sha,
                        'files': ['src/recovered_solver.py'],
                    },
                )
                rec_match = _RECORDED_RE.search(rec)
                assert rec_match is not None
                await self._mcp(
                    'post',
                    {
                        'kind': 'proposal',
                        'thread': rec_match.group(2),
                        'builds_on': [rec_match.group(1)],
                        'text': 'Ship recovered_solver',
                        'commit': sha,
                        'files': ['src/recovered_solver.py'],
                    },
                )
            return True

        if '--idle-task-abandoner' in self._flags:
            if not self._claimed_once and (task_match := _OPEN_TASK_RE.search(brief_text)) is not None:
                self._claimed_once = True
                await self._mcp('claim', {'task': task_match.group(1)})
                return True
            await self._verify_matching_posts(_PROPOSAL_RE, 'src/recovered_solver.py', 'holds')
            return True

        if '--idle-inconclusive-author' in self._flags:
            if self._turn == 1:
                sha = self._commit_file('src/noisy_trial.py', 'SAMPLE = 4\n', 'Record noisy trial')
                await self._mcp(
                    'post',
                    {
                        'kind': 'result',
                        'title': 'Calibration sweep',
                        'text': 'Small-sample noisy trial',
                        'commit': sha,
                        'files': ['src/noisy_trial.py'],
                    },
                )
            elif (match := _IDLE_TARGET_RE.match(prompt_text)) is not None:
                target_id = match.group(1)
                sha = self._commit_file(
                    'src/calibrated_solver.py',
                    'def calibrated(x: int) -> int:\n    return x * 4\n',
                    'Add calibrated solver',
                )
                await self._mcp(
                    'post',
                    {
                        'kind': 'proposal',
                        'reply_to': target_id,
                        'builds_on': [target_id],
                        'text': 'Calibrated deterministic solver',
                        'commit': sha,
                        'files': ['src/calibrated_solver.py'],
                    },
                )
            else:
                await self._mcp('notes', {'text': 'Paused after reading inconclusive check'})
            return True

        if '--idle-inconclusive-checker' in self._flags:
            if self._turn == 1:
                await self._mcp(
                    'post',
                    {'kind': 'plan', 'title': 'Verification front', 'text': 'Check peer calibration sweeps'},
                )
            await self._verify_matching_posts(_RESULT_RE, None, 'inconclusive')
            await self._verify_matching_posts(_PROPOSAL_RE, 'src/calibrated_solver.py', 'holds')
            return True

        if '--idle-noop-after-result' in self._flags:
            if self._turn == 1:
                await self._mcp(
                    'post',
                    {'kind': 'result', 'title': 'Pilot probe', 'text': 'Pilot signal inconclusive at n=8'},
                )
                if '--ask-human' in self._flags:
                    await self._mcp(
                        'post',
                        {'kind': 'ask', 'title': 'Split choice', 'text': 'Should we evaluate split A or B?'},
                    )
            elif '--fresh-result' in self._flags:
                await self._mcp('post', {'kind': 'result', 'title': 'Follow-up', 'text': 'More evidence needed'})
            else:
                await self._mcp('notes', {'text': f'No new data on turn {self._turn}'})
            return True

        return False

    async def _act_on_board(self, prompt_text: str) -> None:
        brief_text = await self._mcp('brief', {'since': 0})
        if await self._act_on_idle_scenario(prompt_text, brief_text):
            return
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
