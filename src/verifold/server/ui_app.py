"""Localhost FastAPI application powering `verifold ui`."""

import asyncio
import secrets
from http import HTTPStatus
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

from verifold.protocol import Body, Headline, PostId, Record, SectionKey, VerifoldError
from verifold.server.control import say_as_person, set_map_as_person
from verifold.server.control_client import ControlClient, MapWriteRequest, SayRequest
from verifold.server.errors import ServerError
from verifold.server.hub import LabHub
from verifold.server.ui_html import render_ui_html
from verifold.server.ui_payload import UiBoardSnapshot, build_ui_snapshot
from verifold.store import (
    PreflightMode,
    RecordFile,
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
    content: Body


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
    allowed = set(registered_projects(home_dir=home_dir, extra_projects=(default_project,)))
    allowed.add(default_project)
    if target not in allowed:
        raise ServerError(f'Project {target} is not registered in this Verifold workspace.')
    return target


def create_ui_app(default_project: Path, ui_token: str, *, home_dir: Path | None = None) -> FastAPI:
    """Create a localhost-only FastAPI app for inspecting and editing Verifold labs."""
    if not ui_token or not ui_token.strip():
        raise ServerError('ui_token must not be empty.')
    root_project = default_project.resolve()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.exception_handler(VerifoldError)
    async def _on_error(_request: object, exc: VerifoldError) -> JSONResponse:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={'error': str(exc)})

    def verify_ui(x_verifold_token: Annotated[str | None, Header()] = None) -> None:
        provided = (x_verifold_token or '').encode('utf-8')
        if not provided or not secrets.compare_digest(provided, ui_token.encode('utf-8')):
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail='Invalid UI token.')

    AuthDep = Annotated[None, Depends(verify_ui)]

    @app.get('/', response_class=HTMLResponse)
    async def index_route() -> HTMLResponse:
        snap = await asyncio.to_thread(build_ui_snapshot, root_project, 'active', home_dir=home_dir)
        return HTMLResponse(render_ui_html(snap, live_token=ui_token))

    @app.get('/api/snapshot')
    async def snapshot_route(_auth: AuthDep, project: str = '', run: str = 'active') -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, project, root_project, home_dir)
        return await asyncio.to_thread(build_ui_snapshot, proj, run, home_dir=home_dir)

    @app.post('/api/map')
    async def map_route(body: UiMapUpdate, _auth: AuthDep) -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, body.project_dir, root_project, home_dir)
        req = MapWriteRequest(section=body.section, content=body.content)
        live = await asyncio.to_thread(running_server, proj / '.verifold' / 'server.json')
        if live is not None:
            await asyncio.to_thread(ControlClient(live.port, live.control_token).write_map, req)
        else:
            async with RecordFile(proj / '.verifold' / 'record.jsonl') as record:
                await set_map_as_person(LabHub(record), req)
        return await asyncio.to_thread(build_ui_snapshot, proj, 'active', home_dir=home_dir)

    @app.post('/api/say')
    async def say_route(body: UiSayPost, _auth: AuthDep) -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, body.project_dir, root_project, home_dir)
        req = SayRequest(text=body.text, reply_to=body.reply_to)
        live = await asyncio.to_thread(running_server, proj / '.verifold' / 'server.json')
        if live is not None:
            await asyncio.to_thread(ControlClient(live.port, live.control_token).say, req)
        else:
            async with RecordFile(proj / '.verifold' / 'record.jsonl') as record:
                await say_as_person(LabHub(record), req)
        return await asyncio.to_thread(build_ui_snapshot, proj, 'active', home_dir=home_dir)

    @app.post('/api/config')
    async def config_route(body: UiConfigUpdate, _auth: AuthDep) -> UiBoardSnapshot:
        proj = await asyncio.to_thread(_resolve_allowed_project, body.project_dir, root_project, home_dir)
        updates: dict[str, SettingValue] = {}
        if body.preflight is not None:
            updates['preflight'] = body.preflight
        if body.deep_research is not None:
            updates['deep_research'] = body.deep_research
        if body.sandbox is not None:
            updates['sandbox'] = body.sandbox
        if body.seats is not None:
            updates['seats'] = body.seats.strip() or None
        if body.deliverable is not None:
            updates['deliverable'] = body.deliverable.strip() or None
        await asyncio.to_thread(
            save_settings_patch,
            proj,
            updates,
            is_global=body.is_global,
            home_dir=home_dir,
        )
        return await asyncio.to_thread(build_ui_snapshot, proj, 'active', home_dir=home_dir)

    return app
