import math

import pytest
from art_graph.graph.pagerank import DAMPING as D
from art_graph.graph.pagerank import NotConverged

from .. import core, reduction, stage4, store
from . import commands
from .test_core import CATEGORIES, fill


def database(cast, core_films):
    """A stage 3 database holding only what stage 4 reads."""
    conn = store.connect(":memory:")
    for name, columns in core.TABLES.items():
        conn.execute(f"CREATE TABLE IF NOT EXISTS {name} ({columns})")
    for work, people in cast.items():
        conn.executemany(
            "INSERT INTO credits VALUES (?, ?, ?)",
            [(work, i, p) for i, p in enumerate(people)],
        )
    conn.executemany(
        "INSERT INTO core_films VALUES (?, 1, 0)", [(w,) for w in core_films]
    )
    actors = sorted({p for w in core_films for p in cast[w]})
    conn.executemany(
        "INSERT INTO core_actors VALUES (?, 'cast')", [(p,) for p in actors]
    )
    return conn


# Core films F1 to F3 form the path A-B-C-D; F5 joins A and D outside the core,
# and F4 is a separate piece.
SQUARE = {
    "F1": ["A", "B"],
    "F2": ["B", "C"],
    "F3": ["C", "D"],
    "F4": ["E"],
    "F5": ["A", "D"],
}


@pytest.fixture
def square():
    conn = database(SQUARE, ["F1", "F2", "F3"])
    yield stage4.load(conn)
    conn.close()


def test_load_keeps_each_person_once_per_film_in_billing_order():
    conn = database({"F1": ["A", "B", "A"]}, ["F1"])
    g = stage4.load(conn)
    assert g.cast == {"F1": ["A", "B"]}
    assert g.incidence.nnz == 2


def test_load_can_read_the_reduced_core_in_billing_rank_order():
    conn = database(SQUARE, ["F1", "F2", "F3"])
    for table, columns in reduction.TABLES.items():
        conn.execute(f"CREATE TABLE {table} ({columns})")
    # F1 ranks B ahead of A, against statement order; F4 was dropped.
    conn.executemany(
        "INSERT INTO reduced_credits VALUES (?, ?, ?, ?)",
        [("F1", 0, "A", 2), ("F1", 1, "B", 1), ("F2", 0, "B", 1)],
    )
    conn.executemany("INSERT INTO reduced_films VALUES (?)", [("F1",), ("F2",)])
    conn.executemany("INSERT INTO reduced_actors VALUES (?)", [("A",), ("B",)])
    g = stage4.load(conn, reduced=True)
    assert g.cast == {"F1": ["B", "A"], "F2": ["B"]}
    assert stage4.sizes(g) == stage4.Sizes(
        films=2, actors=2, credits=3, core_films=2, core_actors=2
    )


def test_sizes_count_the_full_graph_and_the_core(square):
    assert stage4.sizes(square) == stage4.Sizes(
        films=5, actors=5, credits=9, core_films=3, core_actors=4
    )


def test_actor_puzzles_inside_the_core_move_through_core_films(square):
    # A-B, B-C and C-D are one move; A-C and B-D are two, each through one actor.
    assert stage4.actor_puzzles_in_core(square) == stage4.Puzzles(3, 2, 2)


def test_actor_puzzles_may_move_through_any_film(square):
    # F5 adds A-D, so A-C and B-D each have two middle actors.
    assert stage4.actor_puzzles(square) == stage4.Puzzles(4, 2, 0)


def test_film_puzzles_move_through_any_actor(square):
    # F1-F2 and F2-F3 are one move; F1-F3 goes through F2 or F5.
    assert stage4.film_puzzles(square) == stage4.Puzzles(2, 1, 0)


def test_dominance_measures_the_paths_each_middle_actor_carries():
    # H co-stars with every core actor, and the others only with H.
    conn = database(
        {"F1": ["H", "A"], "F2": ["H", "B"], "F3": ["H", "C"]}, ["F1", "F2", "F3"]
    )
    d = stage4.dominance(stage4.load(conn), tops=(1, 4), leaders=2)
    assert d.shares == {1: pytest.approx(6 / 9), 4: pytest.approx(1.0)}
    assert d.leaders == [("H", 4), ("A", 2)]


def test_pagerank_of_one_film_with_two_actors_matches_the_closed_form():
    pr = stage4.pagerank({"F": ["A", "B"]})
    u = (1 - D) / 3
    film = u * (1 + 2 * D) / (1 - D * D)
    assert pr.scores[("film", "F")] == pytest.approx(film, abs=1e-12)
    assert pr.scores[("actor", "A")] == pytest.approx((1 - film) / 2, abs=1e-12)
    assert pr.iterations > 1


def test_pagerank_is_computed_on_the_largest_connected_component(square):
    pr = stage4.pagerank(square.cast)
    assert (pr.nodes, pr.components, pr.largest) == (10, 2, 8)
    assert ("actor", "E") not in pr.scores
    assert math.fsum(pr.scores.values()) == pytest.approx(1.0, abs=1e-12)


def test_weighted_pagerank_follows_billing_with_art_graphs_decay():
    pr = stage4.pagerank({"F": ["A", "B"]}, rules=stage4.BILLING)
    u = (1 - D) / 3
    film = u * (1 + 2 * D) / (1 - D * D)
    first = 1 / (1 + math.exp(-0.77))
    assert pr.scores[("actor", "A")] == pytest.approx(u + D * film * first, abs=1e-12)
    assert pr.scores[("actor", "A")] > pr.scores[("actor", "B")]


def test_pagerank_refuses_to_stop_short_of_convergence():
    with pytest.raises(NotConverged):
        stage4.pagerank({"F": ["A", "B"]}, max_iterations=2)


def test_auc_scores_items_outside_the_component_as_zero():
    scores = {("actor", "A"): 0.3, ("actor", "B"): 0.1}
    marks = {"A": 1, "B": 0, "C": 0}
    assert stage4.auc(scores, "actor", marks) == pytest.approx(1.0)
    assert stage4.auc(scores, "actor", {"C": 1, "B": 0}) == pytest.approx(0.0)


def write(path, rows):
    path.write_text("".join(",".join(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_the_command_prints_the_measurements(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    core.build(conn, CATEGORIES)
    conn.close()
    marks = tmp_path / "marks.csv"
    write(
        marks,
        [
            ("number", "name", "recognise"),
            ("1", "Leading Actor", "y"),
            ("2", "Second Lead", ""),
        ],
    )
    key = write(tmp_path / "key.csv", [("number", "qid"), ("1", "H1"), ("2", "H4")])
    assert (
        commands.measure_core(
            ["--db", str(path), "--actors-marks", str(marks), "--actors-key", str(key)]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "core: 3 films, 4 actors" in out
    assert "actor puzzles inside the core:" in out
    assert (
        "PageRank full:" in out
        and "PageRank core:" in out
        and "PageRank billing:" in out
        and "PageRank outward:" in out
    )
    assert "AUC actors full:" in out
    assert "AUC films" not in out


def test_the_command_can_measure_the_reduced_core(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    conn.execute("INSERT INTO work_languages VALUES ('W1', 0, ?)", (reduction.ENGLISH,))
    conn.commit()
    core.build(conn, CATEGORIES)
    reduction.build(conn)
    conn.close()
    assert commands.measure_core(["--db", str(path), "--reduced"]) == 0
    out = capsys.readouterr().out
    assert "reduced core: 1 films, 1 actors" in out
    assert "PageRank reduced:" in out and "PageRank billing:" in out
    assert "PageRank outward:" in out
    assert "PageRank full:" not in out


def test_the_command_refuses_a_database_without_the_reduced_core(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    core.build(conn, CATEGORIES)
    conn.close()
    assert commands.measure_core(["--db", str(path), "--reduced"]) == 2
    assert "no reduced core" in capsys.readouterr().err


def test_the_command_refuses_a_missing_database(tmp_path, capsys):
    assert commands.measure_core(["--db", str(tmp_path / "none.db")]) == 2
    assert "does not exist" in capsys.readouterr().err


def test_the_command_needs_marks_and_key_together(tmp_path, capsys):
    path = tmp_path / "w.db"
    conn = store.connect(path)
    fill(conn)
    core.build(conn, CATEGORIES)
    conn.close()
    with pytest.raises(SystemExit):
        commands.measure_core(
            ["--db", str(path), "--films-marks", str(tmp_path / "m.csv")]
        )
