import csv
import json
from pathlib import Path

import pytest
from benchmarks.decision import prepare, score
from pydantic import ValidationError


def test_fresh_tickets_reveal_each_mechanism_without_access_to_key(tmp_path: Path) -> None:
    root = tmp_path / 'pilot'
    prepare(root, seed=73)
    sheet = json.loads((root / 'review.json').read_text())
    assert {case['answer'] for case in sheet.values()} == {'offer', 'acceptance', 'mix', 'none'}
    for name, case in sheet.items():
        public = root / name
        assert {p.name for p in public.iterdir()} == {'history.csv', 'replay.csv'}
        holdout = root / f'{name}-holdout'
        for file in ('history.csv', 'replay.csv'):
            assert (holdout / file).read_bytes() != (public / file).read_bytes()
        for folder in (public, holdout):
            with (folder / 'history.csv').open() as stream:
                history = list(csv.DictReader(stream))
            assert 'offered' not in history[0]
            imbalance = sum(row['complex'] == row['angry'] for row in history) / len(history)
            with (folder / 'replay.csv').open() as stream:
                rows = list(csv.DictReader(stream))
            pairs = list(zip(rows[::2], rows[1::2], strict=True))
            assert all(a['ticket'] == b['ticket'] and a['complex'] == b['complex'] for a, b in pairs)
            if any(a['offered'] != b['offered'] for a, b in pairs):
                answer = 'offer'
            elif any(a['escalated'] != b['escalated'] for a, b in pairs):
                answer = 'acceptance'
            else:
                answer = 'mix' if imbalance > 0.65 else 'none'
            assert answer == case['answer']


def test_matched_scoring_counts_failures_and_rejects_missing_controls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / 'pilot'
    prepare(root, seed=78)
    path = root / 'review.json'
    with pytest.raises(ValueError, match='elapsed'):
        score(path)
    cases = json.loads(path.read_bytes())
    for case in cases.values():
        for workflow in ('native', 'independent', 'verifold'):
            case[workflow].update(
                hands_on=15,
                elapsed=480,
                revision='a1b2c3d',
                finding=case['answer'],
                next_test='Replay on fresh cases',
                reproduced=True,
                changed_decision=True,
                in_scope=True,
            )
    first, second, third, fourth = cases.values()
    first['native']['hands_on'] = 15.1
    first['independent']['revision'] = None
    second['verifold']['finding'] = 'inconclusive'
    second['independent']['reproduced'] = False
    third['native']['finding'] = 'wrong mechanism'
    third['verifold']['elapsed'] = 481
    fourth['native']['changed_decision'] = False
    fourth['independent']['in_scope'] = False
    path.write_text(json.dumps(cases))
    score(path)
    rows = capsys.readouterr().out.splitlines()
    assert rows[1:] == [
        'case-1\toutside limits\tunverified\tuseful',
        'case-2\tuseful\tunverified\tinconclusive',
        'case-3\twrong\tuseful\toutside limits',
        'case-4\tunchanged\toutside limits\tuseful',
        'useful\t1\t1\t2',
    ]
    del first['native']
    path.write_text(json.dumps(cases))
    with pytest.raises(ValidationError, match='native'):
        score(path)
