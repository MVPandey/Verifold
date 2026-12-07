"""Self-contained zero-npm single-file HTML renderer for `verifold view` and `verifold ui`."""

import html
import json
from importlib.resources import files

from verifold.server.ui_payload import UiBoardSnapshot, safe_json_for_html

__all__ = ('render_ui_html',)


def render_ui_html(snapshot: UiBoardSnapshot, *, live_token: str | None = None) -> str:
    """Render a self-contained single-file HTML document for `snapshot`."""
    template = files('verifold.server').joinpath('ui_template.html').read_text(encoding='utf-8')
    title = html.escape(f'Verifold - {snapshot.project_name}')
    data_json = safe_json_for_html(snapshot)
    live_json = (
        json.dumps({'token': live_token}).replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    )
    return (
        template.replace('__VF_TITLE__', title)
        .replace('__VF_LIVE_JSON__', live_json)
        .replace('__VF_SNAPSHOT_JSON__', data_json)
    )
