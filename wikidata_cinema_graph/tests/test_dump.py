import bz2

from .. import dump


def test_lines_reads_a_bz2_file(tmp_path):
    path = tmp_path / "small.json.bz2"
    path.write_bytes(bz2.compress(b'[\n{"a":1},\n{"b":2}\n]\n'))
    with dump.lines(path) as lines:
        assert list(lines) == [b"[\n", b'{"a":1},\n', b'{"b":2}\n', b"]\n"]


def test_lines_can_stop_early(tmp_path):
    path = tmp_path / "big.json.bz2"
    path.write_bytes(bz2.compress(b"".join(b'{"n":%d},\n' % i for i in range(100_000))))
    with dump.lines(path) as lines:
        first = next(iter(lines))
    assert first == b'{"n":0},\n'
