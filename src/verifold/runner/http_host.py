"""Ephemeral localhost Uvicorn host helper for MCP and control endpoints."""

import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import override

import uvicorn
from starlette.types import ASGIApp

__all__ = ('serve_localhost',)


class _ReadyServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config) -> None:
        super().__init__(config)
        self.ready = asyncio.Event()

    @override
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        self.ready.set()


@asynccontextmanager
async def serve_localhost(app: ASGIApp) -> AsyncGenerator[int]:
    """Serve `app` on an ephemeral `127.0.0.1` port and yield the bound port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = int(sock.getsockname()[1])
    server = _ReadyServer(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error', lifespan='on'))
    serve_task = asyncio.create_task(server.serve(sockets=[sock]))
    ready_task = asyncio.create_task(server.ready.wait())
    try:
        async with asyncio.timeout(10.0):
            await asyncio.wait({serve_task, ready_task}, return_when=asyncio.FIRST_COMPLETED)
        if serve_task.done():
            await serve_task
        yield port
    finally:
        ready_task.cancel()
        await asyncio.gather(ready_task, return_exceptions=True)
        server.should_exit = True
        try:
            async with asyncio.timeout(5.0):
                await serve_task
        except TimeoutError:
            server.force_exit = True
            serve_task.cancel()
            await asyncio.gather(serve_task, return_exceptions=True)
        finally:
            sock.close()
