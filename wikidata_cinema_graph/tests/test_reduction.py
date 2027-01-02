import pytest

from .. import core, reduction, store
from . import commands
from .test_core import fill

ENGLISH, FRENCH = reduction.ENGLISH, "Q150"

# work: (languages, cast as (person, P1545 ordinal or None) in statement order)
FILMS = {
    "F1": ([ENGLISH], [(f"A{i}", None) for i in range(7)]),
    "F2": ([FRENCH, ENGLISH], [("P", "3"), ("Q", "1"), ("R", None), ("S", "x")]),
    "F3": ([FRENCH], [("A0", None), ("T", None)]),
    "F4": ([], [("U", None)]),
}
HONORARY = "H"  # core by an honorary award, credited only in F3


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    for table, columns in core.TABLES.items():
        conn.execute(f"CREATE TABLE {table} ({columns})")
    for work, (languages, cast) in FILMS.items():
        conn.execute("INSERT INTO core_films VALUES (?, 1, 0)", (work,))
        conn.executemany(
            "INSERT INTO work_languages VALUES (?, ?, ?)",
            [(work, i, language) for i, language in enumerate(languages)],
        )
        for i, (person, ordinal) in enumerate(cast):
            conn.execute(
                "INSERT INTO cast_members VALUES (?, ?, ?, ?)",
                (work, i, person, ordinal),
            )
            conn.execute("INSERT INTO credits VALUES (?, ?, ?)", (work, i, person))
            conn.execute(
                "INSERT OR IGNORE INTO core_actors VALUES (?, 'cast')", (person,)
            )
    conn.execute("INSERT INTO credits VALUES ('F3', 2, ?)", (HONORARY,))
    conn.execute("INSERT INTO core_actors VALUES (?, 'honorary')", (HONORARY,))
    conn.commit()
    yield conn
    conn.close()


def rows(db, sql):
    return sorted(db.execute(sql).fetchall())


def test_films_with_english_among_their_languages_are_kept(db):
    reduction.build(db)
    assert rows(db, "SELECT work FROM reduced_films") == [("F1",), ("F2",)]


def test_dropped_films_say_why(db):
    reduction.build(db)
    assert rows(db, "SELECT work, reason FROM reduction_dropped_films") == [
        ("F3", "not English"),
        ("F4", "no language"),
    ]


def test_the_top_billed_are_kept_in_statement_order(db):
    reduction.build(db)
    assert rows(db, "SELECT person, rank FROM reduced_credits WHERE work = 'F1'") == [
        (f"A{i}", i + 1) for i in range(5)
    ]
    assert rows(
        db,
        "SELECT person, rank, reason FROM reduction_dropped_credits WHERE work = 'F1'",
    ) == [("A5", 6, "beyond top 5"), ("A6", 7, "beyond top 5")]


def test_a_cast_ordinal_ranks_ahead_of_statement_order(db):
    reduction.build(db, top_billed=3)
    assert rows(db, "SELECT person, rank FROM reduced_credits WHERE work = 'F2'") == [
        ("P", 2),
        ("Q", 1),
        ("R", 3),
    ]
    assert rows(
        db, "SELECT person, rank FROM reduction_dropped_credits WHERE work = 'F2'"
    ) == [("S", 4)]


def test_reduced_actors_are_the_top_billed_of_kept_films(db):
    reduction.build(db, top_billed=1)
    assert rows(db, "SELECT person FROM reduced_actors") == [("A0",), ("Q",)]


def test_an_honorary_actor_outside_the_top_billed_is_dropped(db):
    reduction.build(db)
    assert (HONORARY,) not in rows(db, "SELECT person FROM reduced_actors")


def test_top_billed_must_be_positive(db):
    with pytest.raises(ValueError):
        reduction.build(db, top_billed=0)


def test_a_rebuild_replaces_the_previous_result(db):
    reduction.build(db, top_billed=1)
    reduction.build(db)
    assert rows(db, "SELECT count(*) FROM reduced_credits") == [(9,)]


def test_build_reports_its_counts(db):
    assert reduction.build(db) == reduction.Summary(
        top_billed=5,
        films=2,
        not_english=1,
        no_language=1,
        credits=9,
        beyond_top_billed=2,
        actors=9,
        core_actors_dropped=5,
    )


def test_the_stage3_command_reduces_the_core(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    conn.executemany(
        "INSERT INTO work_languages VALUES (?, 0, ?)", [("W1", ENGLISH), ("W2", FRENCH)]
    )
    conn.commit()
    conn.close()
    categories = tmp_path / "categories.csv"
    categories.write_text("qid,label,family,kind\nC1,Best Picture,Q19020,competitive\n")

    args = ["--db", str(path), "--categories", str(categories), "--top-billed", "1"]
    assert commands.choose_core(args) == 0

    out = capsys.readouterr().out
    assert "1 English-language core film" in out and "top 1 billed" in out
    conn = store.connect(path)
    assert rows(conn, "SELECT work FROM reduced_films") == [("W1",)]
    conn.close()
