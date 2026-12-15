"""Audit public research decisions against one frozen lab record, outside the runtime."""

import argparse
import hashlib
import subprocess
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import StrictBool

from verifold.protocol import (
    PERSON,
    Check,
    Headline,
    LabUpdated,
    MapUpdated,
    Objection,
    Post,
    PostId,
    Record,
    Result,
    RuledOut,
)
from verifold.society import Board, fold, is_standing, standings
from verifold.store import read_events, resolve_record_path


class Change(Record):
    """Identify the finding between a researcher's earlier and revised conclusions."""

    source: PostId
    before: PostId
    finding: Headline
    why: Headline


class Experiment(Record):
    """Review one distinct follow-up at the first public commitment to test it."""

    source: PostId
    before: PostId | None = None
    finding: Headline | None = None
    origin: Literal['agent', 'host', 'unknown']
    outcome: PostId | None
    useful: StrictBool
    why: Headline


class Review(Record):
    """Require an explicit disposition for each post, including abandoned efforts."""

    snapshot: str
    posts: dict[PostId, Experiment | Change | Literal['skip'] | None]


def pinned_experiment(project: Path, result: Post) -> bool:
    """Check that an empirical post still has a local Git commit."""
    if not result.commit or not (
        isinstance(result, Result | RuledOut)
        or (isinstance(result, Check) and result.method != 'code_read' and result.outcome != 'inconclusive')
    ):
        return False
    git = subprocess.run(
        ['git', '-C', str(project), 'cat-file', '-e', f'{result.commit}^{{commit}}'], capture_output=True, check=False
    )
    return git.returncode == 0


def audit(project: Path, sheet: Path, action: str, run: str | None = None) -> None:
    """Prepare or score a private review without writing to the lab."""
    events = read_events(resolve_record_path(project, run))
    board = fold(events)
    if not board.opened_at:
        raise ValueError('Select a lab with an opening event.')
    digest = hashlib.sha256()
    interventions: set[int] = set()
    for event in events:
        digest.update(event.model_dump_json().encode())
        if (isinstance(event, MapUpdated) and event.author == PERSON) or (
            isinstance(event, LabUpdated) and event.by == PERSON
        ):
            interventions.add(event.seq)
    snapshot = digest.hexdigest()
    ids = dict.fromkeys(e.post.id for e in board.posts)
    if action == 'prepare':
        with sheet.open('x', encoding='utf-8') as stream:
            print(Review(snapshot=snapshot, posts=ids).model_dump_json(indent=2), file=stream)
        for entry in board.posts:
            post = entry.post
            links = ','.join(post.builds_on)
            check = f'{post.method}/{post.outcome}' if isinstance(post, Check) else post.kind
            print(
                post.id, post.author, check, post.reply_to or '-', links or '-', post.commit or '-', post.text, sep='\t'
            )
        return
    review = Review.model_validate_json(sheet.read_bytes())
    if review.snapshot != snapshot or review.posts.keys() != ids.keys() or None in review.posts.values():
        raise ValueError('Review every post in this exact snapshot before scoring.')
    interventions.update(e.seq for e in board.posts if e.post.author == PERSON)
    score(project, board, review, interventions)


def score(project: Path, board: Board, review: Review, interventions: set[int]) -> None:
    """Count reviewed experiments, changes and explicit challenges with a useful response."""
    entries = {e.post.id: e for e in board.posts}
    standing = standings(board)
    challenges: set[PostId] = set()
    starts: Counter[str] = Counter()
    useful: Counter[str] = Counter()
    answered: set[PostId] = set()
    used: set[PostId] = set()
    changes: Counter[str] = Counter()
    directed: set[PostId] = set()
    for entry in board.posts:
        post = entry.post
        if (
            post.author != PERSON
            and is_standing(standing[post.id])
            and (isinstance(post, Objection) or (isinstance(post, Check) and post.outcome != 'holds'))
        ):
            challenges.add(post.id)
        links = (*post.builds_on, post.reply_to)
        if post.author == PERSON or any(link in directed for link in links):
            directed.add(post.id)
        row = review.posts[post.id]
        if row is None or row == 'skip':
            continue
        source = entries.get(row.source)
        if source is None or source.seq >= entry.seq:
            raise ValueError(f'{post.id} needs an earlier source.')
        if bool(row.before) != bool(row.finding):
            raise ValueError(f'{post.id} needs both the prior position and the peer finding.')
        if row.before:
            before = entries.get(row.before)
            if (
                before is None
                or before.seq >= source.seq
                or before.post.author != post.author
                or PERSON in (post.author, source.post.author)
                or post.author == source.post.author
                or source.post.kind in {'ask', 'task', 'plan'}
                or row.source not in links
            ):
                raise ValueError(f'{post.id} needs a prior position and a direct link to a different worker.')
            if is_standing(standing[post.id]) and is_standing(standing[row.source]):
                effect = 'experiment' if isinstance(row, Experiment) else 'conclusion'
                changes[effect] += 1
                print(
                    effect,
                    source.post.author,
                    '->',
                    post.author,
                    row.before,
                    row.source,
                    post.id,
                    row.finding,
                    row.why,
                    sep='\t',
                )
        if isinstance(row, Change):
            continue
        origin = row.origin
        if PERSON in (source.post.author, post.author) or any(
            link and entries[link].post.author == PERSON for link in links
        ):
            origin = 'host'
        elif origin == 'agent' and (
            row.outcome == post.id
            or post.kind not in {'plan', 'task', 'message'}
            or post.id in directed
            or row.source in directed
            or any(source.seq < seq <= entry.seq for seq in interventions)
        ):
            origin = 'unknown'
        starts[origin] += 1
        outcome = entries.get(row.outcome) if row.outcome else None
        status = 'unfinished'
        if outcome is not None:
            result = outcome.post
            if outcome.seq < entry.seq or result.id in used or result.author == PERSON:
                raise ValueError(f'{post.id} needs a distinct worker outcome at or after the decision.')
            evidence = (*result.builds_on, result.reply_to)
            if result.author != post.author and post.id not in evidence:
                raise ValueError(f'{post.id} needs a link from the worker who ran the test.')
            used.add(result.id)
            status = 'unverified' if row.useful else 'no change'
            if (
                row.useful
                and is_standing(standing[result.id])
                and is_standing(standing[post.id])
                and pinned_experiment(project, result)
            ):
                status = 'useful'
                useful[origin] += 1
                if (
                    origin == 'agent'
                    and row.source in challenges
                    and row.source in links
                    and (row.source in evidence or post.id in evidence)
                ):
                    answered.add(row.source)
        elif row.outcome or row.useful:
            raise ValueError(f'{post.id} needs an existing outcome for a useful test.')
        print(
            origin, row.before or '-', row.source, post.id, row.outcome or '-', status, post.author, row.why, sep='\t'
        )
    print('Useful follow-ups / all starts', useful.total(), '/', starts.total())
    for origin in ('agent', 'host', 'unknown'):
        print(origin, useful[origin], '/', starts[origin])
    print('Useful agent follow-ups / all starts', useful['agent'], '/', starts.total())
    print('Challenges with a useful agent follow-up', len(answered), '/', len(challenges))
    if challenges - answered:
        print('Challenges without a documented useful agent test', *sorted(challenges - answered))
    print('Reviewer-attributed experiment changes', changes['experiment'])
    print('Reviewer-attributed conclusion changes', changes['conclusion'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'score'])
    parser.add_argument('project', type=Path)
    parser.add_argument('sheet', type=Path)
    parser.add_argument('--run')
    args = parser.parse_args()
    audit(args.project, args.sheet, args.action, args.run)
