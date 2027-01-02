import pytest

from .. import cli, core, directories, films, store
from . import commands

FILM = films.FILM
OSCARS, BAFTA = "Q19020", "Q732997"

# Categories: C1 and C2 are part of the Academy Awards, C3 of no core family,
# and C4 is an instance of the BAFTA Film Awards.
LINKS = [
    ("C1", "P361", OSCARS),  # best picture, competitive
    ("C2", "P31", OSCARS),  # honorary award
    ("C3", "P31", "Q999"),  # another award body's category
    ("C4", "P31", BAFTA),  # BAFTA best film, competitive
]

CATEGORIES = {
    "C1": ("Q19020", "competitive"),
    "C2": ("Q19020", "honorary"),
    "C4": ("Q732997", "competitive"),
}

FILMS = ["W1", "W2", "W3", "W4", "W6", "W7"]  # W7 has no cast
NOT_A_FILM = "W5"  # a work with a cast whose class is not beneath film

HUMANS = {
    "H1": "Leading Actor",
    "H2": "Honoured Veteran",
    "H3": "Honoured Engineer",
    "H4": "Second Lead",
    "H5": "Unawarded Actor",
    "H6": "Co-star",
    "H7": "Television Actor",
    "U1": None,  # a human with no label
}

CAST = {
    "W1": ["H1", "N1", "U1"],  # N1 is not a human
    "W2": ["H4"],
    "W3": ["H5"],
    "W4": ["H2", "H6"],
    "W5": ["H7"],
    "W6": ["H5"],
}

# (subject, property, award, for work)
STATEMENTS = [
    ("W1", "P1411", "C1", None),  # a nomination recorded on the film
    ("H1", "P166", "C1", "W2"),  # a win recorded on a person, for a film
    ("H2", "P166", "C2", None),  # an honorary award, with no film
    ("H3", "P166", "C2", None),  # an honorary award to someone in no cast
    ("W3", "P166", "C3", None),  # outside the core
    ("W5", "P1411", "C1", None),  # a core category, but not a film
    ("W6", "P1411", "C4", None),  # a nomination in another family
    ("W7", "P1411", "C1", None),  # a core nomination for a film with no cast
]


def fill(conn):
    conn.executemany("INSERT INTO links VALUES (?, ?, ?)", LINKS)
    for work in FILMS + [NOT_A_FILM]:
        conn.execute("INSERT INTO works VALUES (?)", (work,))
        conn.execute(
            "INSERT INTO work_classes VALUES (?, 0, ?)",
            (work, FILM if work in FILMS else "Q900"),
        )
    for qid, label in HUMANS.items():
        conn.execute("INSERT INTO humans VALUES (?)", (qid,))
        conn.execute("INSERT INTO names VALUES (?, ?, 'en', NULL, 0, 1)", (qid, label))
    for work, people in CAST.items():
        conn.executemany(
            "INSERT INTO cast_members VALUES (?, ?, ?, NULL)",
            [(work, i, p) for i, p in enumerate(people)],
        )
    conn.executemany(
        "INSERT INTO award_statements VALUES (?, ?, ?, ?, NULL, NULL, 'normal')",
        STATEMENTS,
    )
    conn.commit()
    films.build(conn, {})


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    fill(conn)
    yield conn
    conn.close()


def rows(db, sql):
    return sorted(db.execute(sql).fetchall())


def test_credits_keep_humans_with_a_label_in_films(db):
    core.build(db, CATEGORIES)
    assert rows(db, "SELECT work, position, person FROM credits") == [
        ("W1", 0, "H1"),
        ("W2", 0, "H4"),
        ("W3", 0, "H5"),
        ("W4", 0, "H2"),
        ("W4", 1, "H6"),
        ("W6", 0, "H5"),
    ]


def test_dropped_credits_say_why(db):
    core.build(db, CATEGORIES)
    assert rows(db, "SELECT work, position, person, reason FROM dropped_credits") == [
        ("W1", 1, "N1", "not human"),
        ("W1", 2, "U1", "no label"),
    ]


def test_core_films_come_from_statements_on_films_and_for_work(db):
    core.build(db, CATEGORIES)
    assert rows(db, "SELECT work, on_film, for_work FROM core_films") == [
        ("W1", 1, 0),
        ("W2", 0, 1),
        ("W6", 1, 0),
    ]


def test_a_film_with_no_credited_cast_is_not_a_core_film(db):
    core.build(db, CATEGORIES)
    assert "W7" not in [w for (w,) in db.execute("SELECT work FROM core_films")]


def test_a_core_category_on_a_work_that_is_not_a_film_makes_no_core_film(db):
    core.build(db, CATEGORIES)
    assert "W5" not in [w for (w,) in db.execute("SELECT work FROM core_films")]


def test_core_actors_are_core_casts_and_honorary_recipients_in_a_cast(db):
    core.build(db, CATEGORIES)
    assert rows(db, "SELECT person, via FROM core_actors") == [
        ("H1", "cast"),
        ("H2", "honorary"),
        ("H4", "cast"),
        ("H5", "cast"),
    ]


def test_a_competitive_winner_is_core_only_through_a_core_cast(db):
    db.execute(
        "INSERT INTO award_statements VALUES ('H6', 'P166', 'C1', NULL,"
        " NULL, NULL, 'normal')"
    )
    core.build(db, CATEGORIES)
    assert "H6" not in [p for (p,) in db.execute("SELECT person FROM core_actors")]


def test_a_core_cast_member_with_an_honorary_award_is_core_by_cast(db):
    db.execute(
        "INSERT INTO award_statements VALUES ('H1', 'P166', 'C2', NULL,"
        " NULL, NULL, 'normal')"
    )
    core.build(db, CATEGORIES)
    assert rows(db, "SELECT via FROM core_actors WHERE person = 'H1'") == [("cast",)]


def test_core_categories_are_recorded(db):
    core.build(db, CATEGORIES)
    assert rows(db, "SELECT category, family, kind FROM core_categories") == [
        ("C1", "Q19020", "competitive"),
        ("C2", "Q19020", "honorary"),
        ("C4", "Q732997", "competitive"),
    ]


def test_a_category_not_linked_to_its_family_is_refused(db):
    with pytest.raises(ValueError, match="C3"):
        core.build(db, {**CATEGORIES, "C3": ("Q19020", "competitive")})
    assert not db.execute(
        "SELECT name FROM sqlite_master WHERE name = 'core_films'"
    ).fetchall()


def test_a_category_linked_to_another_core_family_is_refused(db):
    with pytest.raises(ValueError, match="C4"):
        core.build(db, {**CATEGORIES, "C4": ("Q1011547", "competitive")})


def test_a_family_outside_the_three_is_refused(db):
    with pytest.raises(ValueError, match="Q999"):
        core.build(db, {**CATEGORIES, "C3": ("Q999", "competitive")})


def test_a_rebuild_replaces_the_previous_result(db):
    core.build(db, CATEGORIES)
    core.build(db, {"C1": ("Q19020", "competitive")})
    assert rows(db, "SELECT work FROM core_films") == [("W1",), ("W2",)]
    assert rows(db, "SELECT person FROM core_actors WHERE via = 'honorary'") == []


def test_build_reports_its_counts(db):
    assert core.build(db, CATEGORIES) == core.Summary(
        categories=3,
        honorary_categories=1,
        credits=6,
        not_human=1,
        no_label=1,
        core_films=3,
        dropped_without_cast=1,
        core_actors=4,
        honorary_actors=1,
    )


def test_categories_are_read_from_a_csv_file(tmp_path):
    path = tmp_path / "categories.csv"
    path.write_text(
        "qid,label,family,kind\n"
        'C1,"Best Picture, of the year",Q19020,competitive\n'
        "C2,Honorary Award,Q19020,honorary\n"
    )
    assert core.load_categories(path) == {
        "C1": ("Q19020", "competitive"),
        "C2": ("Q19020", "honorary"),
    }


def test_a_category_of_an_unknown_kind_is_refused(tmp_path):
    path = tmp_path / "categories.csv"
    path.write_text("qid,label,family,kind\nC1,Best Picture,Q19020,special\n")
    with pytest.raises(ValueError, match="special"):
        core.load_categories(path)


def test_the_reviewed_category_list_in_data_loads():
    categories = core.load_categories(directories.data(cli.CATEGORIES))
    kinds = [kind for _, kind in categories.values()]
    assert (kinds.count("competitive"), kinds.count("honorary")) == (109, 12)
    assert {family for family, _ in categories.values()} == set(core.FAMILIES)


def test_the_stage3_command_builds_the_tables(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    conn.close()
    categories = tmp_path / "categories.csv"
    categories.write_text(
        "qid,label,family,kind\n"
        "C1,Best Picture,Q19020,competitive\n"
        "C2,Honorary Award,Q19020,honorary\n"
    )

    assert (
        commands.choose_core(["--db", str(path), "--categories", str(categories)]) == 0
    )

    out = capsys.readouterr().out
    assert "2 core films" in out and "3 core actors" in out
    conn = store.connect(path)
    assert rows(conn, "SELECT work FROM core_films") == [("W1",), ("W2",)]
    conn.close()


def test_the_stage3_command_uses_the_list_in_data_by_default(tmp_path):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    reviewed = core.load_categories(directories.data(cli.CATEGORIES))
    conn.executemany(
        "INSERT INTO links VALUES (?, 'P31', ?)",
        [(q, family) for q, (family, _) in reviewed.items()],
    )
    conn.commit()
    conn.close()

    assert commands.choose_core(["--db", str(path)]) == 0

    conn = store.connect(path)
    assert len(rows(conn, "SELECT category FROM core_categories")) == len(reviewed)
    conn.close()


def test_the_stage3_command_refuses_a_missing_database(tmp_path, capsys):
    path = tmp_path / "missing.db"
    assert commands.choose_core(["--db", str(path)]) == 2
    assert "missing.db" in capsys.readouterr().err
    assert not path.exists()


def test_the_stage3_command_refuses_a_database_without_stage2(tmp_path, capsys):
    path = tmp_path / "w.db"
    store.connect(path).close()
    assert commands.choose_core(["--db", str(path)]) == 2
    assert "stage 2" in capsys.readouterr().err


def test_the_stage3_command_refuses_a_database_from_an_older_stage1(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    conn.execute("DROP TABLE work_genres")
    conn.close()
    assert commands.choose_core(["--db", str(path)]) == 2
    assert "work_genres" in capsys.readouterr().err
