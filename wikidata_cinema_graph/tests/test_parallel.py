import bz2
import multiprocessing

import pytest

from .. import parallel, stage1, store
from . import commands
from .dump_line import line, statement
from .test_stage1 import DUMP, HUMAN, SKIPPED, WORK, Clock

TABLES = [t for t in store.TABLES if t not in ("runs", "progress")]


def many_lines(n=60):
    """A dump of ``n`` items: a work, a human or a skipped item in turn."""
    out = [b"[\n"]
    for i in range(n):
        q = f"Q{1000 + i}"
        if i % 3 == 0:
            out.append(line(q, [statement("P161", "Q2")], labels={"en": f"W{i}"}))
        elif i % 3 == 1:
            out.append(line(q, [statement("P31", "Q5")], labels={"en": f"H{i}"}))
        else:
            out.append(line(q, [statement("P31", "Q13442814")]))
    out.append(b"]\n")
    return out


def write_dump(path, dump_lines):
    path.write_bytes(bz2.compress(b"".join(dump_lines)))
    return path


def contents(conn):
    return {t: sorted(conn.execute(f"SELECT * FROM {t}").fetchall()) for t in TABLES}


def run_parallel(conn, path, **kwargs):
    kwargs.setdefault("dump_name", path.name)
    kwargs.setdefault("dump_size", path.stat().st_size)
    kwargs.setdefault("workers", 2)
    kwargs.setdefault("threads", 2)
    kwargs.setdefault("batch_bytes", 1000)
    kwargs.setdefault("clock", Clock())
    return parallel.run(path, conn, **kwargs)


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def no_processes_left_behind():
    yield
    for child in multiprocessing.active_children():
        child.join(timeout=10)
    assert multiprocessing.active_children() == []


def test_cut_after():
    data = b"a\nbb\nccc\n"
    assert parallel.cut_after(data, 0) == 0
    assert parallel.cut_after(data, 1) == 2
    assert parallel.cut_after(data, 3) == len(data)
    assert parallel.cut_after(data, 4) is None


def test_count_lines_counts_a_last_line_without_a_newline():
    assert parallel.count_lines(b"a\nb\n") == 2
    assert parallel.count_lines(b"a\nb") == 2
    assert parallel.count_lines(b"") == 0


@pytest.mark.parametrize("batch_bytes", [1, 700, 1 << 20])
def test_the_same_rows_as_the_single_process_pass(tmp_path, batch_bytes):
    dump_lines = many_lines()
    path = write_dump(tmp_path / "d.json.bz2", dump_lines)
    one = store.connect(":memory:")
    stage1.run(iter(dump_lines), one, dump_name=path.name, dump_size=1, block_size=7)
    other = store.connect(":memory:")
    summary = run_parallel(other, path, batch_bytes=batch_bytes)
    assert contents(other) == contents(one)
    assert summary.last_line == len(dump_lines)
    assert summary.finished_dump
    assert summary.lines_kept == 40


def test_progress_is_contiguous_and_in_order(db, tmp_path):
    path = write_dump(tmp_path / "d.json.bz2", many_lines())
    reports = []
    run_parallel(db, path, workers=3, report=reports.append)
    last = [r.last_line for r in reports]
    assert last == sorted(last) and len(set(last)) == len(last)
    assert last[-1] == 62
    rows = db.execute("SELECT block, last_line FROM progress ORDER BY block").fetchall()
    assert [r[1] for r in rows] == last
    assert [r[0] for r in rows] == list(range(1, len(rows) + 1))


@pytest.mark.parametrize("limit", [1, 5, 31, 61])
def test_limit_and_then_resume(db, tmp_path, limit):
    dump_lines = many_lines()
    path = write_dump(tmp_path / "d.json.bz2", dump_lines)
    first = run_parallel(db, path, limit=limit)
    assert first.last_line == limit
    assert not first.finished_dump
    second = run_parallel(db, path)
    assert second.started_line == limit
    assert second.last_line == len(dump_lines)

    whole = store.connect(":memory:")
    stage1.run(iter(dump_lines), whole, dump_name=path.name, dump_size=1)
    assert contents(db) == contents(whole)


def test_a_finished_dump_is_not_read_again(db, tmp_path):
    path = write_dump(tmp_path / "d.json.bz2", many_lines())
    run_parallel(db, path)
    summary = run_parallel(db, path)
    assert summary.started_line == summary.last_line == 62
    assert summary.lines_kept == 0


def test_the_single_process_pass_can_be_resumed_in_parallel(db, tmp_path):
    path = write_dump(tmp_path / "d.json.bz2", DUMP)
    stage1.run(
        iter(DUMP), db, dump_name=path.name, dump_size=path.stat().st_size, limit=4
    )
    summary = run_parallel(db, path)
    assert summary.started_line == 4
    assert db.execute("SELECT count(*) FROM links").fetchone() == (1,)


def test_a_bad_line_stops_the_run_and_rolls_back_its_block(db, tmp_path):
    broken = WORK[:-20] + b"\n"
    path = write_dump(tmp_path / "d.json.bz2", [b"[\n", HUMAN, broken, SKIPPED])
    with pytest.raises(ValueError, match="dump line 3"):
        run_parallel(db, path, batch_bytes=1 << 20)
    assert db.execute("SELECT count(*) FROM humans").fetchone() == (0,)


def test_a_dump_shorter_than_the_progress_is_refused(db, tmp_path):
    long = write_dump(tmp_path / "d.json.bz2", DUMP)
    run_parallel(db, long, limit=6)
    write_dump(long, DUMP[:4])
    with pytest.raises(stage1.DumpMismatch, match="ended at line 4"):
        run_parallel(
            db, long, dump_size=db.execute("SELECT dump_size FROM runs").fetchone()[0]
        )


def test_a_dead_process_is_noticed():
    class Dead:
        name = "worker-1"
        exitcode = -9

    class Alive:
        name = "reader"
        exitcode = None

    parallel.check_processes([Alive()])
    with pytest.raises(RuntimeError, match="worker-1 exited with -9"):
        parallel.check_processes([Alive(), Dead()])


def test_workers_must_be_positive(db, tmp_path):
    path = write_dump(tmp_path / "d.json.bz2", DUMP)
    with pytest.raises(ValueError):
        run_parallel(db, path, workers=0)


def test_the_run_records_how_it_was_done(db, tmp_path):
    path = write_dump(tmp_path / "d.json.bz2", DUMP)
    run_parallel(db, path, workers=3, batch_bytes=700)
    stage1.run(iter(DUMP), db, dump_name=path.name, dump_size=path.stat().st_size)
    rows = db.execute("SELECT block_size, workers, batch_bytes FROM runs ORDER BY run")
    assert rows.fetchall() == [(None, 3, 700), (10_000, None, None)]


def test_main_runs_in_parallel(tmp_path, capsys):
    path = write_dump(tmp_path / "d.json.bz2", many_lines())
    db_path = tmp_path / "w.db"
    args = [
        "--dump",
        str(path),
        "--db",
        str(db_path),
        "--workers",
        "2",
        "--threads",
        "2",
    ]
    assert commands.load_from_dump([*args, "--limit", "10"]) == 0
    assert commands.load_from_dump(args) == 0
    out = capsys.readouterr().out
    assert "resuming after line 10" in out and "end of the dump" in out
    conn = store.connect(db_path)
    assert conn.execute("SELECT workers FROM runs").fetchall() == [(2,), (2,)]
    assert conn.execute("SELECT count(*) FROM works").fetchone() == (20,)
    conn.close()


class Exploding(frozenset):
    """Award roots whose membership test fails, to make a worker fail."""

    def __contains__(self, item):
        raise RuntimeError("exploded")


def test_a_reader_failure_stops_the_run(db, tmp_path):
    path = tmp_path / "not.json.bz2"
    path.write_bytes(b"this is not bz2")
    with pytest.raises(RuntimeError, match="the reader failed"):
        run_parallel(db, path)


def test_a_worker_failure_stops_the_run(db, tmp_path):
    category = line("Q77", [statement("P361", "Q9999")])
    path = write_dump(tmp_path / "d.json.bz2", [b"[\n", category])
    with pytest.raises(RuntimeError, match="(?s)the worker failed.*exploded"):
        run_parallel(db, path, award_roots=Exploding())


def test_the_writer_keeps_checking_while_it_waits(db, tmp_path, monkeypatch):
    monkeypatch.setattr(parallel, "POLL_SECONDS", 0.001)
    path = write_dump(tmp_path / "d.json.bz2", many_lines())
    assert run_parallel(db, path).finished_dump
