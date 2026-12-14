"""Implementation of `verifold doctor` environment and harness readiness checks."""

import argparse
import shutil
import sys
from pathlib import Path

from verifold.harnesses import HARNESS_CATALOG, HarnessSpec
from verifold.protocol.posts import Record
from verifold.runner import default_seat_spec
from verifold.store import load_settings

__all__ = ('DoctorReport', 'build_doctor_report', 'format_doctor_report', 'run_doctor')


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


def _check_harness(spec: HarnessSpec) -> HarnessCheck:
    exe_ok = shutil.which(spec.executable) is not None
    adapter = spec.command[0]
    adapter_ok = shutil.which(adapter) is not None
    return HarnessCheck(
        name=spec.name,
        title=spec.title,
        family=spec.family,
        executable=spec.executable,
        executable_found=exe_ok,
        adapter=adapter,
        adapter_found=adapter_ok,
        ready=exe_ok and adapter_ok,
    )


def build_doctor_report(project_dir: Path, *, home_dir: Path | None = None) -> DoctorReport:
    """Inspect host tools, ACP harnesses, and installed skill files."""
    resolved_home = (home_dir if home_dir is not None else Path.home()).resolve()
    settings = load_settings(project_dir, home_dir=resolved_home)
    custom_harnesses = settings.harness_map()
    merged_specs: dict[str, HarnessSpec] = {**HARNESS_CATALOG, **custom_harnesses}
    checks = tuple(_check_harness(spec) for spec in merged_specs.values())

    skill_targets = (
        resolved_home / '.claude' / 'skills' / 'verifold' / 'SKILL.md',
        resolved_home / '.agents' / 'skills' / 'verifold' / 'SKILL.md',
    )
    installed = tuple(str(path) for path in skill_targets if path.is_file())
    git_ok = shutil.which('git') is not None
    any_ready = any(item.ready for item in checks)
    recommended_seats = (
        default_seat_spec(custom_harnesses, auto_seats_limit=settings.auto_seats_limit) if any_ready else None
    )
    return DoctorReport(
        ok=git_ok and any_ready,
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
        lines.append('Next step: install and sign in to claude, codex, or gemini (plus Node.js 20+ for claude/codex).')
    return '\n'.join(lines)


def run_doctor(args: argparse.Namespace, project_dir: Path) -> int:
    """Run `verifold doctor` and return `0` when ready or `1` when prerequisites are missing."""
    report = build_doctor_report(project_dir)
    if args.as_json:
        print(report.model_dump_json())
    else:
        print(format_doctor_report(report))
    return 0 if report.ok else 1
