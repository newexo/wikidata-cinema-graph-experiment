"""Stage 4: measurements on the credit graph and its core. See README.md.

Read-only on the stage 3 database. Everything here is exact: puzzle counts are
counted, not sampled, and PageRank iterates until it has converged.
"""

import functools
import sqlite3
from dataclasses import dataclass

import networkx as nx
import numpy as np
import scipy.sparse as sp
from art_graph.cinema import ACTING
from art_graph.graph import pagerank as ag_pagerank
from art_graph.graph import weighting
from art_graph.graph.node_types import PersonNode, ProfessionalNode, WorkNode

from .familiarity import auc as _auc

BLOCK = 500


@dataclass(frozen=True)
class Graph:
    films: list[str]
    people: list[str]
    # Each film's people in billing order, each kept at their first credit.
    cast: dict[str, list[str]]
    # people x films, 1 where a person is credited in a film.
    incidence: sp.csr_matrix
    # Indices into films and people.
    core_films: np.ndarray
    core_actors: np.ndarray


_TABLES = {
    # credits in billing order, core films, core actors
    False: (
        "SELECT work, person FROM credits ORDER BY work, position",
        "SELECT work FROM core_films",
        "SELECT person FROM core_actors",
    ),
    True: (
        "SELECT work, person FROM reduced_credits ORDER BY work, rank",
        "SELECT work FROM reduced_films",
        "SELECT person FROM reduced_actors",
    ),
}


def load(conn: sqlite3.Connection, *, reduced: bool = False) -> Graph:
    """The credit graph and its core, or with reduced, the reduced core alone.

    The reduced core's graph is its top-billed credits, in billing rank order,
    and the whole of it is the core.
    """
    credits, core_films_sql, core_actors_sql = _TABLES[reduced]
    ordered: dict[str, dict[str, None]] = {}
    for work, person in conn.execute(credits):
        ordered.setdefault(work, {}).setdefault(person, None)
    cast = {work: list(people) for work, people in ordered.items()}
    films = sorted(cast)
    people = sorted({p for ps in cast.values() for p in ps})
    fi = {w: i for i, w in enumerate(films)}
    pi = {p: i for i, p in enumerate(people)}
    rows = [pi[p] for w in films for p in cast[w]]
    cols = [fi[w] for w in films for _ in cast[w]]
    incidence = sp.csr_matrix(
        (np.ones(len(rows), np.int64), (rows, cols)), shape=(len(people), len(films))
    )
    core_films = sorted(fi[w] for (w,) in conn.execute(core_films_sql) if w in fi)
    core_actors = sorted(pi[p] for (p,) in conn.execute(core_actors_sql) if p in pi)
    return Graph(
        films,
        people,
        cast,
        incidence,
        np.array(core_films, dtype=np.int64),
        np.array(core_actors, dtype=np.int64),
    )


@dataclass(frozen=True)
class Sizes:
    films: int
    actors: int
    credits: int
    core_films: int
    core_actors: int


def sizes(g: Graph) -> Sizes:
    return Sizes(
        len(g.films),
        len(g.people),
        g.incidence.nnz,
        len(g.core_films),
        len(g.core_actors),
    )


@dataclass(frozen=True)
class Puzzles:
    one_move: int
    two_moves: int
    # Two-move puzzles that only one middle actor or film connects.
    single_solution: int


def _binary(m: sp.spmatrix) -> sp.csr_matrix:
    m = sp.csr_matrix(m, copy=True)
    m.data[:] = 1
    return m


def _puzzles(reach: sp.csr_matrix, endpoints: np.ndarray) -> Puzzles:
    """Count puzzles between endpoints.

    reach has a row per endpoint and a column per node, 1 where the endpoint is
    one move from the node; endpoints gives each row's column. A pair already
    one move apart is not a two-move puzzle.
    """
    near = reach[:, endpoints].tocsr()
    near = (near - sp.diags(near.diagonal(), dtype=near.dtype)).tocsr()
    near.eliminate_zeros()
    two = single = 0
    across = reach.T.tocsr()
    for s in range(0, reach.shape[0], BLOCK):
        paths = (reach[s : s + BLOCK] @ across).tocsr()  # middles per pair
        paths = (paths - paths.multiply(near[s : s + BLOCK])).tocsr()
        paths.eliminate_zeros()
        row = np.repeat(np.arange(paths.shape[0]), np.diff(paths.indptr)) + s
        later = paths.indices > row
        two += int(later.sum())
        single += int((paths.data[later] == 1).sum())
    return Puzzles(near.nnz // 2, two, single)


def actor_puzzles_in_core(g: Graph) -> Puzzles:
    """Core actors as endpoints, moving only through core films."""
    inner = g.incidence[g.core_actors][:, g.core_films]
    return _puzzles(_binary(inner @ inner.T), np.arange(len(g.core_actors)))


def _costars(g: Graph) -> sp.csr_matrix:
    """Core actors x all people, 1 where they share any film (or are the same)."""
    return _binary(g.incidence[g.core_actors] @ g.incidence.T)


def actor_puzzles(g: Graph) -> Puzzles:
    """Core actors as endpoints, moving through any film and any actor."""
    return _puzzles(_costars(g), g.core_actors)


def film_puzzles(g: Graph) -> Puzzles:
    """Core films as endpoints, moving through any actor and any film."""
    films = g.incidence.T.tocsr()
    return _puzzles(_binary(films[g.core_films] @ g.incidence), g.core_films)


@dataclass(frozen=True)
class Dominance:
    # Of all pairs of core actors sharing a middle actor, the share carried by
    # the top k middle actors.
    shares: dict[int, float]
    # The middle actors with the most core co-stars, and how many.
    leaders: list[tuple[str, int]]


def dominance(g: Graph, tops=(10, 100, 1000), leaders: int = 15) -> Dominance:
    # Core co-stars of each person, counting a core actor as their own co-star,
    # as the published measurements did.
    costars = np.asarray(_costars(g).sum(axis=0)).ravel()
    through = costars * (costars - 1) / 2
    order = np.argsort(-through, kind="stable")
    total = through.sum()
    return Dominance(
        {k: float(through[order[:k]].sum() / total) if total else 0.0 for k in tops},
        [(g.people[i], int(costars[i])) for i in order[:leaders]],
    )


@dataclass(frozen=True)
class PageRank:
    # Keyed by ("film", qid) or ("actor", qid), for the largest component only.
    scores: dict[tuple[str, str], float]
    nodes: int
    components: int
    largest: int
    iterations: int
    change: float


def _graph(cast: dict[str, list[str]]) -> nx.Graph:
    """The film-actor graph, each credit an acting job at its place in the cast."""
    g = nx.Graph()
    for film, people in cast.items():
        for position, person in enumerate(people, 1):
            g.add_edge(
                PersonNode(person),
                WorkNode(film),
                jobs=[{"name": ACTING, "position": position, "characters": []}],
            )
    return g


@functools.cache
def _shares(n: int) -> tuple[float, ...]:
    return tuple(weighting.normalized_exponential_decay(n).tolist())


def _share_of_billing(
    g: nx.Graph, person: ProfessionalNode, work: ProfessionalNode
) -> float:
    """The person's share of the work's billing: the Murdock decay at their
    position, normalized over the work's cast."""
    position = g.edges[work, person]["jobs"][0]["position"]
    return _shares(len(g[work]))[position - 1]


Rules = dict[str, weighting.Rule]

# The billing model cinema_game has used since 2020: each credit weighted by the
# actor's share of the film's billing, in both directions. From a film, billing()
# gives the same steps as those shares.
BILLING: Rules = {
    "persons": weighting.by_edge(_share_of_billing),
    "works": weighting.billing(),
}
UNIFORM: Rules = {"persons": weighting.uniform, "works": weighting.uniform}
# Outward rules, artist-graph's example: a film steps to its cast by billing, a
# person to each of their films equally.
OUTWARD: Rules = {"persons": weighting.uniform, "works": weighting.billing()}

_KIND = {True: "actor", False: "film"}


def pagerank(
    cast: dict[str, list[str]],
    rules: Rules = UNIFORM,
    max_iterations: int = ag_pagerank.MAX_ITERATIONS,
) -> PageRank:
    """PageRank of the film-actor graph's largest connected component, by
    artist-graph.

    ``rules`` are the persons' and the works' outward rules: ``UNIFORM``, where
    every credit is equally likely; ``BILLING``, as cinema_game has weighted
    billing since 2020; or ``OUTWARD``. artist-graph iterates until the
    total change is below its tolerance, and refuses to return scores that have
    not converged.
    """
    g = _graph(cast)
    pieces = list(nx.connected_components(g))
    largest = g.subgraph(max(pieces, key=len))
    w = weighting.weight_matrix(largest, **rules)
    result = ag_pagerank.pagerank(w, max_iterations=max_iterations)
    return PageRank(
        {(_KIND[n.is_person], n.id): score for n, score in result.ranks.items()},
        len(g),
        len(pieces),
        len(largest),
        result.iterations,
        result.change,
    )


def auc(
    scores: dict[tuple[str, str], float], kind: str, marks: dict[str, int]
) -> float:
    """Agreement of the scores with a marker's marks, one per qid.

    An item outside the largest component scores 0.
    """
    qids = sorted(marks)
    return _auc([scores.get((kind, q), 0.0) for q in qids], [marks[q] for q in qids])
