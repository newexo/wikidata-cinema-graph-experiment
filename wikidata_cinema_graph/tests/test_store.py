import sqlite3

import pytest

from .. import extract, store

NAMES = extract.Names(
    label="Ada Lark",
    label_language="en",
    aliases=("A. Lark", "Ada L."),
    enwiki="Ada Lark",
    sitelinks=2,
    revision=7,
)


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    yield conn
    conn.close()


def rows(db, sql):
    return db.execute(sql).fetchall()


def test_connect_creates_the_tables(db):
    tables = {
        r[0] for r in rows(db, "SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert set(store.TABLES) <= tables


def test_connect_is_repeatable(tmp_path):
    path = tmp_path / "w.db"
    store.connect(path).close()
    store.connect(path).close()


def test_human(db):
    store.write(db, [extract.Human("Q2", NAMES)])
    assert rows(db, "SELECT * FROM names") == [
        ("Q2", "Ada Lark", "en", "Ada Lark", 2, 7)
    ]
    assert rows(db, "SELECT * FROM aliases") == [
        ("Q2", 0, "A. Lark"),
        ("Q2", 1, "Ada L."),
    ]
    assert rows(db, "SELECT * FROM humans") == [("Q2",)]


def test_an_item_that_is_both_human_and_work_has_its_names_once(db):
    work = extract.Work("Q2", NAMES, (), (), (), (), ())
    store.write(db, [extract.Human("Q2", NAMES), work])
    assert rows(db, "SELECT count(*) FROM names") == [(1,)]
    assert rows(db, "SELECT count(*) FROM aliases") == [(2,)]
    assert rows(db, "SELECT * FROM works") == [("Q2",)]


def test_work(db):
    work = extract.Work(
        "Q100",
        NAMES,
        classes=("Q11424", "Q24869"),
        languages=("Q1860",),
        genres=("Q185529", "Q130232"),
        dates=(("+1997-12-19T00:00:00Z", 11),),
        cast=(extract.Credit("Q2", 0, "1"), extract.Credit("Q3", 1, None)),
    )
    store.write(db, [work])
    assert rows(db, "SELECT * FROM works") == [("Q100",)]
    assert rows(db, "SELECT * FROM work_classes") == [
        ("Q100", 0, "Q11424"),
        ("Q100", 1, "Q24869"),
    ]
    assert rows(db, "SELECT * FROM work_languages") == [("Q100", 0, "Q1860")]
    assert rows(db, "SELECT * FROM work_genres") == [
        ("Q100", 0, "Q185529"),
        ("Q100", 1, "Q130232"),
    ]
    assert rows(db, "SELECT * FROM work_dates") == [
        ("Q100", 0, "+1997-12-19T00:00:00Z", 11)
    ]
    assert rows(db, "SELECT * FROM cast_members") == [
        ("Q100", 0, "Q2", "1"),
        ("Q100", 1, "Q3", None),
    ]


def test_award_statement(db):
    statement = extract.AwardStatement(
        "Q2", "P166", "Q103916", "Q100", "Q50", "+2016-02-28T00:00:00Z", "normal"
    )
    store.write(db, [statement, statement])  # two identical statements are both kept
    assert (
        rows(db, "SELECT * FROM award_statements")
        == [("Q2", "P166", "Q103916", "Q100", "Q50", "+2016-02-28T00:00:00Z", "normal")]
        * 2
    )


def test_link(db):
    store.write(db, [extract.Link("Q24869", "P279", "Q11424")])
    assert rows(db, "SELECT * FROM links") == [("Q24869", "P279", "Q11424")]


def test_write_does_not_commit(tmp_path):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    store.write(conn, [extract.Link("Q1", "P279", "Q2")])
    conn.rollback()
    assert rows(conn, "SELECT count(*) FROM links") == [(0,)]


def test_indexes_are_dropped_and_created(db):
    def indexes():
        return {
            r[0]
            for r in rows(db, "SELECT name FROM sqlite_master WHERE type='index'")
            if not r[0].startswith("sqlite_autoindex")
        }

    store.create_indexes(db)
    assert indexes() == set(store.INDEXES)
    store.create_indexes(db)  # repeatable
    store.drop_indexes(db)
    assert indexes() == set()


def test_an_unknown_record_is_refused(db):
    with pytest.raises(TypeError):
        store.write(db, ["not a record"])


def test_connection_is_sqlite(db):
    assert isinstance(db, sqlite3.Connection)


def test_a_database_missing_a_newer_table_is_refused(tmp_path):
    """Resuming it would fill the new table for later lines only."""
    path = tmp_path / "w.db"
    conn = store.connect(path)
    conn.execute("DROP TABLE work_genres")
    conn.close()
    with pytest.raises(store.OlderDatabase, match="work_genres"):
        store.connect(path)
