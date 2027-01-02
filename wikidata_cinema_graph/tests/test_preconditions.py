import sqlite3

import pytest

from .. import preconditions, store


def test_a_missing_database_is_refused(tmp_path):
    db = tmp_path / "missing.db"
    with pytest.raises(preconditions.Refused) as e:
        preconditions.database(db)
    assert str(e.value) == f"{db} does not exist"
    assert not db.exists()


def test_the_refusal_can_say_what_to_run_first(tmp_path):
    db = tmp_path / "missing.db"
    with pytest.raises(preconditions.Refused) as e:
        preconditions.database(db, hint="run stage 1 first")
    assert str(e.value) == f"{db} does not exist; run stage 1 first"


def test_an_existing_database_passes(tmp_path):
    db = tmp_path / "w.db"
    db.touch()
    preconditions.database(db)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE films (work TEXT)")
    yield c
    c.close()


def test_a_missing_table_is_refused_as_what_it_holds(conn, tmp_path):
    db = tmp_path / "w.db"
    with pytest.raises(preconditions.Refused) as e:
        preconditions.table(conn, db, "core_films", missing="core; run stage 3 first")
    assert str(e.value) == f"{db} has no core; run stage 3 first"


def test_an_existing_table_passes(conn, tmp_path):
    preconditions.table(conn, tmp_path / "w.db", "films", missing="films")


def test_a_view_or_index_of_the_name_does_not_pass(conn, tmp_path):
    conn.execute("CREATE VIEW core_films AS SELECT work FROM films")
    with pytest.raises(preconditions.Refused):
        preconditions.table(conn, tmp_path / "w.db", "core_films", missing="core")


def test_a_refusing_command_prints_the_refusal_and_exits_2(capsys):
    @preconditions.refusing
    def command(argv=None) -> int:
        raise preconditions.Refused("no")

    assert command([]) == 2
    assert capsys.readouterr() == ("", "refused: no\n")


def test_a_refusing_command_refuses_an_older_database(capsys):
    @preconditions.refusing
    def command(argv=None) -> int:
        raise store.OlderDatabase("missing work_genres")

    assert command([]) == 2
    assert capsys.readouterr().err == "refused: missing work_genres\n"


def test_a_refusing_command_otherwise_returns_its_own_code():
    @preconditions.refusing
    def command(argv=None) -> int:
        return 0

    assert command([]) == 0
