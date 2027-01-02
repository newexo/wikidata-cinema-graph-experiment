import itertools
import sqlite3

import networkx as nx
import pytest
from art_graph.cinema import ACTING, FILM
from art_graph.graph import graph_io, weighting
from art_graph.graph.node_types import PersonNode, WorkNode

from .. import core, core_graph, reduction, store
from . import commands

# Core films F1 to F3 chain A-B-C-D, F2 credits B twice, and F4 credits E
# alone. F5 joins A and D outside the core. The reduced core keeps F1 and F2,
# with F1 ranking B ahead of A against statement order. F4 has no label.
CAST = {
    "F1": ["A", "B"],
    "F2": ["B", "C", "B"],
    "F3": ["C", "D"],
    "F4": ["E"],
    "F5": ["A", "D"],
}
CORE = ["F1", "F2", "F3", "F4"]
REDUCED = [("F1", 0, "A", 2), ("F1", 1, "B", 1), ("F2", 0, "B", 1), ("F2", 1, "C", 2)]
LABELS = {
    "F1": "First",
    "F2": "Second",
    "F3": "Third",
    "F4": None,
    "A": "Ann",
    "B": "Bob",
    "C": "Cat",
    "D": "Dan",
    "E": "Eve",
}
DATES = [("F1", 0, "+1999-05-01T00:00:00Z"), ("F1", 1, "+1998-00-00T00:00:00Z")]


def database(path: str = ":memory:") -> sqlite3.Connection:
    conn = store.connect(path)
    for tables in (store.TABLES, core.TABLES, reduction.TABLES):
        for name, columns in tables.items():
            conn.execute(f"CREATE TABLE IF NOT EXISTS {name} ({columns})")
    for work, people in CAST.items():
        conn.executemany(
            "INSERT INTO credits VALUES (?, ?, ?)",
            [(work, i, p) for i, p in enumerate(people)],
        )
    conn.executemany("INSERT INTO core_films VALUES (?, 1, 0)", [(w,) for w in CORE])
    actors = sorted({p for w in CORE for p in CAST[w]})
    conn.executemany(
        "INSERT INTO core_actors VALUES (?, 'cast')", [(p,) for p in actors]
    )
    conn.executemany("INSERT INTO reduced_credits VALUES (?, ?, ?, ?)", REDUCED)
    conn.executemany(
        "INSERT INTO reduced_films VALUES (?)", [(w,) for w in ("F1", "F2")]
    )
    conn.executemany(
        "INSERT INTO reduced_actors VALUES (?)", [(p,) for p in ("A", "B", "C")]
    )
    conn.executemany(
        "INSERT INTO names VALUES (?, ?, 'en', NULL, 0, NULL)", LABELS.items()
    )
    conn.executemany("INSERT INTO work_dates VALUES (?, ?, ?, 11)", DATES)
    conn.commit()
    return conn


@pytest.fixture
def conn():
    c = database()
    yield c
    c.close()


def test_reduced_core_matches_its_tables(conn):
    g = core_graph.core_graph(conn)
    works = {n for n in g if not n.is_person}
    people = {n for n in g if n.is_person}
    assert works == {WorkNode("F1"), WorkNode("F2")}
    assert people == {PersonNode(p) for p in ("A", "B", "C")}
    (credits,) = conn.execute("SELECT count(*) FROM reduced_credits").fetchone()
    assert g.number_of_edges() == credits


def _job(g: nx.Graph, work: str, person: str) -> dict:
    (job,) = g.edges[WorkNode(work), PersonNode(person)]["jobs"]
    return job


def test_reduced_edges_are_acting_at_the_billing_rank(conn):
    g = core_graph.core_graph(conn)
    assert _job(g, "F1", "A") == {"name": ACTING, "position": 2, "characters": []}
    assert _job(g, "F1", "B")["position"] == 1


def test_full_core_takes_every_credit_of_core_films_only(conn):
    g = core_graph.core_graph(conn, reduced=False)
    assert {n.id for n in g if not n.is_person} == {"F1", "F2", "F3"}
    assert {n.id for n in g if n.is_person} == {"A", "B", "C", "D"}
    assert WorkNode("F5") not in g
    assert g.number_of_edges() == 6


def test_full_core_positions_by_statement_from_1_keeping_a_person_at_their_first(
    conn,
):
    g = core_graph.core_graph(conn, reduced=False)
    assert _job(g, "F2", "B")["position"] == 1
    assert _job(g, "F2", "C")["position"] == 2


def test_a_film_with_no_label_is_left_out_with_its_credits(conn):
    g = core_graph.core_graph(conn, reduced=False)
    assert WorkNode("F4") not in g
    assert PersonNode("E") not in g


def test_a_person_with_no_label_is_left_out_with_their_credits(conn):
    conn.execute("UPDATE names SET label = NULL WHERE qid = 'C'")
    g = core_graph.core_graph(conn)
    assert PersonNode("C") not in g
    assert g.number_of_edges() == len(REDUCED) - 1


def test_nodes_are_named_by_label_and_films_dated_by_earliest_year(conn):
    g = core_graph.core_graph(conn, reduced=False)
    assert g.nodes[WorkNode("F1")] == {
        "title": "First",
        "kind": FILM,
        "year": 1998,
        "image": None,
        "rating": None,
        "votes": None,
    }
    assert g.nodes[WorkNode("F3")]["year"] is None
    assert g.nodes[PersonNode("A")] == {"name": "Ann", "image": None}


def _moves_by_sql(conn: sqlite3.Connection, a: str, b: str) -> int | None:
    """Moves from actor a to actor b in the full core, by SQL alone, up to 2."""
    core_credits = """SELECT c.work, c.person FROM credits c
                      JOIN core_films f ON f.work = c.work"""
    one = conn.execute(
        f"""SELECT 1 FROM ({core_credits}) x JOIN ({core_credits}) y
            ON x.work = y.work WHERE x.person = ? AND y.person = ?""",
        (a, b),
    ).fetchone()
    if one:
        return 1
    two = conn.execute(
        f"""SELECT 1 FROM ({core_credits}) x JOIN ({core_credits}) m1
            ON x.work = m1.work JOIN ({core_credits}) m2 ON m1.person = m2.person
            JOIN ({core_credits}) y ON m2.work = y.work
            WHERE x.person = ? AND y.person = ?""",
        (a, b),
    ).fetchone()
    return 2 if two else None


def test_paths_between_actors_agree_with_sql(conn):
    g = core_graph.core_graph(conn, reduced=False)
    seen = set()
    # E acts only in F4, which has no label, so E is not in the graph.
    for a, b in itertools.combinations("ABCD", 2):
        try:
            hops = nx.shortest_path_length(g, PersonNode(a), PersonNode(b))
            moves = hops // 2 if hops <= 4 else None
        except nx.NetworkXNoPath:
            moves = None
        assert moves == _moves_by_sql(conn, a, b), (a, b)
        seen.add(moves)
    assert seen == {1, 2, None}


def test_the_billing_feeds_artist_graphs_murdock_rule(conn):
    g = core_graph.core_graph(conn)
    scores = weighting.billing()(g, WorkNode("F1"))
    assert scores[PersonNode("B")] > scores[PersonNode("A")]


def test_a_saved_graph_loads_back_the_same(conn, tmp_path):
    g = core_graph.core_graph(conn, reduced=False)
    graph_io.save(g, tmp_path / "core.jsonl")
    back = graph_io.load(tmp_path / "core.jsonl")
    assert dict(back.nodes(data=True)) == dict(g.nodes(data=True))
    assert {frozenset((u, v)): d for u, v, d in back.edges(data=True)} == {
        frozenset((u, v)): d for u, v, d in g.edges(data=True)
    }


def _file_database(tmp_path):
    path = tmp_path / "wd.db"
    database(str(path)).close()
    return path


def test_the_command_saves_the_graph_and_reports_its_size(tmp_path, capsys):
    db, out = _file_database(tmp_path), tmp_path / "core.jsonl"
    assert commands.build_professional_graph(["--db", str(db), "--out", str(out)]) == 0
    assert graph_io.load(out).number_of_edges() == len(REDUCED)
    assert "2 films, 3 actors and 4 credits" in capsys.readouterr().out


def test_the_command_loads_the_full_core_when_asked(tmp_path):
    db, out = _file_database(tmp_path), tmp_path / "core.jsonl"
    assert (
        commands.build_professional_graph(
            ["--db", str(db), "--out", str(out), "--full"]
        )
        == 0
    )
    assert graph_io.load(out).number_of_edges() == 6


def test_the_command_refuses_to_replace_a_file(tmp_path, capsys):
    db, out = _file_database(tmp_path), tmp_path / "core.jsonl"
    out.write_text("keep")
    assert commands.build_professional_graph(["--db", str(db), "--out", str(out)]) == 2
    assert out.read_text() == "keep"
    assert "refused" in capsys.readouterr().err


def test_the_command_refuses_a_database_without_the_reduced_core(tmp_path, capsys):
    path = tmp_path / "bare.db"
    sqlite3.connect(path).close()
    out = tmp_path / "core.jsonl"
    assert (
        commands.build_professional_graph(["--db", str(path), "--out", str(out)]) == 2
    )
    assert not out.exists()
    assert "refused" in capsys.readouterr().err
