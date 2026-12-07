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
    try:
        async with asyncio.timeout(10.0):
            await server.ready.wait()
        yield port
    finally:
        server.should_exit = True
        async with asyncio.timeout(5.0):
            await serve_task
        sock.close()
