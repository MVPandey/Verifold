"""Implementation of `verifold doctor` environment and harness readiness checks."""

import argparse
import logging
import secrets
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from verifold.harnesses import HARNESS_CATALOG
from verifold.protocol.posts import Record
from verifold.runner import RunnerError, SeatLaunch, default_seat_spec, open_acp_seat, serve_localhost
from verifold.server import LabHub, create_mcp_server
from verifold.store import LabSettings, RecordFile, load_settings

__all__ = ('DoctorReport', 'build_doctor_report', 'check_harnesses', 'format_doctor_report', 'run_doctor')


class HarnessCheck(Record):
    """Readiness status for one configured ACP harness."""

    name: str
    title: str
    family: str
    executable: str
    executable_found: bool
    adapter: str
    adapter_found: bool
    ready: bool
    models: tuple[str, ...] = ()
    error: str | None = None


class DoctorReport(Record):
    """Structured readiness snapshot returned by `verifold doctor`."""

    ok: bool
    python_version: str
    git_found: bool
    uv_found: bool
    node_found: bool
    npx_found: bool
    skills_installed: tuple[str, ...]
    harnesses: tuple[HarnessCheck, ...]
    auto_seats_limit: int | None = None
    recommended_seats: str | None = None


async def _check_harness(launch: SeatLaunch) -> HarnessCheck:
    spec = launch.harness
    check = HarnessCheck(
        name=spec.name,
        title=spec.title,
        family=spec.family,
        executable=spec.executable,
        executable_found=shutil.which(spec.executable) is not None,
        adapter=spec.command[0],
        adapter_found=shutil.which(spec.command[0]) is not None,
        ready=False,
    )
    if not (check.executable_found and check.adapter_found):
        return check

    launch.worktree.mkdir()
    try:
        async with open_acp_seat(launch) as session:
            return check.model_copy(update={'ready': True, 'models': session.models})
    except RunnerError as exc:
        return check.model_copy(update={'error': str(exc)})
    except (EOFError, OSError, RuntimeError, ValueError):
        return check.model_copy(update={'error': 'ACP session failed. Check the CLI and sign-in.'})


async def check_harnesses(
    settings: LabSettings, *, automatic: bool = False, timeout: float = 10.0
) -> tuple[tuple[HarnessCheck, ...], str | None]:
    """Try installed harnesses one at a time. Automatic starts skip redundant sessions."""
    custom = settings.harness_map()
    checks: list[HarnessCheck] = []
    ready: dict[str, str] = {}
    with TemporaryDirectory(prefix='verifold-doctor-') as tmp, RecordFile(Path(tmp) / 'record.jsonl') as record:
        hub = LabHub(record)
        async with serve_localhost(create_mcp_server(hub).streamable_http_app()) as port:
            for index, spec in enumerate({**HARNESS_CATALOG, **custom}.values()):
                family = spec.family.strip().casefold()
                if automatic and family in ready:
                    continue
                seat = f'probe-{index}'
                token = secrets.token_urlsafe(24)
                hub.set_seat_token(seat, token)
                launch = SeatLaunch(
                    seat=seat,
                    harness=spec,
                    worktree=Path(tmp) / seat,
                    common_dir=Path(tmp),
                    mcp_url=f'http://127.0.0.1:{port}/mcp',
                    bearer_token=token,
                    allow_permissions=False,
                    startup_timeout=timeout,
                    sandbox=bool(settings.sandbox),
                )
                check = await _check_harness(launch)
                checks.append(check)
                if check.ready:
                    ready.setdefault(family, spec.name)
                    if automatic and len(ready) >= (settings.auto_seats_limit or 4):
                        break
    if not ready:
        return tuple(checks), None
    lineup = default_seat_spec(
        custom, auto_seats_limit=settings.auto_seats_limit, is_ready=lambda spec: spec.name in ready.values()
    )
    return tuple(checks), lineup


async def build_doctor_report(project_dir: Path, *, home_dir: Path | None = None) -> DoctorReport:
    """Inspect host tools, ACP harnesses, and installed skill files."""
    resolved_home = (home_dir if home_dir is not None else Path.home()).resolve()
    settings = load_settings(project_dir, home_dir=resolved_home)
    checks, recommended_seats = await check_harnesses(settings)

    skill_targets = (
        resolved_home / '.claude' / 'skills' / 'verifold' / 'SKILL.md',
        resolved_home / '.agents' / 'skills' / 'verifold' / 'SKILL.md',
    )
    installed = tuple(str(path) for path in skill_targets if path.is_file())
    git_ok = shutil.which('git') is not None
    return DoctorReport(
        ok=git_ok and bool(recommended_seats),
        python_version=sys.version.split()[0],
        git_found=git_ok,
        uv_found=shutil.which('uv') is not None,
        node_found=shutil.which('node') is not None,
        npx_found=shutil.which('npx') is not None,
        skills_installed=installed,
        harnesses=checks,
        auto_seats_limit=settings.auto_seats_limit,
        recommended_seats=recommended_seats,
    )


def format_doctor_report(report: DoctorReport) -> str:
    """Format `DoctorReport` into plain technical terminal lines."""
    label = ('missing', 'ok')
    lines = [
        f'Verifold doctor: {"ready" if report.ok else "action needed"}',
        f'  python {report.python_version}: ok',
        f'  git:  {label[report.git_found]}',
        f'  uv:   {label[report.uv_found]}',
        f'  node: {label[report.node_found]} (npx: {label[report.npx_found]})',
        'Harnesses:',
    ]
    for item in report.harnesses:
        if item.ready:
            detail = f'ready ({item.family})'
            if item.models:
                detail += f'  models: {", ".join(item.models)}'
        elif item.error:
            detail = item.error
        elif not item.executable_found:
            detail = f'missing CLI {item.executable!r}'
        else:
            detail = f'missing adapter runner {item.adapter!r} (install Node.js 20+)'
        lines.append(f'  {item.name:<12} {detail}')

    cap_suffix = f' (auto_seats_limit={report.auto_seats_limit})' if report.auto_seats_limit is not None else ''
    recommended = report.recommended_seats or 'none'
    lines.append(f'Recommended seats: {recommended}{cap_suffix}')

    if report.skills_installed:
        lines.append(f'Agent skill: installed ({len(report.skills_installed)} paths)')
    else:
        lines.append('Agent skill: not installed (run: verifold skill)')

    if not report.git_found:
        lines.append('Next step: install Git so Verifold can create isolated worktrees.')
    elif not report.ok:
        lines.append(
            'Next step: install and sign in to claude, codex, agy, or gemini (plus Node.js 20+ for claude/codex).'
        )
    return '\n'.join(lines)


async def run_doctor(args: argparse.Namespace, project_dir: Path) -> int:
    """Run `verifold doctor` and return `0` when ready or `1` when prerequisites are missing."""
    # ACP libraries log malformed output from incompatible CLIs as tracebacks.
    logging.basicConfig(level=logging.CRITICAL)
    report = await build_doctor_report(project_dir)
    if args.as_json:
        print(report.model_dump_json())
    else:
        print(format_doctor_report(report))
    return 0 if report.ok else 1
