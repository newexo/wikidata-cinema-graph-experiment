import random

import pytest

from .. import core, fame_sheets, store
from . import commands
from .test_core import CATEGORIES, fill

# Labels and dates for the fixture's core films, W1, W2 and W6. W6 has neither.
FILM_LABELS = {"W1": "First Film", "W2": "Second Film"}
FILM_DATES = [
    ("W1", 0, "+1950-08-25T00:00:00Z", 11),
    ("W1", 1, "+1949-01-01T00:00:00Z", 9),  # the earliest date gives the year
    ("W2", 0, "+2001-05-01T00:00:00Z", 10),
]


def stage3(conn):
    fill(conn)
    core.build(conn, CATEGORIES)
    conn.executemany(
        "INSERT INTO names VALUES (?, ?, 'en', NULL, 0, 1)", FILM_LABELS.items()
    )
    conn.executemany("INSERT INTO work_dates VALUES (?, ?, ?, ?)", FILM_DATES)
    conn.commit()


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    stage3(conn)
    yield conn
    conn.close()


def column(conn, sql):
    return sorted(q for (q,) in conn.execute(sql))


def test_the_draw_is_the_documented_one(db):
    actors = column(db, "SELECT person FROM core_actors")
    films = column(db, "SELECT work FROM core_films")
    rng = random.Random(7)
    expected = rng.sample(actors, 3), rng.sample(films, 2)

    s = fame_sheets.draw(db, seed=7, actors=3, films=2)

    assert (s.actors, s.films) == expected


def test_the_same_seed_gives_the_same_draw(db):
    assert fame_sheets.draw(db, seed=1, actors=3, films=2) == fame_sheets.draw(
        db, seed=1, actors=3, films=2
    )


def test_the_draw_is_from_the_core_without_repeats(db):
    s = fame_sheets.draw(db, seed=3, actors=4, films=3)
    assert sorted(s.actors) == column(db, "SELECT person FROM core_actors")
    assert sorted(s.films) == column(db, "SELECT work FROM core_films")


def test_a_sample_larger_than_the_core_is_refused(db):
    with pytest.raises(fame_sheets.TooFew, match="actors"):
        fame_sheets.draw(db, seed=1, actors=99, films=1)


def test_the_defaults_are_those_of_the_2026_12_19_sheets():
    assert (fame_sheets.SEED, fame_sheets.ACTORS, fame_sheets.FILMS) == (
        20261219,
        200,
        100,
    )


def test_the_sheets_show_names_and_the_keys_give_qids(db):
    s = fame_sheets.Sample(actors=["H5", "H1"], films=["W6", "W1", "W2"])
    t = fame_sheets.tables(db, s)
    assert t["actors-sheet.csv"] == [
        ("number", "name", "recognise as an actor (y/n)"),
        (1, "Unawarded Actor", ""),
        (2, "Leading Actor", ""),
    ]
    assert t["actors-key.csv"] == [("number", "qid"), (1, "H5"), (2, "H1")]
    assert t["films-sheet.csv"] == [
        ("number", "title", "year", "recognise as a film (y/n)"),
        (1, "(no label)", "", ""),
        (2, "First Film", "1949", ""),
        (3, "Second Film", "2001", ""),
    ]
    assert t["films-key.csv"] == [
        ("number", "qid"),
        (1, "W6"),
        (2, "W1"),
        (3, "W2"),
    ]


def test_write_gives_csv_with_newline_endings(db, tmp_path):
    s = fame_sheets.Sample(actors=["H1"], films=["W1"])
    fame_sheets.write(tmp_path, fame_sheets.tables(db, s))
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(fame_sheets.FILES)
    assert (tmp_path / "films-sheet.csv").read_bytes() == (
        b"number,title,year,recognise as a film (y/n)\n1,First Film,1949,\n"
    )


def test_write_refuses_to_overwrite(db, tmp_path):
    (tmp_path / "films-key.csv").write_text("kept\n")
    s = fame_sheets.Sample(actors=["H1"], films=["W1"])
    with pytest.raises(FileExistsError, match="films-key.csv"):
        fame_sheets.write(tmp_path, fame_sheets.tables(db, s))
    assert (tmp_path / "films-key.csv").read_text() == "kept\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["films-key.csv"]


def test_the_command_writes_the_four_files(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    stage3(conn)
    conn.close()
    out = tmp_path / "sheets"
    out.mkdir()

    argv = ["--db", str(path), "--out", str(out), "--actors", "2", "--films", "3"]
    assert commands.fame_sheets([*argv, "--seed", "5"]) == 0

    assert sorted(p.name for p in out.iterdir()) == sorted(fame_sheets.FILES)
    printed = capsys.readouterr().out
    assert "2 actors and 3 films" in printed
    assert "1 film without a label, 1 without a year" in printed


def test_the_command_refuses_a_missing_database(tmp_path, capsys):
    argv = ["--db", str(tmp_path / "none.db"), "--out", str(tmp_path)]
    assert commands.fame_sheets(argv) == 2
    assert "does not exist" in capsys.readouterr().err
    assert not (tmp_path / "none.db").exists()


def test_the_command_refuses_a_database_without_stage3(tmp_path, capsys):
    path = tmp_path / "w.db"
    store.connect(path).close()
    assert commands.fame_sheets(["--db", str(path), "--out", str(tmp_path)]) == 2
    assert "run stage 3 first" in capsys.readouterr().err


def test_the_command_refuses_a_sample_larger_than_the_core(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    stage3(conn)
    conn.close()
    out = tmp_path / "sheets"
    out.mkdir()
    assert commands.fame_sheets(["--db", str(path), "--out", str(out)]) == 2
    assert "refused" in capsys.readouterr().err
    assert list(out.iterdir()) == []


def test_the_command_refuses_to_overwrite(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    stage3(conn)
    conn.close()
    (tmp_path / "actors-sheet.csv").write_text("kept\n")
    argv = ["--db", str(path), "--out", str(tmp_path), "--actors", "1", "--films", "1"]
    assert commands.fame_sheets(argv) == 2
    assert "actors-sheet.csv" in capsys.readouterr().err
