"""The `verifold` command."""

import argparse
import asyncio
import os
import signal
import sys
import webbrowser
from collections.abc import Callable, Coroutine, Mapping, Sequence
from contextlib import suppress
from functools import partial
from importlib.metadata import version
from pathlib import Path

from pydantic import ValidationError

from verifold import DISTRIBUTION
from verifold.app import SERVER_FILE, ServeHooks, ServeOptions, serve, stop_lab
from verifold.harnesses.catalog import CATALOG, HarnessEntry, available, catalog_with
from verifold.protocol.agents import MAX_AGENTS, AgentChoice, one_family
from verifold.protocol.app import AllowanceRequest, OpenToRead, StartRequest
from verifold.protocol.deliverables import FINDINGS_RECORD
from verifold.protocol.spare import SeatChoice, SeatGrant
from verifold.runner.errors import NoAgentFolder, NoFileManager, RunnerError
from verifold.runner.folders import LAB_FOLDER, agents_folder, open_folder, real_folder
from verifold.runner.jobs import Job, Sweep
from verifold.server.errors import ServerError, SetupRejected
from verifold.server.reader import serve_to_read
from verifold.store.errors import NoRecord, SettingsInvalid, StoreError
from verifold.store.new_lab import DeskSource, new_lab
from verifold.store.server_file import mark_opens, named_server, running_server
from verifold.store.settings_file import is_home, read_levels, settings_of

STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
"""Ctrl+C, a plain `kill`, and a closed terminal. Each one stops the lab in the same way."""

STOPPING = 'Stopping the agents and the processes that they started.'
STOPPING_READ = 'Stopping the server.'
"""What the command says at the first stop signal: for a lab that runs, and for a lab that is open to read."""

OPEN_SIGNAL = signal.SIGUSR1
"""What `verifold open` sends to the server. The server then prints the lab's link and opens it in the browser."""

_REPORTED = (RunnerError, StoreError, ServerError)


def main(argv: Sequence[str] | None = None) -> None:
    """
    Parse the arguments and run the command.

    `verifold` serves the folder: the setup screen, or the lab that the folder holds. `verifold run` starts a lab on a
    question from the command line. `verifold read` serves the folder's lab to read, and starts nothing. `verifold
    stop` stops the folder's lab from another terminal. `verifold folder` shows where the lab's agents work.

    Args:
        argv: The arguments after the program name. `None` reads them from `sys.argv`.

    """
    args = _parser().parse_args(argv)
    if args.command == 'read':
        # The read comes first, and it reaches nothing below: no start, no settings for a start, and no server that
        # runs a lab.
        _read(open_browser=not args.no_browser)
        return
    if args.command == 'stop':
        _stop()
        return
    if args.command == 'open':
        _open()
        return
    if args.command == 'folder':
        _folder(args.agent, open_it=not args.no_browser)
        return
    try:
        start, plan = _start(args) if args.command == 'run' else (None, ())
    except (ValidationError, SettingsInvalid, SetupRejected) as error:
        sys.exit(f'verifold: {error}')
    _say(f'Serving Verifold for {Path.cwd()}. Its record is .verifold/record.jsonl. Press Ctrl+C to stop.')
    try:
        links: list[str] = []
        announce = partial(_announce, links, open_browser=not args.no_browser)
        options = ServeOptions(desktop=not args.no_browser)
        # The plan shows after the checks of the folder, so that it never comes before an error about the folder, and
        # before the agents join, so that the person reads which seats start, and which one is the desk, first.
        hooks = ServeHooks(starting=partial(_say_each, plan), ready=announce, swept=_report)
        serving = serve(Path.cwd(), start, options=options, hooks=hooks)
        asyncio.run(_until_stopped(serving, partial(_open_again, links, open_browser=not args.no_browser)))
    except KeyboardInterrupt:
        pass  # Ctrl+C came before the event loop took over the signal.
    except (BaseExceptionGroup, *_REPORTED) as error:
        sys.exit(f'verifold: {_reported(error)}')
    _say('Stopped. Run `verifold` here again to come back.')


def _reported(error: BaseException) -> BaseException:
    # Errors from starting a lab come out of the server's task group, wrapped in a group.
    if isinstance(error, BaseExceptionGroup):
        known = error.subgroup(_REPORTED)
        if known is None:
            raise error
        return _reported(known.exceptions[0])
    return error


def _start(args: argparse.Namespace) -> tuple[StartRequest, tuple[str, ...]]:
    """
    Return what `verifold run` starts and the lines that say it: the command line's choices, then the saved ones.

    The saved choices for new labs fill in what the command line leaves out, by the rule of `new_lab`, which the app's
    start follows too: a project's file makes the lab stricter and never looser. The command prints a line for each
    thing that the lab leaves out. Under `--ask-me`, no saved agent gets a mode.

    Raises:
        SetupRejected: The command line names no seat, and no harness that Verifold knows is on this computer.

    """
    project = Path.cwd()
    values = read_levels(project)
    catalog = catalog_with(settings_of(values).harnesses)
    ready = tuple(name for name, entry in catalog.items() if available(entry))
    seats = tuple(_agent(value) for value in args.agent or ())
    lab = new_lab(values, ready, home=is_home(project), seats=seats, ask_me=args.ask_me)
    choices = lab.choices
    _say_each(choices.notes)
    if not choices.agents:
        raise SetupRejected(
            f'No harness that Verifold knows is on this computer: {", ".join(catalog)}. Install one, or add one to '
            '~/.verifold/settings.json.'
        )
    saved = choices.spare_seats if choices.spare_seats.seats else None
    record = (FINDINGS_RECORD,) if lab.findings_record and not args.no_findings_record else ()
    start = StartRequest(
        question=args.question,
        agents=choices.agents,
        auto_mode=choices.auto_mode,
        # Zero on the command line means no time limit.
        minutes=choices.minutes if args.minutes is None else args.minutes or None,
        allow=tuple(args.allow or ()),
        budget_tokens=choices.budget_tokens if args.budget_tokens is None else args.budget_tokens,
        budget_dollars=choices.budget_dollars if args.budget_dollars is None else args.budget_dollars,
        coordinator_tokens_per_hour=args.coordinator_tokens_per_hour,
        # A deliverable is the person's own sentence for this lab, as the question is. No settings file holds one:
        # the files say only whether the lab starts with the record of findings, whose sentence is Verifold's.
        deliverables=tuple(dict.fromkeys((*record, *(args.deliverable or ())))),
        # An allowance comes from the person's own command line only. No settings file holds one.
        allowance=_allowance(args.allowance) if args.allowance else None,
        # The command line's grant takes the place of the saved one and of Verifold's default.
        spare_seats=_spare_seats(args.spare_seats, args.spare_seat or (), catalog) or saved,
    )
    return start, _plan(start, catalog, _desk_line(lab.desk, start.agents))


def _desk_line(source: DeskSource, agents: tuple[AgentChoice, ...]) -> str:
    # How the command names the desk: the seat that the person marked, or the one that it added, and why.
    desk = next((choice for choice in agents if choice.desk), None)
    if desk is None:
        return NO_ROOM_FOR_DESK.format(most=MAX_AGENTS)
    if source == 'marked':
        return f'{DESK_MARKED.format(seat=_desk_words(desk))} {DESK_IS}'
    added = DESK_SAVED if source == 'saved' else DESK_FIRST
    return f'{added.format(seat=_desk_words(desk))} {DESK_IS} {DESK_CHOICE}'


def _spare_seats(seats: int | None, kinds: Sequence[str], catalog: Mapping[str, HarnessEntry]) -> SeatGrant | None:
    """
    Return the grant of spare seats that `--spare-seats` and `--spare-seat` give, or `None` without them.

    Raises:
        SetupRejected: One flag comes without the other, or a kind names a harness that Verifold does not know.

    """
    if seats is None and not kinds:
        return None
    if seats is None or not kinds:
        raise SetupRejected(
            '--spare-seats gives the number of agents that the coordinator may add by itself, and --spare-seat '
            'names each kind of seat that it may add. Give both.'
        )
    choices = []
    for kind in kinds:
        harness, _, rest = kind.partition(':')
        model, _, rest = rest.partition(':')
        effort, _, mode = rest.partition(':')
        if harness not in catalog:
            raise SetupRejected(f'--spare-seat {kind}: unknown harness {harness}. Choose from: {", ".join(catalog)}.')
        choices.append(SeatChoice(harness=harness, model=model or None, effort=effort or None, mode=mode or None))
    return SeatGrant(seats=seats, choices=tuple(dict.fromkeys(choices)))


NOTHING_STARTS = 'Every seat is on call, so no agent starts until a post names one'
"""What `verifold run` adds when the lab that it starts has only on-call seats."""

ONE_FAMILY = (
    'Every seat is of one model family, {family}. An independent check is a check by an agent of another family, '
    'and without one no result can stand as held up.'
)
"""What `verifold run` says when every seat of the lab that it starts is of one model family, as the setup does."""

DESK_MARKED = 'The desk is the seat that you marked: {seat}.'
DESK_SAVED = 'No seat is marked as the desk, so the desk comes from your saved choices for new labs: {seat}.'
DESK_FIRST = "No seat is marked as the desk, so the desk is a seat of the first seat's harness: {seat}."
"""How `verifold run` names the desk: the seat that the person marked, or the one that it added, and why."""

DESK_IS = (
    "It answers you in the desk chat and acts on your word, and it does none of the lab's work. It is one more agent, "
    'and it takes a turn only when you write to it.'
)
"""What the desk is, and what it costs, after the line that names it."""

DESK_CHOICE = 'To make another seat the desk, add `desk` after the comma of its `--agent`.'
"""How the person chooses the desk, after a desk that `verifold run` added."""

NO_ROOM_FOR_DESK = (
    'The lab has no desk: its seats start {most} agents, the most that a lab has. For a desk, start fewer agents, or '
    'add `desk` after the comma of an `--agent`.'
)
"""What `verifold run` says when the seats leave no room for the desk."""


def _plan(start: StartRequest, catalog: Mapping[str, HarnessEntry], desk: str) -> tuple[str, ...]:
    # What `verifold run` starts, in words, so that the person sees the saved choices that it used: the seats of the
    # work, then the desk. A seat has the family that the person stated, or else its harness's. A harness that the
    # lab cannot start states none. The desk is no part of the lab's work and checks nothing, so its family does not
    # count.
    working = tuple(choice for choice in start.agents if not choice.desk)
    entries = tuple(catalog.get(choice.harness) for choice in working)
    families = tuple(choice.family or entry.family for choice, entry in zip(working, entries, strict=True) if entry)
    family = one_family(families) if all(entries) else None
    started = f'Starting a lab with {_started(start, working)}.'
    return (started, desk, *((ONE_FAMILY.format(family=family),) if family else ()))


def _started(start: StartRequest, working: tuple[AgentChoice, ...]) -> str:
    agents = ', '.join(_agent_words(choice) for choice in working) or 'no agent but the desk'
    time = f'a time limit of {start.minutes} min' if start.minutes else 'no time limit'
    # The desk waits for the person, so it starts nothing by itself either.
    waits = f'. {NOTHING_STARTS}' if working and all(choice.on_call for choice in working) else ''
    wanted = len(start.deliverables)
    record = ''
    if FINDINGS_RECORD in start.deliverables:
        record = ': the record of findings' if wanted == 1 else ', the record of findings among them'
    deliverables = f'; {wanted} {"deliverable" if wanted == 1 else "deliverables"}{record}' if wanted else ''
    spend = (
        *((f'{start.budget_tokens:,} tokens',) if start.budget_tokens else ()),
        *((f'{start.budget_dollars:g} dollars',) if start.budget_dollars else ()),
    )
    budget = f'; a budget of {" and ".join(spend)}' if spend else ''
    given = start.allowance
    allowance = (
        f'; an allowance of {given.per_action} {given.unit} an action and {given.total} {given.unit} in all for '
        f'{given.minutes} min, recorded and not enforced'
        if given
        else ''
    )
    granted = start.spare_seats
    spare = (
        f'; {granted.seats} spare {"seat" if granted.seats == 1 else "seats"} that the coordinator may fill by itself: '
        f'{", ".join(_kind_words(choice) for choice in granted.choices)}'
        if granted and granted.seats
        else ''
    )
    mode = 'auto mode' if start.auto_mode else 'no auto mode'
    return f'{agents}; {mode}; {time}{budget}{spare}{allowance}{deliverables}{waits}'


def _kind_words(choice: SeatChoice) -> str:
    details = [
        detail
        for detail in (choice.model, choice.effort and f'{choice.effort} effort', choice.mode and f'{choice.mode} mode')
        if detail
    ]
    return f'{choice.harness} ({", ".join(details)})' if details else choice.harness


def _agent_words(choice: AgentChoice) -> str:
    details = _details(choice)
    agents = f'{choice.count} {choice.harness}'
    return f'{agents} ({", ".join(details)})' if details else agents


def _desk_words(desk: AgentChoice) -> str:
    # The desk's line says that it is the desk, so its details leave the mark out and always name the model.
    details = _details(desk.model_copy(update={'desk': False}))
    return f'{desk.harness} ({", ".join(details if desk.model else ["your default model", *details])})'


def _details(choice: AgentChoice) -> list[str]:
    return [
        detail
        for detail in (
            choice.model,
            choice.effort and f'{choice.effort} effort',
            choice.mode and f'{choice.mode} mode',
            choice.family and f'{choice.family} family',
            choice.role and f'role: {choice.role}',
            choice.coordinator and 'coordinator',
            f'powers: {", ".join(choice.powers)}' if choice.powers else None,
            choice.on_call and 'on call',
            choice.desk and 'desk',
            choice.acting and 'acting',
        )
        if detail
    ]


async def _until_stopped(
    serving: Coroutine[None, None, None], reopen: Callable[[], None] | None = None, *, stopping: str = STOPPING
) -> None:
    """
    Serve until one of `STOP_SIGNALS` comes, and return once the agents, their processes, and the server have stopped.

    The harnesses run in their own process groups, so a signal to Verifold's group doesn't reach them. Each signal
    cancels the server instead, and the server stops the harnesses and the processes that they started. A signal that
    this process ignores stays ignored, such as SIGHUP under `nohup`. The command says `stopping` at the first signal.
    """
    task = asyncio.create_task(serving)
    loop = asyncio.get_running_loop()
    handled = [stop for stop in STOP_SIGNALS if signal.getsignal(stop) is not signal.SIG_IGN]
    for stop in handled:
        loop.add_signal_handler(stop, _stop_once, task, stopping)
    if reopen:
        loop.add_signal_handler(OPEN_SIGNAL, reopen)
    try:
        # A cancel is the normal way to stop. It reaches this await after the server has cleaned up.
        with suppress(asyncio.CancelledError):
            await task
    finally:
        for stop in handled:
            loop.remove_signal_handler(stop)
        if reopen:
            loop.remove_signal_handler(OPEN_SIGNAL)


def _stop_once(task: asyncio.Task[None], stopping: str) -> None:
    # A second Ctrl+C would cut the cleanup short and leave the agents' processes running.
    if not task.cancelling():
        task.cancel()
        _say(stopping)


def _read(*, open_browser: bool) -> None:
    """Serve this folder's lab to read until a stop signal comes. It starts no agent and writes nothing here."""
    reading = serve_to_read(Path.cwd(), ready=partial(_open_to_read, open_browser=open_browser))
    try:
        asyncio.run(_until_stopped(reading, stopping=STOPPING_READ))
    except KeyboardInterrupt:
        pass  # Ctrl+C came before the event loop took over the signal.
    except NoRecord as error:
        sys.exit(f'verifold: This folder has no lab to read. {error}')
    except _REPORTED as error:
        sys.exit(f'verifold: {error}')
    _say('Stopped. `verifold read` wrote nothing in this folder.')


def _open_to_read(link: str, opened: OpenToRead, *, open_browser: bool) -> None:
    _say(
        f'Reading the lab in {Path.cwd()}. Nothing can be sent from here, and no agent starts from here. Press Ctrl+C '
        'to stop.'
    )
    if opened.served_elsewhere:
        _say(
            'Another Verifold serves this lab now, so its record can grow. This view shows the record as it was when '
            'it opened. `verifold open` opens the running lab.'
        )
    if opened.cut:
        _say(
            f'The record ends inside an event: {opened.cut:,} bytes come after its last whole line. This view leaves '
            'them out, and the file stays as it is.'
        )
    _say(f'Open the lab to read: {link}')
    if open_browser:
        webbrowser.open(link)


def _stop() -> None:
    try:
        stopped = stop_lab(Path.cwd())
    except StoreError as error:
        sys.exit(f'verifold: {error}')
    if stopped.server:
        _say(f"Stopped the Verifold server ({stopped.server}) that served this folder's lab.")
    _report(stopped.sweep)
    if not stopped.server and not stopped.sweep.stopped:
        _say("Nothing of this folder's lab was running.")


def _report(sweep: Sweep) -> None:
    earlier = ' from an earlier run' if sweep.earlier_run else ''
    for job in sweep.stopped:
        _say(f'Stopped {_owner(job)} process{earlier}: {job.command} ({job.pid})')
    for job in sweep.paused:
        _say(f'Paused {_owner(job)} process until the lab gets more time: {job.command} ({job.pid})')
    for job in sweep.survived:
        _say(f"Couldn't stop {_owner(job)} process: {job.command} ({job.pid}). Run `kill -9 {job.pid}`.")
    for job in sweep.unmarked:
        _say(f"Left running in {_owner(job)} folder, as it may not be the lab's: {job.command} ({job.pid})")


def _owner(job: Job) -> str:
    return f"{job.agent}'s" if job.agent else "an agent's"


def _say(text: str) -> None:
    # Once the terminal closes, writing to it fails. The lab must still stop.
    with suppress(OSError):
        print(text, flush=True)


def _say_each(lines: Sequence[str]) -> None:
    for line in lines:
        _say(line)


def _announce(links: list[str], link: str, *, open_browser: bool) -> None:
    _say(f'Open the lab: {link}')
    if open_browser:
        webbrowser.open(link)
    # The link holds the person's token, so it stays in this process. `verifold open` asks this process to open it.
    links.append(link)
    mark_opens(Path.cwd() / LAB_FOLDER / SERVER_FILE)


def _open_again(links: list[str], *, open_browser: bool) -> None:
    # A server that started with --no-browser only prints the link: on a computer without a desktop, a text browser
    # would take the terminal and block the server.
    for link in links[-1:]:
        _say(f'Open the lab: {link}')
        if open_browser:
            webbrowser.open(link)


def _open() -> None:
    """Ask the server of this folder's lab to open the lab in the browser and to print its link."""
    path = Path.cwd() / LAB_FOLDER / SERVER_FILE
    server, named = running_server(path), named_server(path)
    if server is None or named is None:
        sys.exit('verifold: No Verifold server runs for this folder. Run `verifold` here to start it.')
    if not named.opens:
        sys.exit(
            'verifold: This server started with an older Verifold, or it is not ready yet, so it cannot open the lab '
            'again. The link is in the terminal that runs it, on the line "Open the lab".'
        )
    try:
        os.kill(server.pid, OPEN_SIGNAL)
    except OSError as error:
        sys.exit(f"verifold: Can't reach the server ({server.pid}): {error}")
    _say(
        'Asked the server to show the lab again. Its terminal prints the link, and it opens the lab in your browser '
        'unless it started with --no-browser.'
    )


def _folder(agent: str | None, *, open_it: bool) -> None:
    """
    Print the folder where the lab's agents work, or the folder of one agent, and open it in the file manager.

    It reads only the project's folder, so it needs no server. With `--no-browser` it only prints the path.
    """
    every = agents_folder(Path.cwd())
    agents = sorted(entry.name for entry in every.iterdir() if entry.is_dir()) if every.is_dir() else []
    if not agents:
        sys.exit('verifold: No agent has a folder here yet. Run `verifold` here and start a lab first.')
    # The name must be one of the folders, so that no argument leads out of the lab's folder.
    if agent is not None and agent not in agents:
        sys.exit(f'verifold: No agent of this lab has the folder {agent}. The folders: {", ".join(agents)}.')
    try:
        folder = real_folder(Path.cwd(), agent)
    except NoAgentFolder as error:
        sys.exit(f'verifold: {error}')
    _say(str(folder))
    if not open_it:
        return
    try:
        open_folder(folder)
    except NoFileManager as error:
        print(f'verifold: {error} The path is above.', file=sys.stderr)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='verifold', description='Run your coding agents as a research society.')
    parser.add_argument('--version', action='version', version=f'%(prog)s {version(DISTRIBUTION)}')
    parser.add_argument('--no-browser', action='store_true', help='Print the link to the app, and open no browser.')
    commands = parser.add_subparsers(dest='command')
    run = commands.add_parser('run', help='Start a lab on a question without the setup screen.')
    # SUPPRESS keeps the subcommand from resetting a --no-browser that came before `run`.
    run.add_argument('--no-browser', action='store_true', default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    run.add_argument('question', help='The question of the new lab.')
    run.add_argument(
        '--agent',
        action='append',
        metavar='HARNESS[:MODEL[:EFFORT[:MODE]]][,FACT...]',
        help=f"Add an agent: {', '.join(CATALOG)}, or a harness from your settings, with an optional model, effort, and mode. You can name a harness more than once. After a comma come the facts of the seat, each optional: role=TEXT, family=TEXT, coordinator, on-call, desk, acting. The desk answers you in the desk chat and acts on your word, and a lab has one desk at most. An acting seat acts in the world with a key of its own, and only it holds an allowance. Example: claude-code:opus,role=driver,coordinator. Default: your saved choices for new labs, or one agent of the first harness that this computer has, in the coordinator's seat. When no seat is the desk, the lab gets one: the desk of your saved choices for all projects, or else a seat of the first seat's harness with its default model. The command prints it before the agents start.",
    )
    run.add_argument(
        '--minutes',
        type=int,
        help='How long the agents may work. 0 means no time limit. You can give the lab more time from the app. Default: your saved time limit, or 120.',
    )
    run.add_argument(
        '--budget-tokens',
        type=int,
        metavar='TOKENS',
        help='The most tokens, input and output together, that the agents may spend. At that budget the agents stop, as at the time limit, until you raise it in the app. Default: your saved budget, or none.',
    )
    run.add_argument(
        '--budget-dollars',
        type=float,
        metavar='DOLLARS',
        help='The most US dollars that the agents may spend, as the harnesses report their cost. A harness that reports no cost adds nothing. Default: your saved budget, or none.',
    )
    run.add_argument(
        '--coordinator-tokens-per-hour',
        type=int,
        metavar='TOKENS',
        help="The most tokens that the coordinator's seat may spend in one hour, input and output together. At that number its next turn waits for the next hour. 0 means no limit. Default: your saved setting, or 10,000,000.",
    )
    run.add_argument(
        '--spare-seats',
        type=int,
        metavar='COUNT',
        help="Let the coordinator add up to COUNT agents by itself, of the kinds that --spare-seat names. Each add says why in one line, and the app lists it among the coordinator's moves. Default: the grant of your settings for all projects. Without one, a lab that starts with the default seat gets 3 spare seats, of one kind for each harness that this computer has. Without a grant, each add waits for your yes, unless you switch on the coordinator's power for agents.",
    )
    run.add_argument(
        '--spare-seat',
        action='append',
        metavar='HARNESS[:MODEL[:EFFORT[:MODE]]]',
        help="One kind of seat that the coordinator may add under --spare-seats. Give it once for each kind. A value that you leave out is the harness's default.",
    )
    run.add_argument(
        '--ask-me',
        action='store_true',
        help="Keep each harness's own default mode. The requests that a harness sends then come to you on the board.",
    )
    run.add_argument(
        '--allow',
        action='append',
        metavar='COMMAND',
        help='Let every agent run commands that start with COMMAND, such as ./gpu, without a question to you. Give it once for each command. You can also give a grant on the board when an agent asks.',
    )
    run.add_argument(
        '--deliverable',
        action='append',
        metavar='SENTENCE',
        help='State something that you want to hold at the end of the lab, as one sentence, such as "A script that runs the best strategy again". Give it once for each deliverable. You can add, change, and remove deliverables in the app.',
    )
    run.add_argument(
        '--no-findings-record',
        action='store_true',
        help='Leave out the record of findings, the deliverable that a new lab starts with: for every line of work, the method, the data source and how to fetch it again, the numbers, and why the line was kept or dropped. Default: your saved choices for new labs, which start with it.',
    )
    run.add_argument(
        '--allowance',
        metavar='per=AMOUNT,total=AMOUNT,unit=UNIT,minutes=N[,check=AMOUNT],for=TEXT',
        help='Let the one acting seat act in the world without a question to you, up to a bound: per is the most for one action, total the most in all, unit the unit of the amounts, minutes how long it stands, and check the cost above which an action needs a check by another agent first. for= comes last and says what it is for, in your words. The allowance is recorded, not enforced: the agent holds its own key, and the board counts what the agent declares and stops it at the limit. Example: per=10,total=100,unit=USD,minutes=600,for=Place orders on the exchange',
    )
    commands.add_parser('open', help="Open this folder's running lab in the browser again, from another terminal.")
    read = commands.add_parser(
        'read',
        help="Open this folder's lab to read, whether it runs or not. It starts no agent and changes nothing here.",
    )
    read.add_argument('--no-browser', action='store_true', default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    folder = commands.add_parser(
        'folder', help="Print the folder where this folder's agents work, and open it in the file manager."
    )
    folder.add_argument('agent', nargs='?', help="An agent's ID, such as agent-3, for that agent's folder only.")
    commands.add_parser(
        'stop', help="Stop this folder's lab from another terminal: its server, its agents, and their processes."
    )
    return parser


_ALLOWANCE_KEYS = {'per': 'per_action', 'total': 'total', 'unit': 'unit', 'minutes': 'minutes', 'check': 'check_above'}


def _allowance(value: str) -> AllowanceRequest:
    # `for=` comes last and takes the rest of the text, so the person's words can hold commas.
    rest, found, purpose = value.partition('for=')
    given: dict[str, str] = {'purpose': purpose.strip()} if found else {}
    for part in filter(None, (item.strip() for item in rest.split(','))):
        key, _, text = part.partition('=')
        if key not in _ALLOWANCE_KEYS or not text.strip():
            raise SetupRejected(
                f'--allowance: "{part}" is not a part of an allowance. Give per=, total=, unit=, minutes=, and '
                'check= with their values, and for= last.'
            )
        given[_ALLOWANCE_KEYS[key]] = text.strip()
    return AllowanceRequest.model_validate(given)


def _agent(value: str) -> AgentChoice:
    # The facts of the seat come after the first comma, so a role holds no comma here.
    seat, *facts = value.split(',')
    harness, _, rest = seat.partition(':')
    model, _, rest = rest.partition(':')
    effort, _, mode = rest.partition(':')
    given: dict[str, str | bool] = {}
    for fact in facts:
        key, _, text = fact.strip().partition('=')
        if key in ('role', 'family') and text.strip():
            given[key] = text.strip()
        elif key in ('coordinator', 'on-call', 'desk', 'acting') and not text:
            given[key.replace('-', '_')] = True
        else:
            raise SetupRejected(
                f'--agent {value}: "{fact.strip()}" is not a fact of a seat. Give role=TEXT, family=TEXT, coordinator, '
                'on-call, desk, or acting.'
            )
    return AgentChoice.model_validate(
        {'harness': harness, 'model': model or None, 'effort': effort or None, 'mode': mode or None} | given
    )
