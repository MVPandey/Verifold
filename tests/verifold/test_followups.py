from datetime import UTC, datetime
from pathlib import Path

import pytest
from benchmarks.followups import Change, Experiment, Review, audit

from verifold.protocol import (
    PERSON,
    AgentJoined,
    Check,
    LabOpened,
    MapUpdated,
    Message,
    NotesUpdated,
    Objection,
    Plan,
    Posted,
    Result,
    Task,
)
from verifold.runner import run_git
from verifold.store import RecordFile

NOW = datetime.now(UTC)


@pytest.fixture
async def lab(tmp_path: Path) -> Path:
    await run_git('init', '-b', 'main', cwd=tmp_path)
    (tmp_path / 'observations').write_text('Held-out gap: 0.0')
    await run_git('add', 'observations', cwd=tmp_path)
    await run_git('commit', '-m', 'Measure the held-out gap', cwd=tmp_path)
    sha = (await run_git('rev-parse', 'HEAD', cwd=tmp_path)).strip()
    posts = (
        Result(id='p-4', thread='t-4', author='a', text='Accuracy improved on train.'),
        Check(
            id='p-5',
            thread='t-4',
            author='b',
            text='The training and test splits share ticket IDs.',
            method='code_read',
            outcome='inconclusive',
            reply_to='p-4',
        ),
        Plan(id='p-6', thread='t-4', author='a', text='Try a fresh split.', builds_on=('p-5',)),
        Result(id='p-7', thread='t-4', author='a', text='No gain on fresh data.', reply_to='p-6', commit=sha),
        Message(id='p-8', thread='t-4', author='b', text='The fresh split covers only one region.', reply_to='p-7'),
        Message(id='p-9', thread='t-4', author='a', text='Agreed. Train only.', reply_to='p-8'),
        Objection(id='p-10', thread='t-4', author='b', text='Test class balance.', reply_to='p-9'),
        Task(id='p-11', thread='t-4', author=PERSON, text='Try balanced classes.'),
        Plan(id='p-12', thread='t-4', author='a', text='Run balanced split.', reply_to='p-11'),
        Plan(id='p-13', thread='t-4', author='b', text='Check balance.', reply_to='p-12'),
        Check(
            id='p-14',
            thread='t-4',
            author='b',
            text='Reviewed.',
            method='code_read',
            outcome='holds',
            reply_to='p-12',
            commit=sha,
        ),
        Result(id='p-15', thread='t-4', author='a', text='No improvement.', commit='d' * 40),
    )
    with RecordFile(tmp_path / '.verifold/record.jsonl') as log:
        log.append(
            LabOpened(seq=1, at=NOW, question='Does the change generalize?'),
            AgentJoined(seq=2, at=NOW, agent='a', harness='h', model='a', family='one'),
            AgentJoined(seq=3, at=NOW, agent='b', harness='h', model='b', family='two'),
            *(Posted(seq=i, at=NOW, post=p, title='Question' if i == 4 else None) for i, p in enumerate(posts, 4)),
            NotesUpdated(seq=16, at=NOW, agent='a', content='Private deliberation'),
        )
    return tmp_path


def _skip_unrelated(sheet: Path) -> Review:
    draft = Review.model_validate_json(sheet.read_bytes())
    return Review(snapshot=draft.snapshot, posts=dict.fromkeys(draft.posts, 'skip'))


def test_score_distinguishes_reviewed_changes_from_references(lab: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sheet = lab / 'review.json'
    audit(lab, sheet, 'prepare')
    timeline = capsys.readouterr().out
    assert 'Private deliberation' not in timeline
    assert 'code_read/inconclusive' in timeline
    with pytest.raises(FileExistsError):
        audit(lab, sheet, 'prepare')
    with pytest.raises(ValueError, match='every post'):
        audit(lab, sheet, 'score')
    review = _skip_unrelated(sheet)
    rows = review.posts
    rows['p-6'] = Experiment(
        source='p-5',
        before='p-4',
        finding='Ticket IDs overlap.',
        origin='agent',
        outcome='p-7',
        useful=True,
        why='New split ruled out transfer.',
    )
    rows['p-9'] = Change(
        source='p-8', before='p-7', finding='Only one region was sampled.', why='Retracted extrapolation to new data.'
    )
    rows['p-12'] = Experiment(
        source='p-10', origin='agent', outcome='p-15', useful=True, why='Commit no longer available.'
    )
    rows['p-13'] = Experiment(source='p-12', origin='agent', outcome='p-14', useful=True, why='A code read alone.')
    sheet.write_text(review.model_dump_json())
    audit(lab, sheet, 'score')
    report = capsys.readouterr().out
    assert 'agent\tp-4\tp-5\tp-6\tp-7\tuseful' in report
    assert 'host\t-\tp-10\tp-12\tp-15\tunverified' in report
    assert 'unknown\t-\tp-12\tp-13\tp-14\tunverified' in report
    assert 'Useful agent follow-ups / all starts 1 / 3' in report
    assert 'Challenges with a useful agent follow-up 1 / 2' in report
    assert 'Reviewer-attributed experiment changes 1' in report
    assert 'Reviewer-attributed conclusion changes 0' in report  # The later objection disputes the new conclusion.
    with RecordFile(lab / '.verifold/record.jsonl') as log:
        log.append(
            Posted(
                seq=17,
                at=NOW,
                post=Message(id='p-17', thread='t-4', author='b', text='Withdraw.', reply_to='p-10', concede=True),
            )
        )
        log.append(
            Posted(
                seq=18,
                at=NOW,
                post=Message(id='p-18', thread='t-4', author='a', text='Bad data.', reply_to='p-7', concede=True),
            )
        )
    with pytest.raises(ValueError, match='snapshot'):
        audit(lab, sheet, 'score')
    fresh = lab / 'fresh.json'
    audit(lab, fresh, 'prepare')
    revised = _skip_unrelated(fresh)
    revised.posts.update(rows)
    fresh.write_text(revised.model_dump_json())
    audit(lab, fresh, 'score')
    report = capsys.readouterr().out
    assert 'Challenges with a useful agent follow-up 0 / 1' in report
    assert 'Reviewer-attributed conclusion changes 1' in report


def test_map_steering_and_unfinished_tests_stay_in_denominator(lab: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sheet = lab / 'review.json'
    with RecordFile(lab / '.verifold/record.jsonl') as log:
        log.append(
            MapUpdated(seq=17, at=NOW, author=PERSON, section='scope', content='Try other data.', rev=1),
            Posted(seq=18, at=NOW, post=Plan(id='p-18', thread='t-4', author='a', text='Try another dataset.')),
        )
    audit(lab, sheet, 'prepare')
    review = _skip_unrelated(sheet)
    rows = review.posts
    rows['p-18'] = Experiment(source='p-15', origin='agent', outcome=None, useful=False, why='Timed out.')
    sheet.write_text(review.model_dump_json())
    audit(lab, sheet, 'score')
    output = capsys.readouterr().out
    assert 'unknown\t-\tp-15\tp-18\t-\tunfinished' in output
    assert 'Useful agent follow-ups / all starts 0 / 1' in output
    assert 'Challenges with a useful agent follow-up 0 / 2' in output


@pytest.mark.parametrize(
    ('before', 'source', 'outcome', 'error'),
    [
        ('p-4', 'p-7', 'p-7', 'earlier source'),
        ('p-5', 'p-5', 'p-7', 'prior position'),
        ('p-4', 'p-4', 'p-7', 'prior position'),
        (None, 'p-5', None, 'existing outcome'),
        (None, 'p-5', 'p-14', 'link from'),
        (None, 'p-5', 'p-4', 'distinct worker'),
    ],
)
def test_reject_invalid_chains(lab: Path, before: str | None, source: str, outcome: str | None, error: str) -> None:
    sheet = lab / 'review.json'
    audit(lab, sheet, 'prepare')
    review = _skip_unrelated(sheet)
    rows = review.posts
    rows['p-6'] = Experiment(
        source=source,
        before=before,
        finding='ID overlap' if before else None,
        origin='agent',
        outcome=outcome,
        useful=True,
        why='Bad link.',
    )
    sheet.write_text(review.model_dump_json())
    with pytest.raises(ValueError, match=error):
        audit(lab, sheet, 'score')


def test_skips_never_erase_missed_challenges_or_credit_a_duplicate_result(
    lab: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sheet = lab / 'review.json'
    audit(lab, sheet, 'prepare')
    review = _skip_unrelated(sheet)
    sheet.write_text(review.model_dump_json())
    audit(lab, sheet, 'score')
    output = capsys.readouterr().out
    assert 'Useful agent follow-ups / all starts 0 / 0' in output
    assert 'Challenges with a useful agent follow-up 0 / 2' in output
    row = Experiment(source='p-5', origin='agent', outcome='p-7', useful=True, why='Fresh split.')
    review.posts['p-7'] = row
    sheet.write_text(review.model_dump_json())
    audit(lab, sheet, 'score')
    assert 'unknown 1 / 1' in capsys.readouterr().out
    review.posts['p-6'] = row
    sheet.write_text(review.model_dump_json())
    with pytest.raises(ValueError, match='distinct worker'):
        audit(lab, sheet, 'score')


async def test_no_credit_for_an_unlinked_response_or_a_task_request(
    lab: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = (await run_git('rev-parse', 'HEAD', cwd=lab)).strip()
    with RecordFile(lab / '.verifold/record.jsonl') as log:
        log.append(
            Posted(seq=17, at=NOW, post=Result(id='p-17', thread='t-4', author='a', text='Related test.', commit=sha))
        )
    sheet = lab / 'review.json'
    audit(lab, sheet, 'prepare')
    review = _skip_unrelated(sheet)
    review.posts['p-6'] = Experiment(
        source='p-5', origin='agent', outcome='p-17', useful=True, why='No explicit response link.'
    )
    sheet.write_text(review.model_dump_json())
    audit(lab, sheet, 'score')
    assert 'Challenges with a useful agent follow-up 0 / 2' in capsys.readouterr().out
    review.posts['p-13'] = Experiment(
        before='p-8', source='p-12', origin='agent', outcome=None, useful=False, why='Just a request.'
    )
    sheet.write_text(review.model_dump_json())
    with pytest.raises(ValueError, match='peer finding'):
        audit(lab, sheet, 'score')
    review.posts['p-13'] = Change(before='p-8', source='p-12', finding='Asked to test balance.', why='No evidence.')
    sheet.write_text(review.model_dump_json())
    with pytest.raises(ValueError, match='prior position'):
        audit(lab, sheet, 'score')
