"""The demo database: a synthetic dump run through the real pipeline.

Every expected value here is derived by hand from the world declared in
``synthetic_world``, and the comments say how. A failure means either the
pipeline's behaviour changed or the derivation is wrong; find out which before
changing anything.
"""

import math
import sqlite3

import networkx as nx
import numpy as np
import pytest
from art_graph.graph import weighting
from art_graph.graph.node_types import PersonNode, WorkNode

from .. import core_graph, stage4
from .synthetic_world import (
    A1,
    A2,
    A3,
    A4,
    A5,
    A6,
    A7,
    A8,
    A9,
    A10,
    A11,
    A12,
    F1,
    F2,
    F3,
    F4,
    F5,
    F6,
    F7,
    F8,
    F9,
    F10,
    build_demo_database,
)

MURDOCK = -0.77


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    path = build_demo_database(tmp_path_factory.mktemp("demo"))
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    yield c
    c.close()


def _set(conn, sql):
    return {row[0] for row in conn.execute(sql)}


# Stage 2. Every work with a cast is a work; F6 is an animated film and F7 is
# of the listed class, so both are excluded and the other eight are films.


def test_the_films_exclude_the_animated_and_the_listed(conn):
    assert _set(conn, "SELECT work FROM films") == {F1, F2, F3, F4, F5, F8, F9, F10}
    assert set(conn.execute("SELECT work, reason FROM excluded_films")) == {
        (F6, "animated"),
        (F7, "listed"),
    }


# Stage 3, the core. F2 drops a cast member with no item (not human) and an
# unlabelled human; F10's only cast member is that unlabelled human.


def test_credits_drop_the_not_human_and_the_unlabelled(conn):
    (credits,) = conn.execute("SELECT count(*) FROM credits").fetchone()
    # F1 3, F2 6, F3 2, F4 1, F5 2, F8 2, F9 1, F10 0
    assert credits == 17
    assert sorted(conn.execute("SELECT work, reason FROM dropped_credits")) == sorted(
        [(F2, "not human"), (F2, "no label"), (F10, "no label")]
    )


def test_core_films_are_the_named_films_with_a_cast(conn):
    # Named in a core category on the film: F1, F3, F4, F8, F9, F10 (F6 is
    # not a film). Named as "for work" on a person: F2. F10 has no credits.
    assert _set(conn, "SELECT work FROM core_films") == {F1, F2, F3, F4, F8, F9}


def test_core_actors_are_core_casts_and_honorary_recipients(conn):
    assert _set(conn, "SELECT person FROM core_actors WHERE via = 'cast'") == {
        A1,
        A2,
        A3,
        A4,
        A5,
        A6,
        A7,
        A8,
        A9,
        A11,
        A12,
    }
    # A5's honorary award is ignored, being core by cast already; A10 acts only
    # in F5, which is not core.
    assert _set(conn, "SELECT person FROM core_actors WHERE via = 'honorary'") == {A10}


# Stage 3, the reduced core: English-language core films, top 5 billed.


def test_the_reduced_core_keeps_english_films(conn):
    assert _set(conn, "SELECT work FROM reduced_films") == {F1, F2, F8, F9}
    assert set(conn.execute("SELECT work, reason FROM reduction_dropped_films")) == {
        (F3, "not English"),
        (F4, "no language"),
    }


def test_the_reduced_core_ranks_by_ordinal_then_statement_order(conn):
    # F1's cast is A1 (ordinal 2), A2 (ordinal 1), A3 (no ordinal). F2's has no
    # ordinals, so its rank is statement order among its credits, and A8 is
    # sixth.
    assert sorted(conn.execute("SELECT work, person, rank FROM reduced_credits")) == (
        sorted(
            [
                (F1, A2, 1),
                (F1, A1, 2),
                (F1, A3, 3),
                (F2, A3, 1),
                (F2, A4, 2),
                (F2, A5, 3),
                (F2, A6, 4),
                (F2, A7, 5),
                (F8, A11, 1),
                (F8, A12, 2),
                (F9, A2, 1),
            ]
        )
    )
    assert list(
        conn.execute("SELECT work, person, rank, reason FROM reduction_dropped_credits")
    ) == [(F2, A8, 6, "beyond top 5")]


# The core graph, built through artist-graph's records. F9 has no label, so it
# and its credit are left out.


def _positions(g):
    return {
        (u.id, v.id) if not u.is_person else (v.id, u.id): d["jobs"][0]["position"]
        for u, v, d in g.edges(data=True)
    }


def test_the_reduced_core_graph_has_the_billing_ranks(conn):
    g = core_graph.core_graph(conn)
    assert _positions(g) == {
        (F1, A2): 1,
        (F1, A1): 2,
        (F1, A3): 3,
        (F2, A3): 1,
        (F2, A4): 2,
        (F2, A5): 3,
        (F2, A6): 4,
        (F2, A7): 5,
        (F8, A11): 1,
        (F8, A12): 2,
    }
    # F8 and its cast are a piece apart from the rest.
    assert sorted(len(c) for c in nx.connected_components(g)) == [
        3,
        9,
    ]


def test_the_full_core_graph_positions_by_statement_order(conn):
    # Positions count every cast statement, so F2's gaps at 3 and 4 are the
    # credits dropped as not human and unlabelled.
    g = core_graph.core_graph(conn, reduced=False)
    assert _positions(g) == {
        (F1, A1): 1,
        (F1, A2): 2,
        (F1, A3): 3,
        (F2, A3): 1,
        (F2, A4): 2,
        (F2, A5): 5,
        (F2, A6): 6,
        (F2, A7): 7,
        (F2, A8): 8,
        (F3, A4): 1,
        (F3, A9): 2,
        (F4, A9): 1,
        (F8, A11): 1,
        (F8, A12): 2,
    }


def test_the_core_graph_nodes_carry_titles_names_and_years(conn):
    g = core_graph.core_graph(conn)
    assert g.nodes[WorkNode(F1)]["title"] == "Alpha"
    assert g.nodes[WorkNode(F1)]["year"] == 1998
    assert g.nodes[PersonNode(A1)]["name"] == "Actor One"


# Stage 4's incidence matrix: people by films, from every film's credits, with
# the core marked by index.


def test_stage4_loads_the_reduced_core(conn):
    g = stage4.load(conn, reduced=True)
    assert g.films == [F1, F2, F8, F9]
    assert g.people == [A1, A2, A3, A4, A5, A6, A7, A11, A12]
    assert g.cast == {
        F1: [A2, A1, A3],
        F2: [A3, A4, A5, A6, A7],
        F8: [A11, A12],
        F9: [A2],
    }
    assert g.incidence.sum() == 11
    assert list(g.core_films) == [0, 1, 2, 3]
    assert list(g.core_actors) == list(range(9))


def test_stage4_loads_the_full_graph_with_its_core(conn):
    g = stage4.load(conn)
    assert g.films == [F1, F2, F3, F4, F5, F8, F9]
    assert g.people == [A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12]
    assert g.incidence.sum() == 17
    # Every film but F5, and every person, A10 being core by an honorary award.
    assert [g.films[i] for i in g.core_films] == [F1, F2, F3, F4, F8, F9]
    assert [g.people[i] for i in g.core_actors] == g.people


def test_stage4_incidence_marks_each_credit(conn):
    g = stage4.load(conn, reduced=True)
    dense = g.incidence.toarray()
    expected = np.zeros((9, 4), dtype=np.int64)
    for film, people in g.cast.items():
        for person in people:
            expected[g.people.index(person), g.films.index(film)] = 1
    assert (dense == expected).all()
    assert dense[g.people.index(A2)].tolist() == [1, 0, 0, 1]


# artist-graph's weight matrices on the reduced core graph. Rows and columns
# are the works, then the persons, each sorted by ID.

NODES = [WorkNode(w) for w in (F1, F2, F8)] + [
    PersonNode(p) for p in (A1, A2, A3, A4, A5, A6, A7, A11, A12)
]


def _dense(w):
    assert list(w.nodes) == NODES
    return w.matrix.toarray()


def _expected(scores):
    m = np.zeros((len(NODES), len(NODES)))
    index = {n: i for i, n in enumerate(NODES)}
    for (a, b), s in scores.items():
        m[index[a], index[b]] = s
    return m


def _uniform_scores(g):
    return {(a, b): 1.0 for a in g for b in g[a]}


def test_the_uniform_weight_matrix_scores_every_neighbour_1(conn):
    g = core_graph.core_graph(conn)
    w = weighting.weight_matrix(g, persons=weighting.uniform, works=weighting.uniform)
    assert (_dense(w) == _expected(_uniform_scores(g))).all()


def test_the_billing_weight_matrix_decays_by_position(conn):
    # A work scores its cast exp(-0.77 (position - 1)); persons stay uniform.
    g = core_graph.core_graph(conn)
    w = weighting.weight_matrix(
        g, persons=weighting.uniform, works=weighting.billing(exponent=MURDOCK)
    )
    scores = _uniform_scores(g)
    billing = {
        (F1, A2): 1,
        (F1, A1): 2,
        (F1, A3): 3,
        (F2, A3): 1,
        (F2, A4): 2,
        (F2, A5): 3,
        (F2, A6): 4,
        (F2, A7): 5,
        (F8, A11): 1,
        (F8, A12): 2,
    }
    for (work, person), position in billing.items():
        scores[WorkNode(work), PersonNode(person)] = math.exp(MURDOCK * (position - 1))
    assert _dense(w) == pytest.approx(_expected(scores), abs=1e-15)
    # Normalised, F1's row is the normalised exponential decay over 3.
    row = _dense(w)[0]
    expected = weighting.normalized_exponential_decay(3, MURDOCK)
    f1 = [NODES.index(PersonNode(p)) for p in (A2, A1, A3)]
    assert row[f1] / row.sum() == pytest.approx(expected)
