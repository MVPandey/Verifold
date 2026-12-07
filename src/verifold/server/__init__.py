"""MCP server, single-writer hub, and bounded views for member agents."""

from verifold.server.cli_views import StatusSnapshot, build_status_snapshot, format_status
from verifold.server.control import RuntimeController, apply_steer, create_daemon_app, say_as_person
from verifold.server.control_client import (
    CloseRequest,
    CloseResponse,
    ControlClient,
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
    'PinCommit',
    'PostDraft',
    'RuntimeController',
    'SayRequest',
    'SayResponse',
    'ServerError',
    'StatusSnapshot',
    'SteerRequest',
    'SteerResponse',
    'UnauthorizedSeat',
    'WaitResponse',
    'apply_steer',
    'build_status_snapshot',
    'clip',
    'create_daemon_app',
    'create_mcp_server',
    'format_brief',
    'format_map',
    'format_status',
    'format_thread',
    'format_threads',
    'resolve_post_thread',
    'say_as_person',
)
