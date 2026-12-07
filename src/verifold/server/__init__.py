"""MCP server, single-writer hub, and bounded views for member agents."""

from verifold.server.cli_views import StatusSnapshot, build_status_snapshot, format_status
from verifold.server.control import RuntimeController, apply_steer, create_daemon_app, say_as_person, set_map_as_person
from verifold.server.control_client import (
    CloseRequest,
    CloseResponse,
    ControlClient,
    MapWriteRequest,
    MapWriteResponse,
    SayRequest,
    SayResponse,
    SteerRequest,
    SteerResponse,
    WaitResponse,
)
from verifold.server.drafts import AgentPostKind, CheckDraft, PostDraft, resolve_post_thread
from verifold.server.errors import ServerError, UnauthorizedSeat
from verifold.server.hub import Clock, LabHub, PinCommit
from verifold.server.mcp_server import INSTRUCTIONS, create_mcp_server
from verifold.server.runs_view import RunSummary, list_global_runs, list_project_runs
from verifold.server.ui_app import create_ui_app
from verifold.server.ui_html import render_ui_html
from verifold.server.ui_payload import UiBoardSnapshot, build_ui_snapshot
from verifold.server.views import clip, format_brief, format_map, format_thread, format_threads

__all__ = (
    'INSTRUCTIONS',
    'AgentPostKind',
    'CheckDraft',
    'Clock',
    'CloseRequest',
    'CloseResponse',
    'ControlClient',
    'LabHub',
    'MapWriteRequest',
    'MapWriteResponse',
    'PinCommit',
    'PostDraft',
    'RunSummary',
    'RuntimeController',
    'SayRequest',
    'SayResponse',
    'ServerError',
    'StatusSnapshot',
    'SteerRequest',
    'SteerResponse',
    'UiBoardSnapshot',
    'UnauthorizedSeat',
    'WaitResponse',
    'apply_steer',
    'build_status_snapshot',
    'build_ui_snapshot',
    'clip',
    'create_daemon_app',
    'create_mcp_server',
    'create_ui_app',
    'format_brief',
    'format_map',
    'format_status',
    'format_thread',
    'format_threads',
    'list_global_runs',
    'list_project_runs',
    'render_ui_html',
    'resolve_post_thread',
    'say_as_person',
    'set_map_as_person',
)
