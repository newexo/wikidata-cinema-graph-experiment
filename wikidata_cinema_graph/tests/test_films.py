import pytest

from .. import cli, directories, films, store
from . import commands

FILM, ANIMATED = films.FILM, films.ANIMATED_FILM

# A small class tree beneath film. Q1 and Q2 are subclasses of each other as
# well, because Wikidata has cycles and the recursive query must still end.
SUBCLASS_OF = [
    ("Q1", FILM),  # drama film
    ("Q2", "Q1"),  # a kind of drama film
    ("Q1", "Q2"),
    (ANIMATED, FILM),
    ("Q3", ANIMATED),  # a kind of animated film
    ("Q4", FILM),  # television film, excluded in the tests that list it
    ("Q5", "Q4"),
    ("Q9", "Q900"),  # not beneath film
]

WORK_CLASSES = {
    "W1": [FILM],
    "W2": ["Q2"],
    "W3": ["Q3"],
    "W4": [FILM, ANIMATED],
    "W5": ["Q5"],
    "W6": ["Q9"],
    "W7": [FILM, "Q4"],
}


def fill(conn):
    conn.executemany(
        "INSERT INTO links VALUES (?, 'P279', ?)",
        SUBCLASS_OF + [("Q8", "Q9")],
    )
    for work, classes in WORK_CLASSES.items():
        conn.execute("INSERT INTO works VALUES (?)", (work,))
        conn.executemany(
            "INSERT INTO work_classes VALUES (?, ?, ?)",
            [(work, i, c) for i, c in enumerate(classes)],
        )
    conn.commit()


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    fill(conn)
    yield conn
    conn.close()


def column(db, sql):
    return sorted(r[0] for r in db.execute(sql))


def test_film_classes_are_film_and_every_class_beneath_it(db):
    films.build(db, {})
    assert column(db, "SELECT class FROM film_classes") == sorted(
        [FILM, "Q1", "Q2", ANIMATED, "Q3", "Q4", "Q5"]
    )


def test_animated_classes_are_marked(db):
    films.build(db, {})
    assert column(db, "SELECT class FROM film_classes WHERE animated") == [
        "Q202866",
        "Q3",
    ]


def test_a_listed_class_excludes_itself_and_the_classes_beneath_it(db):
    films.build(db, {"Q4": "television film"})
    assert column(db, "SELECT class FROM film_classes WHERE excluded_by = 'Q4'") == [
        "Q4",
        "Q5",
    ]


def test_films_are_works_in_a_film_class(db):
    films.build(db, {})
    assert column(db, "SELECT work FROM films") == ["W1", "W2", "W5", "W7"]


def test_a_work_with_any_animated_class_is_excluded(db):
    films.build(db, {})
    assert db.execute(
        "SELECT work, class, reason FROM excluded_films ORDER BY work"
    ).fetchall() == [("W3", "Q3", "animated"), ("W4", ANIMATED, "animated")]


def test_a_work_with_any_listed_class_is_excluded(db):
    films.build(db, {"Q4": "television film"})
    assert column(db, "SELECT work FROM films") == ["W1", "W2"]
    assert db.execute(
        "SELECT work, class, reason FROM excluded_films"
        " WHERE reason = 'listed' ORDER BY work"
    ).fetchall() == [("W5", "Q4", "listed"), ("W7", "Q4", "listed")]


def test_animated_takes_precedence_over_listed(db):
    db.execute("INSERT INTO work_classes VALUES ('W3', 1, 'Q4')")
    films.build(db, {"Q4": "television film"})
    assert db.execute(
        "SELECT reason FROM excluded_films WHERE work = 'W3'"
    ).fetchall() == [("animated",)]


def test_a_work_outside_film_is_neither_kept_nor_excluded(db):
    films.build(db, {})
    assert "W6" not in column(db, "SELECT work FROM films")
    assert "W6" not in column(db, "SELECT work FROM excluded_films")


def test_a_listed_class_not_beneath_film_is_refused(db):
    with pytest.raises(ValueError, match="Q9"):
        films.build(db, {"Q9": "a typo"})


def test_a_rebuild_replaces_the_previous_result(db):
    films.build(db, {"Q4": "television film"})
    films.build(db, {})
    assert column(db, "SELECT work FROM films") == ["W1", "W2", "W5", "W7"]
    listed = "SELECT class FROM film_classes WHERE excluded_by IS NOT NULL"
    assert column(db, listed) == []


def test_build_reports_its_counts(db):
    assert films.build(db, {"Q4": "television film"}) == films.Summary(
        classes=7,
        animated_classes=2,
        pornographic_classes=0,
        listed_classes=2,
        films=2,
        animated=2,
        pornographic=0,
        listed=2,
    )


PORN = films.PORNOGRAPHIC_FILM


def add_pornography(db):
    """Pornographic film beneath film, a kind of it, and works declaring them."""
    db.executemany(
        "INSERT INTO links VALUES (?, 'P279', ?)",
        [(PORN, FILM), ("Q7", PORN)],
    )
    for work, classes, genres in [
        ("P1", [FILM], ["Q1", PORN]),  # a film whose genre is pornographic
        ("P2", [FILM], ["Q7"]),  # its genre is a kind of pornographic film
        ("P3", ["Q7"], []),  # its class is a kind of pornographic film
        ("P4", [FILM], ["Q1"]),  # a drama: kept
        ("P5", ["Q3"], [PORN]),  # animated as well
        ("P6", ["Q4"], [PORN]),  # listed as well
    ]:
        db.execute("INSERT INTO works VALUES (?)", (work,))
        db.executemany(
            "INSERT INTO work_classes VALUES (?, ?, ?)",
            [(work, i, c) for i, c in enumerate(classes)],
        )
        db.executemany(
            "INSERT INTO work_genres VALUES (?, ?, ?)",
            [(work, i, g) for i, g in enumerate(genres)],
        )
    db.commit()


def test_a_work_with_a_genre_or_class_beneath_pornographic_film_is_excluded(db):
    add_pornography(db)
    films.build(db, {"Q4": "television film"})
    assert db.execute(
        "SELECT work, class FROM excluded_films"
        " WHERE reason = 'pornographic' ORDER BY work"
    ).fetchall() == [("P1", PORN), ("P2", "Q7"), ("P3", "Q7"), ("P6", PORN)]
    assert "P4" in column(db, "SELECT work FROM films")


def test_animated_takes_precedence_over_pornographic(db):
    add_pornography(db)
    films.build(db, {})
    assert db.execute(
        "SELECT reason FROM excluded_films WHERE work = 'P5'"
    ).fetchall() == [("animated",)]


def test_pornographic_takes_precedence_over_listed(db):
    add_pornography(db)
    films.build(db, {"Q4": "television film"})
    assert db.execute(
        "SELECT reason FROM excluded_films WHERE work = 'P6'"
    ).fetchall() == [("pornographic",)]


def test_pornographic_classes_are_marked(db):
    add_pornography(db)
    films.build(db, {})
    assert column(db, "SELECT class FROM film_classes WHERE pornographic") == [
        "Q185529",
        "Q7",
    ]


def test_build_counts_pornographic_works(db):
    add_pornography(db)
    summary = films.build(db, {"Q4": "television film"})
    assert (summary.pornographic_classes, summary.pornographic) == (2, 4)


def test_exclusions_are_read_from_a_csv_file(tmp_path):
    path = tmp_path / "exclusions.csv"
    path.write_text(
        "qid,label,reason\n"
        "Q4,television film,made for television\n"
        "Q7,film series,a series rather than a film\n"
    )
    assert films.load_exclusions(path) == {
        "Q4": "made for television",
        "Q7": "a series rather than a film",
    }


def test_the_reviewed_exclusion_list_in_data_loads():
    exclusions = films.load_exclusions(directories.data(cli.EXCLUSIONS))
    assert all(qid.startswith("Q") for qid in exclusions)


def test_the_stage2_command_builds_the_tables(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    conn.close()
    exclusions = tmp_path / "exclusions.csv"
    exclusions.write_text("qid,label,reason\nQ4,television film,made for television\n")

    assert (
        commands.decide_kind(["--db", str(path), "--exclusions", str(exclusions)]) == 0
    )

    out = capsys.readouterr().out
    assert "2 films" in out and "2 animated" in out and "2 listed" in out
    assert "0 pornographic" in out
    conn = store.connect(path)
    assert column(conn, "SELECT work FROM films") == ["W1", "W2"]
    conn.close()


def test_the_stage2_command_uses_the_list_in_data_by_default(tmp_path):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    reviewed = films.load_exclusions(directories.data(cli.EXCLUSIONS))
    conn.executemany(
        "INSERT INTO links VALUES (?, 'P279', ?)", [(q, FILM) for q in reviewed]
    )
    conn.commit()
    conn.close()

    assert commands.decide_kind(["--db", str(path)]) == 0

    conn = store.connect(path)
    used = column(
        conn,
        "SELECT DISTINCT excluded_by FROM film_classes WHERE excluded_by IS NOT NULL",
    )
    assert used == sorted(reviewed)
    conn.close()


def test_the_stage2_command_refuses_a_missing_database(tmp_path, capsys):
    path = tmp_path / "missing.db"
    assert commands.decide_kind(["--db", str(path)]) == 2
    assert "missing.db" in capsys.readouterr().err
    assert not path.exists()


def test_the_stage2_command_refuses_a_database_from_an_older_stage1(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    conn.execute("DROP TABLE work_genres")
    conn.close()
    assert commands.decide_kind(["--db", str(path)]) == 2
    assert "work_genres" in capsys.readouterr().err
