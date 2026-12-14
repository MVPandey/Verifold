"""Prepare a blind rehearsal and score matched research decisions outside the lab."""

import argparse
import csv
import random
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, NonNegativeFloat, PositiveFloat, StringConstraints, TypeAdapter

type Mechanism = Literal['offer', 'acceptance', 'mix', 'none']
type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_WORKFLOWS: Final = ('native', 'independent', 'verifold')


class Attempt(BaseModel):
    """Record a frozen submission and its independent review, including failures."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True, allow_inf_nan=False)
    hands_on: NonNegativeFloat
    elapsed: PositiveFloat | None
    spend_usd: NonNegativeFloat | None
    gpu_hours: NonNegativeFloat | None
    revision: Text | None
    finding: Text
    next_test: Text | None
    reproduced: bool
    changed_decision: bool
    in_scope: bool

    def outcome(self, case: 'Case') -> str:
        """Count a decision only if it survives review within the original limits."""
        if self.elapsed is None:
            raise ValueError('Record elapsed minutes for each attempt, including failures.')
        if self.hands_on > case.minutes or not self.hands_on <= self.elapsed <= case.deadline or not self.in_scope:
            return 'outside limits'
        if self.finding == 'inconclusive':
            return 'inconclusive'
        if case.answer and self.finding != case.answer:
            return 'wrong'
        if not (self.revision and self.reproduced and self.next_test):
            return 'unverified'
        return 'useful' if self.changed_decision else 'unchanged'


class Case(BaseModel):
    """Keep the same starting decision, time limits and answer key for all three attempts."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True, allow_inf_nan=False)
    before: Text
    minutes: PositiveFloat
    deadline: PositiveFloat
    answer: Mechanism | None
    native: Attempt
    independent: Attempt
    verifold: Attempt


def prepare(root: Path, seed: int) -> None:
    """Create public case files, private fresh samples and an operator-only score sheet."""
    rng = random.Random(seed)
    mechanisms: list[Mechanism] = ['offer', 'acceptance', 'mix', 'none']
    rng.shuffle(mechanisms)
    root.mkdir(parents=True)
    sheet: dict[str, Case] = {}
    blank = Attempt(
        hands_on=0,
        elapsed=None,
        spend_usd=None,
        gpu_hours=None,
        revision=None,
        finding='inconclusive',
        next_test=None,
        reproduced=False,
        changed_decision=False,
        in_scope=False,
    )
    for index, mechanism in enumerate(mechanisms, 1):
        name = f'case-{index}'
        folder = root / name
        folder.mkdir()
        holdout = root / f'{name}-holdout'
        holdout.mkdir()
        sheet[name] = Case(
            before='Compare overall escalation rates',
            minutes=15,
            deadline=480,
            answer=mechanism,
            native=blank,
            independent=blank,
            verifold=blank,
        )
        for path in (d / file for d in (folder, holdout) for file in ('history.csv', 'replay.csv')):
            history = path.name == 'history.csv'
            with path.open('w', newline='') as stream:
                writer = csv.writer(stream)
                fields = ['ticket', 'complex', 'angry', 'escalated']
                writer.writerow(fields if history else [*fields, 'offered'])
                for ticket in range(512):
                    difficult = rng.random() < 0.5
                    # Hold the case and both random draws fixed across counterfactual replays.
                    offer, accept = rng.random(), rng.random()
                    angry_rate = (0.8 if difficult else 0.2) if mechanism == 'mix' else 0.5
                    tones = (rng.random() < angry_rate,) if history else (False, True)
                    for angry in tones:
                        offered = offer < 0.2 + 0.4 * difficult + 0.3 * (angry and mechanism == 'offer')
                        escalated = offered and accept < 0.5 + 0.375 * (angry and mechanism == 'acceptance')
                        row = [ticket, int(difficult), int(angry), int(escalated)]
                        writer.writerow(row if history else [*row, int(offered)])
    (root / 'review.json').write_bytes(TypeAdapter(dict[str, Case]).dump_json(sheet, indent=2))


def score(path: Path) -> None:
    """Report paired outcomes by project, including ties and failed attempts."""
    cases = TypeAdapter(dict[Text, Case]).validate_json(path.read_bytes())
    if not cases:
        raise ValueError('Supply at least one matched case.')
    results = {
        name: [entry.outcome(case) for entry in (case.native, case.independent, case.verifold)]
        for name, case in cases.items()
    }
    print('case', *_WORKFLOWS, sep='\t')
    totals = dict.fromkeys(_WORKFLOWS, 0)
    for name, outcomes in results.items():
        print(name, *outcomes, sep='\t')
        for workflow, result in zip(_WORKFLOWS, outcomes, strict=True):
            totals[workflow] += int(result == 'useful')
    print('useful', *totals.values(), sep='\t')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'score'])
    parser.add_argument('path', type=Path)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.path, args.seed)
    else:
        try:
            score(args.path)
        except ValueError as error:
            parser.error(str(error))
