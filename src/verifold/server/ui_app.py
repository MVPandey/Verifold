"""Localhost FastAPI application powering `verifold ui`."""

import asyncio
import secrets
import urllib.parse
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from verifold.protocol import Headline, MapContent, PostId, Record, SectionKey, VerifoldError
from verifold.server.control import say_as_person, set_map_as_person
from verifold.server.control_client import ControlClient, MapWriteRequest, SayRequest
from verifold.server.errors import ServerError
from verifold.server.hub import LabHub
from verifold.server.ui_payload import UiBoardSnapshot, build_ui_snapshot, render_ui_html
from verifold.store import (
    PreflightMode,
    RecordFile,
    ServerInfo,
    SettingValue,
    registered_projects,
    running_server,
    save_settings_patch,
)

__all__ = ('UiConfigUpdate', 'UiMapUpdate', 'UiSayPost', 'create_ui_app')


class UiMapUpdate(Record):
    """Browser request body to create or overwrite one shared map section."""

    project_dir: str
    section: SectionKey
    content: MapContent


class UiSayPost(Record):
    """Browser request body to publish a message or answer an ask as `person`."""

    project_dir: str
    text: Headline
    reply_to: PostId | None = None


class UiConfigUpdate(Record):
    """Browser request body to patch project or global settings."""

    project_dir: str
    is_global: bool = False
    preflight: PreflightMode | None = None
    deep_research: bool | None = None
    sandbox: bool | None = None
    seats: str | None = None
    deliverable: str | None = None


def _resolve_allowed_project(raw_project: str, default_project: Path, home_dir: Path | None) -> Path:
    target = Path(raw_project).resolve() if raw_project else default_project
    allowed = {default_project, *registered_projects(home_dir=home_dir)}
    if target not in allowed:
        raise ServerError(f'Project {target} is not registered in this Verifold workspace.')
    return target


def create_ui_app(default_project: Path, ui_token: str, *, home_dir: Path | None = None) -> FastAPI:
    """Create a localhost-only FastAPI app for inspecting and editing Verifold labs."""
    if not ui_token or not ui_token.strip():
        raise ServerError('ui_token must not be empty.')
    root_project = default_project.resolve()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1'])

    @app.exception_handler(VerifoldError)
    async def _on_error(_request: object, exc: VerifoldError) -> JSONResponse:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={'error': str(exc)})

    def verify_ui(
        x_verifold_token: Annotated[str | None, Header()] = None,
        origin: Annotated[str | None, Header()] = None,
    ) -> None:
        if origin is not None and urllib.parse.urlsplit(origin).hostname != '127.0.0.1':
            raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail='Cross-origin UI request rejected.')
        provided = (x_verifold_token or '').encode('utf-8')
        if not provided or not secrets.compare_digest(provided, ui_token.encode('utf-8')):
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail='Invalid UI token.')

    AuthDep = Annotated[None, Depends(verify_ui)]

    async def _mutate_board(
        raw_project: str,
        live_call: Callable[[ServerInfo], object],
        offline_call: Callable[[LabHub], Awaitable[object]],
    ) -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, raw_project, root_project, home_dir)
        live = await asyncio.to_thread(running_server, proj / '.verifold' / 'server.json')
        if live is not None:
            await asyncio.to_thread(live_call, live)
        else:
            async with RecordFile(proj / '.verifold' / 'record.jsonl') as record:
                hub = await asyncio.to_thread(LabHub, record)
                await offline_call(hub)
        return await asyncio.to_thread(build_ui_snapshot, proj, 'active', home_dir=home_dir)

    @app.get('/', response_class=HTMLResponse)
    async def index_route() -> HTMLResponse:
        html_doc = await asyncio.to_thread(
            lambda: render_ui_html(build_ui_snapshot(root_project, 'active', home_dir=home_dir), live_token=ui_token)
        )
        return HTMLResponse(html_doc)

    @app.get('/api/snapshot')
    async def snapshot_route(_auth: AuthDep, project: str = '', run: str = 'active') -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, project, root_project, home_dir)
        return await asyncio.to_thread(build_ui_snapshot, proj, run, home_dir=home_dir)

    @app.post('/api/map')
    async def map_route(body: UiMapUpdate, _auth: AuthDep) -> UiBoardSnapshot:
        req = MapWriteRequest(section=body.section, content=body.content)
        return await _mutate_board(
            body.project_dir,
            lambda live: ControlClient(live.port, live.control_token).write_map(req),
            lambda hub: set_map_as_person(hub, req),
        )

    @app.post('/api/say')
    async def say_route(body: UiSayPost, _auth: AuthDep) -> UiBoardSnapshot:
        req = SayRequest(text=body.text, reply_to=body.reply_to)
        return await _mutate_board(
            body.project_dir,
            lambda live: ControlClient(live.port, live.control_token).say(req),
            lambda hub: say_as_person(hub, req),
        )

    @app.post('/api/config')
    async def config_route(body: UiConfigUpdate, _auth: AuthDep) -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, body.project_dir, root_project, home_dir)
        raw_updates = body.model_dump(exclude={'project_dir', 'is_global'}, exclude_unset=True)
        updates: dict[str, SettingValue] = {
            key: (val.strip() or None) if isinstance(val, str) and key in {'seats', 'deliverable'} else val
            for key, val in raw_updates.items()
        }
        await asyncio.to_thread(save_settings_patch, proj, updates, is_global=body.is_global, home_dir=home_dir)
        return await asyncio.to_thread(build_ui_snapshot, proj, 'active', home_dir=home_dir)

    return app
