import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import override

import httpx2
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent

from verifold.protocol import AgentJoined, LabOpened
from verifold.server import LabHub, create_mcp_server
from verifold.society import fold, standings
from verifold.store import RecordFile, read_events

SHA_SOLVER = 'e' * 40
SHA_CHALLENGE = 'f' * 40


class _ReadyServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config) -> None:
        super().__init__(config)
        self.ready = asyncio.Event()

    @override
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        self.ready.set()


@asynccontextmanager
async def _running_http_mcp(hub: LabHub) -> AsyncGenerator[str]:
    app = create_mcp_server(hub).streamable_http_app()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    server = _ReadyServer(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error', lifespan='on'))
    serve_task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(5):
            await server.ready.wait()
        yield f'http://127.0.0.1:{port}/mcp'
    finally:
        server.should_exit = True
        async with asyncio.timeout(5):
            await serve_task
        sock.close()


@asynccontextmanager
async def _seat_client(url: str, token: str) -> AsyncGenerator[Client]:
    async with (
        httpx2.AsyncClient(headers={'Authorization': f'Bearer {token}'}) as http,
        Client(streamable_http_client(url, http_client=http)) as client,
    ):
        yield client


def _text(result: CallToolResult) -> str:
    first = result.content[0]
    assert isinstance(first, TextContent)
    return first.text


async def test_multi_client_http_mcp_auth_races_claims_and_restart_replay(tmp_path: Path) -> None:
    record_path = tmp_path / '.verifold' / 'record.jsonl'
    tokens = {
        'claude-1': 'tok-claude-one-secret',
        'codex-1': 'tok-codex-one-secret',
        'claude-2': 'tok-claude-two-secret',
    }

    with RecordFile(record_path) as record:
        hub = LabHub(record, tokens={'claude-1': tokens['claude-1'], 'codex-1': tokens['codex-1']})
        hub.set_seat_token('claude-2', tokens['claude-2'])
        await hub.commit(
            lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Accelerate sparse matrix-vector multiply.')
        )
        await hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq,
                at=at,
                agent='claude-1',
                harness='claude-code',
                model='opus',
                family='anthropic',
                starting_angle='SELL-C-sigma sliced layout',
                is_steward=True,
            )
        )
        await hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq,
                at=at,
                agent='codex-1',
                harness='codex',
                model='gpt',
                family='openai',
                starting_angle='Merge-based CSR row balancing',
            )
        )
        await hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq,
                at=at,
                agent='claude-2',
                harness='claude-code',
                model='sonnet',
                family='anthropic',
                starting_angle='Bit-packed column delta compression',
            )
        )

        async with _running_http_mcp(hub) as url:
            # 1. Missing or invalid bearer tokens return HTTP 401 Unauthorized before MCP session setup.
            async with httpx2.AsyncClient() as unauth_http:
                no_header = await unauth_http.post(url, json={'jsonrpc': '2.0', 'id': 1, 'method': 'ping'})
                bad_header = await unauth_http.post(
                    url,
                    headers={'Authorization': 'Bearer wrong-bearer-token'},
                    json={'jsonrpc': '2.0', 'id': 1, 'method': 'ping'},
                )
            assert no_header.status_code == 401
            assert bad_header.status_code == 401

            async with (
                _seat_client(url, tokens['claude-1']) as c_claude1,
                _seat_client(url, tokens['codex-1']) as c_codex1,
                _seat_client(url, tokens['claude-2']) as c_claude2,
            ):
                # 2. Concurrent CAS race on the SAME map section at rev=0 -> exact 1 winner.
                race_results: list[CallToolResult] = []

                async def race_create(client: Client, text: str) -> None:
                    race_results.append(
                        await client.call_tool('map', {'section': 'architecture', 'content': text, 'rev': 0})
                    )

                async with asyncio.TaskGroup() as tg:
                    tg.create_task(race_create(c_claude1, 'SELL-C-sigma draft'))
                    tg.create_task(race_create(c_codex1, 'Merge-CSR draft'))

                winners = [res for res in race_results if not res.is_error]
                losers = [res for res in race_results if res.is_error]
                assert len(winners) == 1
                assert len(losers) == 1
                assert 'Section architecture is at rev 1' in _text(losers[0])

                # Concurrent map writes to DIFFERENT sections both succeed.
                async with asyncio.TaskGroup() as tg:
                    t_arch = tg.create_task(
                        c_claude1.call_tool(
                            'map',
                            {'section': 'architecture', 'content': 'Hybrid SELL-C + Merge-CSR.', 'rev': 1},
                        )
                    )
                    t_bench = tg.create_task(
                        c_claude2.call_tool(
                            'map',
                            {'section': 'benchmarks', 'content': 'SuiteSparse 12-matrix suite.', 'rev': 0},
                        )
                    )
                assert not t_arch.result().is_error
                assert not t_bench.result().is_error

                # Map error paths & reads.
                bad_map_1 = await c_claude1.call_tool('map', {'content': 'no section'})
                assert bad_map_1.is_error
                bad_map_2 = await c_claude1.call_tool('map', {'section': 'architecture', 'rev': 2})
                assert bad_map_2.is_error
                bad_map_3 = await c_claude1.call_tool('map', {'section': 'architecture', 'content': 'no rev'})
                assert bad_map_3.is_error
                map_index = _text(await c_codex1.call_tool('map', {}))
                assert 'architecture (rev 2' in map_index
                assert 'benchmarks (rev 1' in map_index
                arch_full = _text(await c_codex1.call_tool('map', {'section': 'architecture'}))
                assert 'Hybrid SELL-C + Merge-CSR.' in arch_full

                # 3. Open thread with task, test claim conflicts, obstacle release, completion, and cross-family check.
                opened = _text(
                    await c_claude1.call_tool(
                        'post',
                        {
                            'kind': 'task',
                            'title': 'Skewed row-length kernel',
                            'text': 'Build balanced SpMV kernel for power-law matrices',
                        },
                    )
                )
                # Extract p-id and t-id from "Recorded p-8 in t-8 at seq=8."
                parts = opened.split()
                task_id = parts[1]
                thread_id = parts[3]

                claimed = await c_codex1.call_tool('claim', {'task': task_id})
                assert not claimed.is_error

                # claude-2 cannot steal or release codex-1's standing claim.
                steal = await c_claude2.call_tool('claim', {'task': task_id})
                assert steal.is_error
                assert 'claimed by codex-1' in _text(steal)
                wrong_release = await c_claude2.call_tool('claim', {'task': task_id, 'release': True})
                assert wrong_release.is_error
                assert 'does not hold' in _text(wrong_release)

                # codex-1 posts ruled_out reply (deriving thread from reply_to), releasing task_id.
                ruled_ack = _text(
                    await c_codex1.call_tool(
                        'post',
                        {
                            'kind': 'ruled_out',
                            'reply_to': task_id,
                            'text': 'Static warp-per-row stalls 9x on power-law rows > 50k nnz',
                        },
                    )
                )
                obstacle_id = ruled_ack.split()[1]

                # claude-2 claims task_id and resolves both task_id and obstacle_id with a pinned result.
                reclaim = await c_claude2.call_tool('claim', {'task': task_id})
                assert not reclaim.is_error
                res_ack = _text(
                    await c_claude2.call_tool(
                        'post',
                        {
                            'kind': 'result',
                            'reply_to': task_id,
                            'builds_on': [obstacle_id],
                            'commit': SHA_SOLVER,
                            'files': ['src/spmv_merge.py', 'bench/suitesparse.json'],
                            'text': 'Merge-path SpMV achieves 2.8x speedup on power-law matrices',
                            'body': 'Splits nonzeros evenly across blocks regardless of row degree.',
                        },
                    )
                )
                result_id = res_ack.split()[1]

                # Cross-family challenge check from codex-1 (openai checking anthropic) promotes result to upheld.
                chk_ack = await c_codex1.call_tool(
                    'check',
                    {
                        'target': result_id,
                        'method': 'challenge',
                        'outcome': 'holds',
                        'text': 'Holds on synthetic single-row-dense Kronecker graph (3.1x speedup)',
                        'body': 'Tested 1M-nnz single-row stress test against SciPy CSR reference.',
                        'commit': SHA_CHALLENGE,
                        'files': ['bench/kronecker_challenge.py'],
                    },
                )
                assert not chk_ack.is_error

                # Save scratchpad notes on claude-1 and record cursor before restart.
                assert _text(await c_claude1.call_tool('notes', {})) == '(no notes saved)'
                saved = await c_claude1.call_tool('notes', {'text': f'Verified {result_id} at {SHA_SOLVER}'})
                assert not saved.is_error
                checkpoint_seq = hub.board.seq

                threads_listing = _text(await c_claude1.call_tool('thread', {}))
                assert thread_id in threads_listing
                compact_thread = _text(await c_claude1.call_tool('thread', {'id': thread_id}))
                assert '(+body' in compact_thread
                full_thread = _text(await c_claude1.call_tool('thread', {'id': thread_id, 'full': True}))
                assert 'Splits nonzeros evenly across blocks' in full_thread

    # 4. Restart a fresh LabHub from record.jsonl on disk and verify client `since` cursor + replay equivalence.
    with RecordFile(record_path) as reopened_record:
        restarted_hub = LabHub(reopened_record, tokens=tokens)
        assert restarted_hub.board == fold(read_events(record_path))
        assert standings(restarted_hub.board)[result_id] == 'upheld'

        async with _running_http_mcp(restarted_hub) as url, _seat_client(url, tokens['claude-1']) as c_claude1:
            assert _text(await c_claude1.call_tool('notes', {})) == f'Verified {result_id} at {SHA_SOLVER}'
            brief_at_cursor = _text(await c_claude1.call_tool('brief', {'since': checkpoint_seq}))
            assert 'Recent posts' not in brief_at_cursor
            assert f'[{obstacle_id}] (resolved by {result_id})' in brief_at_cursor
            assert f'commit={SHA_SOLVER[:12]}' in brief_at_cursor
            assert f'commit={SHA_SOLVER}' in full_thread

            # Post one final proposal and verify `since=checkpoint_seq` returns ONLY that delta post.
            prop_ack = _text(
                await c_claude1.call_tool(
                    'post',
                    {
                        'kind': 'proposal',
                        'thread': thread_id,
                        'builds_on': [result_id],
                        'commit': SHA_SOLVER,
                        'files': ['src/spmv_merge.py'],
                        'text': 'Adopt merge-path SpMV kernel as default solver',
                    },
                )
            )
            prop_id = prop_ack.split()[1]
            delta_brief = _text(await c_claude1.call_tool('brief', {'since': checkpoint_seq}))
            assert f'Recent posts (since={checkpoint_seq}):' in delta_brief
            assert f'[{prop_id}]' in delta_brief

        final_board = restarted_hub.board

    assert fold(read_events(record_path)) == final_board
