import pytest
from pydantic import TypeAdapter, ValidationError

from verifold.protocol import (
    PERSON,
    Ask,
    AuthorId,
    Check,
    CommitId,
    Message,
    Objection,
    Plan,
    Post,
    PostId,
    Proposal,
    RelativePath,
    Result,
    RuledOut,
    SeatId,
    SectionKey,
    Task,
    ThreadId,
)

SEAT_ADAPTER: TypeAdapter[str] = TypeAdapter(SeatId)
AUTHOR_ADAPTER: TypeAdapter[str] = TypeAdapter(AuthorId)
THREAD_ADAPTER: TypeAdapter[str] = TypeAdapter(ThreadId)
POST_ID_ADAPTER: TypeAdapter[str] = TypeAdapter(PostId)
SECTION_ADAPTER: TypeAdapter[str] = TypeAdapter(SectionKey)
COMMIT_ADAPTER: TypeAdapter[str] = TypeAdapter(CommitId)
PATH_ADAPTER: TypeAdapter[str] = TypeAdapter(RelativePath)
POST_ADAPTER: TypeAdapter[Post] = TypeAdapter(Post)

SHA1 = 'a' * 40
SHA256 = 'b' * 64


@pytest.mark.parametrize(
    ('adapter', 'valid_value'),
    [
        (SEAT_ADAPTER, 'claude-1'),
        (AUTHOR_ADAPTER, 'codex-2'),
        (AUTHOR_ADAPTER, PERSON),
        (THREAD_ADAPTER, 't-1'),
        (THREAD_ADAPTER, 't-42'),
        (POST_ID_ADAPTER, 'p-9'),
        (SECTION_ADAPTER, 'shared_tools-1'),
        (COMMIT_ADAPTER, SHA1),
        (COMMIT_ADAPTER, SHA256),
        (PATH_ADAPTER, 'src/solver.py'),
        (PATH_ADAPTER, 'bench/results/run_01.json'),
    ],
)
def test_identifiers_accept_valid_inputs(adapter: TypeAdapter[str], valid_value: str) -> None:
    assert adapter.validate_python(valid_value) == valid_value


@pytest.mark.parametrize(
    ('adapter', 'bad_value'),
    [
        (SEAT_ADAPTER, PERSON),
        (SEAT_ADAPTER, 'Claude-1'),
        (SEAT_ADAPTER, '1-agent'),
        (SEAT_ADAPTER, ''),
        (THREAD_ADAPTER, 't-0'),
        (THREAD_ADAPTER, 'p-1'),
        (POST_ID_ADAPTER, 'p-0'),
        (SECTION_ADAPTER, 'BadKey'),
        (COMMIT_ADAPTER, 'a' * 39),
        (COMMIT_ADAPTER, 'A' * 40),
        (COMMIT_ADAPTER, 'g' * 40),
        (PATH_ADAPTER, '/abs/path.py'),
        (PATH_ADAPTER, 'trailing/slash/'),
        (PATH_ADAPTER, 'double//slash.py'),
        (PATH_ADAPTER, '../escape.py'),
        (PATH_ADAPTER, 'sub/../../escape.py'),
        (PATH_ADAPTER, './dot.py'),
        (PATH_ADAPTER, r'win\path.py'),
        (PATH_ADAPTER, 'nul\x00byte.py'),
    ],
)
def test_identifiers_reject_invalid_inputs(adapter: TypeAdapter[str], bad_value: str) -> None:
    with pytest.raises(ValidationError):
        adapter.validate_python(bad_value)


@pytest.mark.parametrize(
    'post',
    [
        Plan(id='p-1', thread='t-1', author='claude-1', text='Explore spectral preconditioner'),
        Result(
            id='p-2',
            thread='t-1',
            author='claude-1',
            text='Condition number drops 4.2x on grid=128',
            commit=SHA1,
            files=('src/precond.py', 'out/grid128.json'),
            builds_on=('p-1',),
        ),
        RuledOut(id='p-3', thread='t-1', author='codex-1', text='Jacobi diverges for anisotropic mesh'),
        Ask(id='p-4', thread='t-1', author='codex-1', text='Can someone share the mesh generator?'),
        Task(id='p-5', thread='t-1', author='claude-1', text='Benchmark preconditioner at grid=512'),
        Objection(id='p-6', thread='t-1', author='codex-1', reply_to='p-2', text='Missing warm-up exclusion'),
        Proposal(
            id='p-7', thread='t-1', author='claude-1', text='Use spectral preconditioner + CG', builds_on=('p-2',)
        ),
        Check(
            id='p-8',
            thread='t-1',
            author='codex-1',
            reply_to='p-2',
            method='challenge',
            outcome='holds',
            text='Holds on non-uniform stretched grid',
            body='Tested stretched ratio 1:10 at commit ' + SHA256,
            commit=SHA256,
            files=('checks/stretched.py',),
        ),
        Message(id='p-9', thread='t-1', author=PERSON, reply_to='p-6', text='Good catch, rerun with warm-up'),
        Message(
            id='p-10',
            thread='t-1',
            author='claude-1',
            reply_to='p-2',
            text='Withdrawing pre-warmup run',
            concede=True,
        ),
    ],
)
def test_all_post_variants_round_trip(post: Post) -> None:
    dumped = post.model_dump_json(exclude_none=True)
    restored = POST_ADAPTER.validate_json(dumped)
    assert restored == post


@pytest.mark.parametrize(
    'payload',
    [
        {'kind': 'result', 'id': 'p-2', 'thread': 't-1', 'author': 'claude-1', 'text': 'Line 1\nLine 2'},
        {'kind': 'result', 'id': 'p-2', 'thread': 't-1', 'author': 'claude-1', 'text': '   '},
        {
            'kind': 'result',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Files without commit',
            'files': ('src/a.py',),
        },
        {
            'kind': 'result',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Duplicate files',
            'commit': SHA1,
            'files': ('src/a.py', 'src/a.py'),
        },
        {
            'kind': 'result',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Duplicate builds_on',
            'builds_on': ('p-1', 'p-1'),
        },
        {
            'kind': 'message',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Self reply',
            'reply_to': 'p-2',
        },
        {
            'kind': 'result',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Self build',
            'builds_on': ('p-2',),
        },
        {
            'kind': 'message',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Concede without target',
            'concede': True,
        },
        {
            'kind': 'objection',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'codex-1',
            'text': 'Objection without reply_to',
        },
        {
            'kind': 'check',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'codex-1',
            'method': 'rerun',
            'outcome': 'holds',
            'text': 'Check without reply_to',
        },
        {
            'kind': 'check',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'codex-1',
            'reply_to': 'p-1',
            'method': 'challenge',
            'outcome': 'holds',
            'text': 'Challenge without body',
            'body': '   ',
        },
        {
            'kind': 'message',
            'id': 'p-2',
            'thread': 't-1',
            'author': 'claude-1',
            'text': 'Unknown extra key',
            'unexpected': 123,
        },
    ],
)
def test_post_invariants_reject_invalid_combinations(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        POST_ADAPTER.validate_python(payload)
