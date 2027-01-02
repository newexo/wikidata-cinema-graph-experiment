import csv

import pytest

from .. import core, fame_sheets, familiarity, store
from . import commands

ACTORS = {
    "A1": "Anna Berg",
    "A2": "Carl Dunn",
    "A3": "Erik Falk",
    "A4": "Miss Garbo",  # an honorific is never a decoy's first name
    "A5": "Hal Ives",
}
FILMS = {
    "F1": "Silent River",
    "F2": "Golden Road",
    "F3": "Night Train",
    "F4": "The Mirror",  # an article: never half of a decoy title
    "F5": "Blue Harbour",
}
DATES = [("F1", 0, "+1950-01-01T00:00:00Z", 9), ("F2", 0, "+1961-05-01T00:00:00Z", 11)]
CREDITS = [("F1", 0, "A1"), ("F1", 1, "A2"), ("F2", 0, "A3"), ("F3", 0, "A1")]


def build(conn):
    with conn:
        for table, columns in core.TABLES.items():
            conn.execute(f"CREATE TABLE {table} ({columns})")
        for qid, label in {**ACTORS, **FILMS}.items():
            conn.execute(
                "INSERT INTO names VALUES (?, ?, 'en', NULL, 0, 1)", (qid, label)
            )
        conn.executemany(
            "INSERT INTO core_actors VALUES (?, 'cast')", [(q,) for q in ACTORS]
        )
        conn.executemany(
            "INSERT INTO core_films VALUES (?, 1, 0)", [(q,) for q in FILMS]
        )
        conn.executemany("INSERT INTO work_dates VALUES (?, ?, ?, ?)", DATES)
        conn.executemany("INSERT INTO credits VALUES (?, ?, ?)", CREDITS)


@pytest.fixture
def db():
    conn = store.connect(":memory:")
    build(conn)
    yield conn
    conn.close()


@pytest.fixture
def sheets(db, tmp_path):
    s = fame_sheets.Sample(actors=["A1", "A5"], films=["F1", "F3"])
    fame_sheets.write(tmp_path, fame_sheets.tables(db, s))
    return tmp_path


def test_norm_drops_case_punctuation_accents_and_a_leading_article():
    assert familiarity.norm("The  Léon: Professional!") == "leon professional"


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("Silent River", True),
        ("silent river.", True),
        ("Silent River (1950)", True),  # the title inside a longer answer
        ("River", False),  # too short a fragment of a title
        ("Golden Road", False),
        ("", False),
    ],
)
def test_matches(answer, expected):
    assert familiarity.matches(answer, ["Silent River", "Night Train"]) is expected


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("Yes.", True),
        ("no", False),
        ("**Yes**", True),
        ("I think so", None),
        ("", None),
    ],
)
def test_parse_yes_reads_the_first_word(answer, expected):
    assert familiarity.parse_yes(answer) is expected


def test_decoys_match_no_label_and_avoid_honorifics_and_articles(db):
    actors, films = familiarity.decoys(db, [1950, 1961], count=4)
    labels = {familiarity.norm(x) for x in {**ACTORS, **FILMS}.values()}
    assert len(actors) == len(set(actors)) == 4
    assert len(films) == 4 and len({t for t, _ in films}) == 4
    for name in actors + [t for t, _ in films]:
        assert familiarity.norm(name) not in labels
    assert not any(a.startswith("Miss ") for a in actors)
    assert not any("The" in t.split() or "Mirror" in t.split() for t, _ in films)
    assert {y for _, y in films} <= {"1950", "1961"}


def test_decoys_are_the_same_for_the_same_seed(db):
    assert familiarity.decoys(db, [1950], seed=3, count=3) == familiarity.decoys(
        db, [1950], seed=3, count=3
    )


def test_too_many_decoys_are_refused(db):
    with pytest.raises(familiarity.TooFew):
        familiarity.decoys(db, [1950], count=99)


def test_items_are_the_sheets_then_their_decoys(db, sheets):
    items = familiarity.items(db, sheets, count=2)
    assert [(i.kind, i.number, i.qid) for i in items] == [
        ("actor", "1", "A1"),
        ("actor", "2", "A5"),
        ("actor", "d1", ""),
        ("actor", "d2", ""),
        ("film", "1", "F1"),
        ("film", "2", "F3"),
        ("film", "d1", ""),
        ("film", "d2", ""),
    ]
    assert items[0].shown == "Anna Berg"
    assert items[4].shown == "Silent River (1950)"
    assert items[5].shown == "Night Train"  # no date, so no year


def test_the_questions_name_the_item_as_shown():
    film = familiarity.Item("film", "1", "F1", "Silent River", "1950")
    question, followup = familiarity.questions(film)
    assert question == (
        "Do you recognise the film Silent River (1950)? Answer only yes or no."
    )
    assert followup == (
        "Name one actor who appeared in the film Silent River (1950)."
        " Answer with the actor's name only."
    )


def fake(answers):
    """An ask function that answers from a table, recording what it was asked."""
    asked = []

    def ask(prompt):
        asked.append(prompt)
        for key, reply in answers.items():
            if key in prompt:
                return reply
        return "No."

    ask.asked = asked
    return ask


def test_a_yes_is_followed_up_and_checked_against_the_credits(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)
    ask = fake(
        {
            "recognise Anna Berg": "Yes.",
            "the actor Anna Berg": "Night Train",
            "recognise Hal Ives": "Yes.",
            "the actor Hal Ives": "Silent River",  # Hal Ives is not credited in it
            "film Silent River (1950)? Answer": "Yes",
            "film Silent River (1950). Answer": "Carl Dunn",
        }
    )
    out = tmp_path / "out.csv"
    familiarity.run(db, ask, items, out)
    rows = {(r["kind"], r["number"]): r for r in csv.DictReader(open(out))}
    assert rows[("actor", "1")]["verified"] == "1"
    assert rows[("actor", "2")]["verified"] == "0"
    assert rows[("film", "1")]["verified"] == "1"
    assert rows[("film", "2")]["yes"] == "0"
    assert rows[("film", "2")]["followup"] == ""
    assert sum("Name one" in p for p in ask.asked) == 3


def test_a_decoy_is_never_verified(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)
    decoy = next(i for i in items if i.number == "d1" and i.kind == "actor")
    ask = fake({"recognise": "Yes.", "Name one": "Silent River"})
    out = tmp_path / "out.csv"
    familiarity.run(db, ask, [decoy], out)
    (row,) = csv.DictReader(open(out))
    assert (row["yes"], row["verified"]) == ("1", "0")


def test_an_unreadable_answer_is_neither_yes_nor_no(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)[:1]
    out = tmp_path / "out.csv"
    familiarity.run(db, fake({"recognise": "Perhaps."}), items, out)
    (row,) = csv.DictReader(open(out))
    assert (row["yes"], row["followup"], row["verified"]) == ("", "", "")


def test_a_run_resumes_without_asking_again(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)
    out = tmp_path / "out.csv"
    familiarity.run(db, fake({}), items[:3], out)
    ask = fake({})
    familiarity.run(db, ask, items, out)
    assert len(ask.asked) == len(items) - 3
    assert len(list(csv.DictReader(open(out)))) == len(items)


def test_kappa():
    assert familiarity.kappa([1, 0, 1, 0], [1, 0, 1, 0]) == 1
    assert familiarity.kappa([1, 1, 0, 0], [1, 0, 1, 0]) == 0
    assert familiarity.kappa([1, 1, 1, 1], [1, 1, 1, 1]) != familiarity.kappa(
        [1, 1, 1, 1], [1, 1, 1, 1]
    )  # undefined: NaN


def test_summarise_compares_a_model_with_the_marks():
    rows = [
        {"kind": "film", "number": "1", "yes": "1", "verified": "1"},
        {"kind": "film", "number": "2", "yes": "1", "verified": "0"},
        {"kind": "film", "number": "d1", "yes": "1", "verified": "0"},
        {"kind": "film", "number": "d2", "yes": "0", "verified": "0"},
    ]
    marks = {("film", "1"): 1, ("film", "2"): 0}
    (s,) = familiarity.summarise(rows, marks)
    assert s.kind == "film" and s.items == 2
    assert (s.yes, s.decoy_yes, s.verified) == (1.0, 0.5, 0.5)
    assert s.kappa_verified == 1.0
    assert (s.verified_if_marked, s.verified_if_unmarked) == (1.0, 0.0)


def stage3_db(tmp_path):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    build(conn)
    conn.close()
    return path


def test_the_command_refuses_a_missing_database(tmp_path, capsys):
    argv = ["--db", str(tmp_path / "none.db"), "--sheets", str(tmp_path)]
    assert commands.familiarity([*argv, "--out", str(tmp_path), "--model", "m"]) == 2
    assert "does not exist" in capsys.readouterr().err


def test_the_command_refuses_a_database_without_stage3(tmp_path, capsys):
    path = tmp_path / "w.db"
    store.connect(path).close()
    argv = ["--db", str(path), "--sheets", str(tmp_path), "--out", str(tmp_path)]
    assert commands.familiarity([*argv, "--model", "m"]) == 2
    assert "run stage 3 first" in capsys.readouterr().err


def test_the_command_asks_each_model_in_turn(tmp_path, monkeypatch, capsys):
    db = stage3_db(tmp_path)
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    conn = store.connect(db)
    s = fame_sheets.Sample(actors=["A1"], films=["F1"])
    fame_sheets.write(sheets, fame_sheets.tables(conn, s))
    conn.close()
    asked = []
    monkeypatch.setattr(
        familiarity,
        "ollama",
        lambda model, num_predict: lambda p: asked.append(model) or "No.",
    )
    out = tmp_path / "out"
    argv = ["--db", str(db), "--sheets", str(sheets), "--out", str(out), "--prefix", ""]
    argv += ["--decoys", "1", "--model", "m1", "--model", "m:2"]
    assert commands.familiarity(argv) == 0
    assert sorted(p.name for p in out.iterdir()) == ["items.csv", "m1.csv", "m_2.csv"]
    assert asked == ["m1"] * 4 + ["m:2"] * 4


def test_the_command_refuses_more_decoys_than_the_core_can_give(tmp_path, capsys):
    db = stage3_db(tmp_path)
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    conn = store.connect(db)
    s = fame_sheets.Sample(actors=["A1"], films=["F1"])
    fame_sheets.write(sheets, fame_sheets.tables(conn, s))
    conn.close()
    out = tmp_path / "out"
    argv = ["--db", str(db), "--sheets", str(sheets), "--out", str(out), "--prefix", ""]
    assert commands.familiarity([*argv, "--decoys", "99", "--model", "m"]) == 2
    assert capsys.readouterr().err.startswith("refused: ")
    assert not out.exists()


def test_the_summary_command_prints_a_row_per_model_and_kind(tmp_path, capsys):
    results = tmp_path / "results"
    results.mkdir()
    (results / "items.csv").write_text("kind,number,qid,text,year\n")
    (results / "m1.csv").write_text(
        "kind,number,qid,shown,answer,yes,followup,verified\n"
        "film,1,F1,Silent River (1950),Yes,1,Carl Dunn,1\n"
        "film,2,F3,Night Train,No,0,,\n"
        "film,d1,,Blue Road (1950),Yes,1,Anna Berg,0\n"
    )
    marks = tmp_path / "marks"
    marks.mkdir()
    (marks / "actors-marks.csv").write_text("number,name,recognise as an actor (y/n)\n")
    (marks / "films-marks.csv").write_text(
        "number,title,year,recognise as a film (y/n)\n"
        "1,Silent River,1950,y\n"
        "2,Night Train,,\n"
    )
    argv = ["--results", str(results)]
    argv += ["--actors-marks", str(marks / "actors-marks.csv")]
    argv += ["--films-marks", str(marks / "films-marks.csv")]
    assert commands.familiarity_summary(argv) == 0
    out = capsys.readouterr().out
    assert "m1" in out and "film" in out
    assert "0 of 0 actors and 1 of 2 films marked y" in out


def test_the_evidence_prompt_allows_unknown():
    actor = familiarity.Item("actor", "1", "A1", "Anna Berg", "")
    assert familiarity.evidence_prompt(actor) == (
        "Name up to three films in which the actor Anna Berg appeared. Answer"
        " with the film titles only, one per line. If you don't know this actor,"
        " answer only: unknown"
    )
    film = familiarity.Item("film", "1", "F1", "Silent River", "1950")
    assert familiarity.evidence_prompt(film).startswith(
        "Name up to three actors who appeared in the film Silent River (1950)."
    )


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("unknown", []),
        ("Unknown.", []),
        (
            "1. Silent River (1950)\n2. Night Train\n3. Golden Road\n4. Blue",
            ["Silent River", "Night Train", "Golden Road"],
        ),
        ("- **Silent River**\n* Night Train", ["Silent River", "Night Train"]),
        ('"Night Train".', ["Night Train"]),
    ],
)
def test_named_reads_up_to_three_names(answer, expected):
    assert familiarity.named(answer) == expected


def test_evidence_counts_the_names_found_in_the_credits(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)
    ask = fake(
        {
            "actor Anna Berg": "Night Train\nSilent River\nGolden Road",
            "actor Hal Ives": "unknown",
            "film Silent River (1950)": "1. Anna Berg\n2. Erik Falk",
        }
    )
    out = tmp_path / "evidence.csv"
    familiarity.run_evidence(db, ask, items, out)
    rows = {(r["kind"], r["number"]): r for r in csv.DictReader(open(out))}
    assert list(rows[("actor", "1")].values())[-2:] == ["3", "2"]
    assert list(rows[("actor", "2")].values())[-2:] == ["0", "0"]
    assert list(rows[("film", "1")].values())[-2:] == ["2", "1"]


def test_evidence_for_a_decoy_is_never_verified(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)
    decoy = next(i for i in items if i.number == "d1" and i.kind == "film")
    out = tmp_path / "evidence.csv"
    familiarity.run_evidence(db, fake({"Name": "Anna Berg"}), [decoy], out)
    (row,) = csv.DictReader(open(out))
    assert (row["named"], row["verified"]) == ("1", "0")


def test_an_evidence_run_resumes_without_asking_again(db, sheets, tmp_path):
    items = familiarity.items(db, sheets, count=1)
    out = tmp_path / "evidence.csv"
    familiarity.run_evidence(db, fake({}), items[:2], out)
    ask = fake({})
    familiarity.run_evidence(db, ask, items, out)
    assert len(ask.asked) == len(items) - 2


def test_auc():
    assert familiarity.auc([3, 2, 1, 0], [1, 1, 0, 0]) == 1
    assert familiarity.auc([0, 1, 2, 3], [1, 1, 0, 0]) == 0
    assert familiarity.auc([1, 1, 1, 1], [1, 0, 1, 0]) == 0.5


def test_summarise_evidence_compares_a_model_with_the_marks():
    rows = [
        {"kind": "film", "number": "1", "named": "3", "verified": "2"},
        {"kind": "film", "number": "2", "named": "1", "verified": "0"},
        {"kind": "film", "number": "d1", "named": "2", "verified": "0"},
        {"kind": "film", "number": "d2", "named": "0", "verified": "0"},
    ]
    (s,) = familiarity.summarise_evidence(rows, {("film", "1"): 1, ("film", "2"): 0})
    assert (s.kind, s.items, s.named, s.decoy_named) == ("film", 2, 1.0, 0.5)
    assert (s.verified, s.graded, s.auc) == (0.5, 1.0, 1.0)


def test_the_evidence_command_asks_each_model(tmp_path, monkeypatch, capsys):
    db = stage3_db(tmp_path)
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    conn = store.connect(db)
    s = fame_sheets.Sample(actors=["A1"], films=["F1"])
    fame_sheets.write(sheets, fame_sheets.tables(conn, s))
    conn.close()
    seen = []
    monkeypatch.setattr(
        familiarity,
        "ollama",
        lambda model, num_predict=40: lambda p: seen.append(num_predict) or "unknown",
    )
    out = tmp_path / "out"
    argv = ["--db", str(db), "--sheets", str(sheets), "--out", str(out), "--prefix", ""]
    argv += ["--decoys", "1", "--model", "m1"]
    assert commands.evidence(argv) == 0
    assert sorted(p.name for p in out.iterdir()) == ["items.csv", "m1.csv"]
    assert seen == [familiarity.EVIDENCE_TOKENS] * 4


def test_the_summary_command_reads_evidence_files(tmp_path, capsys):
    results = tmp_path / "results"
    results.mkdir()
    (results / "m1.csv").write_text(
        "kind,number,qid,shown,answer,named,verified\n"
        "film,1,F1,Silent River (1950),Anna Berg,1,1\n"
        "film,2,F3,Night Train,unknown,0,0\n"
    )
    marks = tmp_path / "films-marks.csv"
    marks.write_text("number,title,year,recognise as a film (y/n)\n1,a,,y\n2,b,,\n")
    actors = tmp_path / "actors-marks.csv"
    actors.write_text("number,name,recognise as an actor (y/n)\n")
    argv = ["--results", str(results), "--actors-marks", str(actors)]
    assert commands.familiarity_summary([*argv, "--films-marks", str(marks)]) == 0
    out = capsys.readouterr().out
    assert "auc" in out and "1.00" in out


def test_read_marks_takes_y_in_the_last_column_as_marked(tmp_path):
    path = tmp_path / "marks.csv"
    path.write_text("number,name,recognise (y/n)\n1,A,y\n2,B,n\n3,C, Y \n4,D,\n")
    assert familiarity.read_marks(path, "actor") == {
        ("actor", "1"): 1,
        ("actor", "2"): 0,
        ("actor", "3"): 1,
        ("actor", "4"): 0,
    }
