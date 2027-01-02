"""Stage 4's measurements on the demo database, pinned.

Sizes, puzzles, dominance and AUC are derived by hand from the world in
``synthetic_world``, and the comments say how. PageRank scores cannot sensibly
be derived by hand: they were recorded from the code on 2027-01-01, and only
their structure (components, symmetries, totals) is derived. A failure in a
recorded value means the computation changed; decide whether it should have
before updating it.

The reduced graph is F1 (A2, A1, A3), F2 (A3 to A7), F8 (A11, A12) and F9 (A2).
The full graph adds F2's A8, F3 (A4, A9), F4 (A9) and F5 (A1, A10); every film
but F5 is core, and every person is a core actor.
"""

import pytest

from .. import stage4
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
    F8,
    F9,
)

pytestmark = pytest.mark.characterization

RULES = {False: stage4.UNIFORM, True: stage4.BILLING}


@pytest.fixture(scope="module")
def reduced(demo_conn):
    return stage4.load(demo_conn, reduced=True)


@pytest.fixture(scope="module")
def full(demo_conn):
    return stage4.load(demo_conn)


def test_sizes(reduced, full):
    assert stage4.sizes(reduced) == stage4.Sizes(4, 9, 11, 4, 9)
    # Seven films with a credited cast, of which all but F5 are core.
    assert stage4.sizes(full) == stage4.Sizes(7, 12, 17, 6, 12)


# Puzzles. One move: a pair sharing a film. Two moves: a pair not sharing one,
# with a co-star (or, for films, an actor's other film) in common.


def test_reduced_actor_puzzles(reduced):
    # One move: F1's 3 pairs, F2's 10 and F8's 1. Two moves: A1 or A2 with A4
    # to A7, only through A3.
    expected = stage4.Puzzles(14, 8, 8)
    assert stage4.actor_puzzles_in_core(reduced) == expected
    # Every film and actor is core, so moving outside the core changes nothing.
    assert stage4.actor_puzzles(reduced) == expected


def test_reduced_film_puzzles(reduced):
    # One move: F1 and F2 (A3), F1 and F9 (A2). Two moves: F2 and F9, through F1.
    assert stage4.film_puzzles(reduced) == stage4.Puzzles(2, 1, 1)


def test_full_actor_puzzles_inside_the_core(full):
    # One move, through core films: F1's 3 pairs, F2's 15, F3's A4 and A9, and
    # F8's 1. Two moves: A1 or A2 with A4 to A8 through A3 (10), and A9 with A3
    # and A5 to A8 through A4 (5). A10's only film, F5, is not core.
    assert stage4.actor_puzzles_in_core(full) == stage4.Puzzles(20, 15, 15)


def test_full_actor_puzzles_through_any_film(full):
    # F5 adds A1 and A10 as one move, and A10 with A2 and A3 through A1.
    assert stage4.actor_puzzles(full) == stage4.Puzzles(21, 17, 17)


def test_full_film_puzzles(full):
    # One move between core films: F1-F2, F1-F9, F2-F3, F3-F4 (F1-F5 is not
    # counted, as F5 is not core). Two moves: F1-F3 via F2, F2-F9 via F1, F2-F4
    # via F3.
    assert stage4.film_puzzles(full) == stage4.Puzzles(4, 3, 3)


# Dominance. Each person's core co-stars c, counting themselves, carry
# c (c - 1) / 2 pairs of core actors through them.


def test_reduced_dominance(reduced):
    # c: A3 7; A4 to A7 5; A1 and A2 3; A11 and A12 2. Pairs: 21, 10 each, 3
    # each, 1 each; 69 in all.
    d = stage4.dominance(reduced, tops=(1, 5, 10))
    assert d.shares == pytest.approx({1: 21 / 69, 5: 61 / 69, 10: 1.0})
    assert d.leaders == [
        (A3, 7),
        (A4, 5),
        (A5, 5),
        (A6, 5),
        (A7, 5),
        (A1, 3),
        (A2, 3),
        (A11, 2),
        (A12, 2),
    ]


def test_full_dominance(full):
    # c: A3 8; A4 7; A5 to A8 6; A1 4 (F1 and F5); A2 3; A9, A10, A11 and A12
    # 2. Pairs: 28, 21, 15 each, 6, 3, 1 each; 122 in all.
    d = stage4.dominance(full, tops=(1, 2, 6))
    assert d.shares == pytest.approx({1: 28 / 122, 2: 49 / 122, 6: 109 / 122})
    assert d.leaders == [
        (A3, 8),
        (A4, 7),
        (A5, 6),
        (A6, 6),
        (A7, 6),
        (A8, 6),
        (A1, 4),
        (A2, 3),
        (A9, 2),
        (A10, 2),
        (A11, 2),
        (A12, 2),
    ]


def test_dominance_by_default_reports_the_top_10_100_and_1000(full):
    # All but the two smallest carry 120 of the 122; beyond that, everyone.
    d = stage4.dominance(full)
    assert d.shares == pytest.approx({10: 120 / 122, 100: 1.0, 1000: 1.0})
    assert len(d.leaders) == 12


# PageRank. Structure derived; scores recorded.


def _core_cast(g):
    core = {g.films[i] for i in g.core_films}
    return {w: ps for w, ps in g.cast.items() if w in core}


def test_reduced_pagerank_is_of_the_largest_component(reduced):
    # 13 nodes in two pieces: F1, F2, F9 and A1 to A7 (10), and F8's (3).
    for weighted in (False, True):
        pr = stage4.pagerank(reduced.cast, rules=RULES[weighted])
        assert (pr.nodes, pr.components, pr.largest) == (13, 2, 10)
        assert sum(pr.scores.values()) == pytest.approx(1.0)


def test_full_pagerank_is_of_the_largest_component(full):
    # 19 nodes: all but F8's piece (16). The core leaves out F5 and A10 (17, 14).
    for cast, weighted, expected in (
        (full.cast, False, (19, 2, 16)),
        (_core_cast(full), False, (17, 2, 14)),
        (full.cast, True, (19, 2, 16)),
    ):
        pr = stage4.pagerank(cast, rules=RULES[weighted])
        assert (pr.nodes, pr.components, pr.largest) == expected
        assert sum(pr.scores.values()) == pytest.approx(1.0)


def test_unweighted_pagerank_ties_interchangeable_actors(reduced, full):
    # A4 to A7 in the reduced graph, and A5 to A8 in the full, each have one
    # film and the same co-stars.
    r = stage4.pagerank(reduced.cast).scores
    assert len({round(r["actor", a], 15) for a in (A4, A5, A6, A7)}) == 1
    f = stage4.pagerank(full.cast).scores
    assert len({round(f["actor", a], 15) for a in (A5, A6, A7, A8)}) == 1


def _keyed(scores):
    return {("film" if q.startswith("Q9001") else "actor", q): s for q, s in scores}


RECORDED = {
    "reduced uniform": {
        F1: 0.15878420739491803,
        F2: 0.26160190128331134,
        F9: 0.06339767510577127,
        A1: 0.05998885876184887,
        A2: 0.11387688260170988,
        A3: 0.10446118197996725,
        A4: 0.059472323218118364,
        A5: 0.059472323218118364,
        A6: 0.059472323218118364,
        A7: 0.059472323218118364,
    },
    "reduced billing": {
        F1: 0.13201056354690652,
        F2: 0.24469181739175822,
        F9: 0.10708140284533596,
        A1: 0.045973175299513586,
        A2: 0.1729140112028558,
        A3: 0.143456188379669,
        A4: 0.06783683048983508,
        A5: 0.039464143004938786,
        A6: 0.026327217916321373,
        A7: 0.020244649922865877,
    },
    "full uniform": {
        F1: 0.0922188630951192,
        F2: 0.18192738451124735,
        F3: 0.06681522669852503,
        F4: 0.039808806766993346,
        F5: 0.07079468070438369,
        F9: 0.0382999030883755,
        A1: 0.06559141717636793,
        A2: 0.06805859550212405,
        A3: 0.06127672401609825,
        A4: 0.06354451748602095,
        A5: 0.0351480461391206,
        A6: 0.0351480461391206,
        A7: 0.0351480461391206,
        A8: 0.0351480461391206,
        A9: 0.07160895709887191,
        A10: 0.03946273929939029,
    },
    "full core": {
        F1: 0.11149599863917145,
        F2: 0.2098630053331225,
        F3: 0.07657860781163915,
        F4: 0.04555752356765408,
        F9: 0.04492185306561558,
        A1: 0.04230481866202045,
        A2: 0.08048839376776319,
        A3: 0.07203541108418231,
        A4: 0.0729907864563637,
        A5: 0.040444878136447565,
        A6: 0.040444878136447565,
        A7: 0.040444878136447565,
        A8: 0.040444878136447565,
        A9: 0.08198408906667731,
    },
    "full billing": {
        F1: 0.07247275110442047,
        F2: 0.13568101604734492,
        F3: 0.07941852447834363,
        F4: 0.0647670525797655,
        F5: 0.075406226400834,
        F9: 0.06211929425393581,
        A1: 0.08991019588101828,
        A2: 0.0791804274004626,
        A3: 0.07979443588952184,
        A4: 0.08447636468810238,
        A5: 0.022783755198043397,
        A6: 0.015583428886480203,
        A7: 0.012249583708121261,
        A8: 0.010705969822814694,
        A9: 0.08579115279342472,
        A10: 0.02965982086736642,
    },
    "reduced outward": {
        F1: 0.20790189276051613,
        F2: 0.17232096136080752,
        F9: 0.10356092966267712,
        A1: 0.0637792915699792,
        A2: 0.2083786580295209,
        A3: 0.11794956532533665,
        A4: 0.05220963586899151,
        A5: 0.03222854767444529,
        A6: 0.022977042721291186,
        A7: 0.018693475026434783,
    },
    "full outward": {
        F1: 0.1321573439066315,
        F2: 0.12574412051937686,
        F3: 0.06324043536322177,
        F4: 0.03223410156153585,
        F5: 0.0949427016498928,
        F9: 0.04154616186398552,
        A1: 0.13150522026871808,
        A2: 0.07569685144477795,
        A3: 0.0816975610083743,
        A4: 0.07295607953340141,
        A5: 0.021801735727339018,
        A6: 0.015128741038208,
        A7: 0.012039057292368918,
        A8: 0.010608493341096635,
        A9: 0.053786121321271335,
        A10: 0.034915274159800155,
    },
}


@pytest.mark.parametrize("variant", sorted(RECORDED))
def test_pagerank_scores_as_recorded(reduced, full, variant):
    graph, weighting = variant.split()
    g = reduced if graph == "reduced" else full
    cast = _core_cast(g) if weighting == "core" else g.cast
    rules = {"billing": stage4.BILLING, "outward": stage4.OUTWARD}.get(
        weighting, stage4.UNIFORM
    )
    pr = stage4.pagerank(cast, rules=rules)
    expected = _keyed(RECORDED[variant].items())
    assert pr.scores == pytest.approx(expected, rel=1e-9)


# AUC against synthetic marks: A10 marked, A11 and A3 not; F1 marked, F8 not.
# An item outside the largest component scores 0.

ACTOR_MARKS = {A10: 1, A11: 0, A3: 0}
FILM_MARKS = {F1: 1, F8: 0}


def test_auc_where_the_marked_actor_is_outside_the_component(reduced, full):
    # A10 is not in the reduced graph, nor in the core's, so it ties A11 at 0
    # (a half) and loses to A3: 0.5 of 2.
    for cast in (reduced.cast, _core_cast(full)):
        scores = stage4.pagerank(cast).scores
        assert stage4.auc(scores, "actor", ACTOR_MARKS) == 0.25


def test_auc_where_the_marked_actor_is_inside_the_component(full):
    # In the full graph A10 beats A11 (outside, 0); it loses to A3, as recorded.
    for weighted in (False, True):
        scores = stage4.pagerank(full.cast, rules=RULES[weighted]).scores
        assert stage4.auc(scores, "actor", ACTOR_MARKS) == 0.5


def test_auc_of_films(reduced, full):
    # F1 is in every largest component; F8 is never in one.
    for cast in (reduced.cast, full.cast, _core_cast(full)):
        scores = stage4.pagerank(cast).scores
        assert stage4.auc(scores, "film", FILM_MARKS) == 1.0
