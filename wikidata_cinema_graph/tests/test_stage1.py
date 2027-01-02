import sqlite3

import pytest

from .. import stage1, store
from . import commands
from .dump_line import line, statement

WORK = line(
    "Q100", [statement("P31", "Q11424"), statement("P161", "Q2")], labels={"en": "Film"}
)
HUMAN = line("Q2", [statement("P31", "Q5")], labels={"en": "Ada"})
SKIPPED = line("Q3", [statement("P31", "Q13442814")])
CLASS = line("Q24869", [statement("P279", "Q11424")])

DUMP = [b"[\n", WORK, SKIPPED, HUMAN, SKIPPED, CLASS, SKIPPED, SKIPPED, b"]\n"]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        self.now += 1.0
        return self.now


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    yield conn
    conn.close()


def run(db, lines=DUMP, **kwargs):
    kwargs.setdefault("dump_name", "dump.json.bz2")
    kwargs.setdefault("dump_size", 1234)
    kwargs.setdefault("block_size", 3)
    kwargs.setdefault("clock", Clock())
    return stage1.run(iter(lines), db, **kwargs)


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_a_full_run(db):
    summary = run(db)
    assert summary.last_line == 9
    assert summary.lines_kept == 3
    assert summary.finished_dump
    assert count(db, "works") == 1
    assert count(db, "humans") == 1
    assert count(db, "links") == 1
    assert count(db, "cast_members") == 1


def test_progress_has_a_row_per_block(db):
    run(db)
    progress = db.execute(
        "SELECT block, last_line, lines_kept, records FROM progress ORDER BY block"
    ).fetchall()
    # Blocks of 3 lines: [ WORK SKIPPED | HUMAN SKIPPED CLASS | SKIPPED SKIPPED ]
    assert progress == [(1, 3, 1, 1), (2, 6, 2, 2), (3, 9, 0, 0)]


def test_the_run_is_recorded(db):
    run(db, limit=4)
    row = db.execute(
        "SELECT dump_name, dump_size, block_size, line_limit, started_line,"
        " last_line, finished_dump, finished_at IS NOT NULL, version FROM runs"
    ).fetchone()
    assert row[:8] == ("dump.json.bz2", 1234, 3, 4, 0, 4, 0, 1)
    assert row[8]


def test_limit_stops_after_that_many_dump_lines(db):
    summary = run(db, limit=4)
    assert summary.last_line == 4
    assert not summary.finished_dump
    assert count(db, "works") == 1
    assert count(db, "humans") == 1
    assert count(db, "links") == 0


def test_a_later_run_resumes_where_the_last_stopped(db):
    run(db, limit=4)
    summary = run(db)
    assert summary.started_line == 4
    assert summary.last_line == 9
    assert count(db, "works") == 1  # not written twice
    assert count(db, "humans") == 1
    assert count(db, "links") == 1
    assert db.execute("SELECT max(block) FROM progress").fetchone()[0] == 4


def test_resume_skips_without_parsing(db, monkeypatch):
    run(db, limit=4)
    seen = []
    real = stage1.lines.route
    monkeypatch.setattr(
        stage1.lines, "route", lambda ln, **kw: seen.append(ln) or real(ln, **kw)
    )
    run(db)
    assert seen == [SKIPPED, CLASS, SKIPPED, SKIPPED]


def test_an_interrupted_block_is_lost_whole(tmp_path):
    path = tmp_path / "w.db"

    def failing():
        yield from DUMP[:5]
        raise OSError("disk went away")

    conn = store.connect(path)
    with pytest.raises(OSError):
        run(conn, lines=failing())
    conn.close()

    conn = store.connect(path)
    # Block 1 (lines 1-3) was committed; block 2 (lines 4-5 so far) was not.
    assert conn.execute("SELECT max(last_line) FROM progress").fetchone() == (3,)
    assert count(conn, "works") == 1
    assert count(conn, "humans") == 0
    summary = run(conn)
    assert summary.started_line == 3
    assert count(conn, "humans") == 1
    conn.close()


def test_resume_against_another_dump_is_refused(db):
    run(db, limit=4)
    with pytest.raises(stage1.DumpMismatch):
        run(db, dump_size=999)
    with pytest.raises(stage1.DumpMismatch):
        run(db, dump_name="other.json.bz2")


def test_a_finished_dump_is_not_read_again(db):
    run(db)
    summary = run(db)
    assert summary.started_line == summary.last_line == 9
    assert summary.lines_kept == 0
    assert count(db, "works") == 1


def test_indexes_exist_after_a_run(db):
    run(db, limit=4)
    names = {
        r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")
    }
    assert set(store.INDEXES) <= names


def test_award_roots_are_passed_on(db):
    category = line("Q77", [statement("P361", "Q9999")])
    run(db, lines=[category], award_roots=frozenset({"Q9999"}))
    assert count(db, "links") == 1


def test_report_is_called_per_block(db):
    reports = []
    run(db, report=reports.append)
    assert [r.last_line for r in reports] == [3, 6, 9]
    # The clock ticks once at the start and once per block: 3 lines in 1 second.
    assert reports[0].lines_per_second == pytest.approx(3.0)


def test_block_size_must_be_positive(db):
    with pytest.raises(ValueError):
        run(db, block_size=0)


def test_the_database_holds_only_committed_work(tmp_path):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    run(conn, limit=4)
    conn.close()
    other = sqlite3.connect(path)
    assert other.execute("SELECT count(*) FROM works").fetchone() == (1,)
    other.close()


def test_a_line_that_will_not_parse_names_its_line_number(db):
    broken = WORK[:-20] + b"\n"  # still routed by its cast, but cut short
    with pytest.raises(ValueError, match="dump line 3"):
        run(db, lines=[b"[\n", HUMAN, broken])
    # The block in progress was rolled back.
    assert count(db, "humans") == 0


def test_a_dump_shorter_than_the_progress_is_refused(db):
    run(db, limit=6)
    with pytest.raises(stage1.DumpMismatch, match="ended at line 4"):
        run(db, lines=DUMP[:4])


def write_dump(path, lines=DUMP):
    import bz2

    path.write_bytes(bz2.compress(b"".join(lines)))
    return path


def test_main_runs_a_trial_and_extends_it(tmp_path, capsys):
    dump_path = write_dump(tmp_path / "dump.json.bz2")
    db_path = tmp_path / "data" / "w.db"
    args = [
        *("--dump", str(dump_path), "--db", str(db_path)),
        *("--workers", "0", "--block-size", "3"),
    ]

    assert commands.load_from_dump([*args, "--limit", "4"]) == 0
    out = capsys.readouterr().out
    assert "block 1" in out and "stopped at line 4" in out

    assert commands.load_from_dump(args) == 0
    out = capsys.readouterr().out
    assert "resuming after line 4" in out and "end of the dump" in out

    conn = store.connect(db_path)
    assert count(conn, "works") == count(conn, "humans") == count(conn, "links") == 1
    assert conn.execute("SELECT DISTINCT dump_name FROM runs").fetchall() == [
        ("dump.json.bz2",)
    ]
    assert conn.execute("SELECT block_size, workers FROM runs").fetchall() == [
        (3, None),
        (3, None),
    ]
    conn.close()


def test_main_refuses_another_dump(tmp_path, capsys):
    db_path = tmp_path / "w.db"
    first = write_dump(tmp_path / "a.json.bz2")
    second = write_dump(tmp_path / "b.json.bz2")
    commands.load_from_dump(
        ["--dump", str(first), "--db", str(db_path), "--limit", "4"]
    )
    assert commands.load_from_dump(["--dump", str(second), "--db", str(db_path)]) == 2
    assert "a.json.bz2" in capsys.readouterr().err


def test_main_refuses_a_database_from_an_older_stage1(tmp_path, capsys):
    dump_path = write_dump(tmp_path / "dump.json.bz2")
    db_path = tmp_path / "w.db"
    conn = store.connect(db_path)
    conn.execute("DROP TABLE work_genres")
    conn.close()
    assert (
        commands.load_from_dump(["--dump", str(dump_path), "--db", str(db_path)]) == 2
    )
    assert "work_genres" in capsys.readouterr().err
