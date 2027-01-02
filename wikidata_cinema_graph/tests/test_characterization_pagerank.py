"""Stage 4's PageRank agrees with artist-graph's and with networkx's.

Stage 4 computes PageRank with artist-graph, from its own rules. These tests
check that each of its variants computes the same ranks as artist-graph's
PageRank under rules written here independently, and that both agree with the
reference: networkx's PageRank on a directed graph carrying the weights, frozen.

The graph is the largest component of the demo database's reduced core graph:
F1 and F2 and their casts, A1 to A7. Stage 4 is given the same cast, in billing
order, so that only the computation is compared, not how the graph is loaded.
"""

import networkx as nx
import pytest
from art_graph.graph import pagerank as ag_pagerank
from art_graph.graph import weighting
from art_graph.graph.node_types import PersonNode, WorkNode

from .. import core_graph, stage4
from .synthetic_world import A1, A2, A3, A4, A5, A6, A7, F1, F2

pytestmark = pytest.mark.characterization

MURDOCK = -0.77
DAMPING = 0.85
# How closely the three computations must agree. Each converges to an L1
# change below 1e-12, so they can differ by about that much.
AGREEMENT = 1e-10


def _position(g, work, person):
    return g.edges[work, person]["jobs"][0]["position"]


@pytest.fixture(scope="module")
def graph(demo_conn):
    g = core_graph.core_graph(demo_conn)
    return g.subgraph(max(nx.connected_components(g), key=len)).copy()


@pytest.fixture(scope="module")
def cast(graph):
    """Each film's people in billing order, as stage 4 takes them."""
    return {
        work.id: [
            p.id for p in sorted(graph[work], key=lambda p: _position(graph, work, p))
        ]
        for work in graph
        if not work.is_person
    }


def test_the_largest_component_is_f1_f2_and_their_casts(graph):
    assert {n.id for n in graph} == {F1, F2, A1, A2, A3, A4, A5, A6, A7}


def _share_of_work(g, person, work):
    # Stage 4 weights a film's edges by normalized exponential decay, in both
    # directions, so the surfer at a person steps to a film in proportion to
    # the person's share of that film's decay.
    shares = weighting.normalized_exponential_decay(len(g[work]), MURDOCK)
    return float(shares[_position(g, work, person) - 1])


WEIGHTINGS = {
    "uniform": {"persons": weighting.uniform, "works": weighting.uniform},
    "billing": {
        "persons": weighting.by_edge(_share_of_work),
        "works": weighting.billing(exponent=MURDOCK),
    },
    # Outward rules: a film's cast by billing, a person's films uniformly.
    "outward": {
        "persons": weighting.uniform,
        "works": weighting.billing(exponent=MURDOCK),
    },
}
VARIANTS = sorted(WEIGHTINGS)


def _reference(w):
    """networkx's PageRank on a DiGraph carrying the weight matrix's weights."""
    d = nx.DiGraph()
    d.add_nodes_from(w.nodes)
    rows, cols = w.matrix.nonzero()
    for i, j in zip(rows, cols):
        d.add_edge(w.nodes[i], w.nodes[j], weight=float(w.matrix[i, j]))
    # networkx stops when the L1 change is below the number of nodes times tol.
    return nx.pagerank(
        d, alpha=DAMPING, tol=1e-12 / len(w.nodes), max_iter=100_000, weight="weight"
    )


def _stage4(cast, variant):
    rules = {
        "uniform": stage4.UNIFORM,
        "billing": stage4.BILLING,
        "outward": stage4.OUTWARD,
    }[variant]
    result = stage4.pagerank(cast, rules=rules)
    kinds = {"film": WorkNode, "actor": PersonNode}
    return {kinds[kind](qid): score for (kind, qid), score in result.scores.items()}


@pytest.mark.parametrize("variant", VARIANTS)
def test_artist_graph_pagerank_agrees_with_networkx(graph, variant):
    w = weighting.weight_matrix(graph, **WEIGHTINGS[variant])
    ranks = ag_pagerank.pagerank(w, damping=DAMPING).ranks
    assert ranks == pytest.approx(_reference(w), abs=AGREEMENT)


@pytest.mark.parametrize("variant", VARIANTS)
def test_stage4_pagerank_agrees_with_networkx(graph, cast, variant):
    w = weighting.weight_matrix(graph, **WEIGHTINGS[variant])
    assert _stage4(cast, variant) == pytest.approx(_reference(w), abs=AGREEMENT)


def test_billing_changes_the_ranks(graph, cast):
    # Otherwise the weighted agreement would prove nothing about the weights.
    uniform, billing = _stage4(cast, "uniform"), _stage4(cast, "billing")
    assert max(abs(uniform[n] - billing[n]) for n in uniform) > 1e-3


def test_outward_rules_change_the_ranks_from_billing(graph, cast):
    # A1 to A3 are billed in both films, at different places in casts of
    # different sizes, so stepping to films uniformly moves their ranks.
    billing, outward = _stage4(cast, "billing"), _stage4(cast, "outward")
    assert max(abs(billing[n] - outward[n]) for n in billing) > 1e-4
