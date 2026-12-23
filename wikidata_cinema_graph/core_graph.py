"""The core as an artist-graph professional graph. See README.md.

Read-only on the stage 3 database. Films and actors are artist-graph's
``WorkNode`` and ``PersonNode``, keyed by QID, so the core works with the same
code as a graph built from TMDb.
"""

import re
import sqlite3

import networkx as nx
from art_graph.cinegraph.grapher import add_arc
from art_graph.cinegraph.node_types import PersonNode, WorkNode

# Wikidata's cast member property, P161.
JOB = "cast member"

# Each film's people, once each, with their order: billing rank in the reduced
# core, and the first statement position in the full core.
_CREDITS = {
    True: """SELECT work, person, min(rank) FROM reduced_credits
             GROUP BY work, person ORDER BY work, min(rank)""",
    False: """SELECT c.work, c.person, min(c.position) FROM credits c
              JOIN core_films f ON f.work = c.work
              GROUP BY c.work, c.person ORDER BY c.work, min(c.position)""",
}
_YEAR = re.compile(r"^([+-]\d+)-")


def _label(conn: sqlite3.Connection, qid: str) -> str | None:
    row = conn.execute("SELECT label FROM names WHERE qid = ?", (qid,)).fetchone()
    return row[0] if row and row[0] else None


def _year(conn: sqlite3.Connection, work: str) -> int | None:
    rows = conn.execute("SELECT time FROM work_dates WHERE work = ?", (work,))
    years = [int(m.group(1)) for (time,) in rows if (m := _YEAR.match(time))]
    return min(years) if years else None


def core_graph(conn: sqlite3.Connection, *, reduced: bool = True) -> nx.Graph:
    """The reduced core, or with reduced=False the full core, as a graph.

    Every node has a ``name``, its label or None, and every film a ``year``,
    the earliest of its dates or None. Every edge has the job ``cast member``
    and an ``order``, which artist-graph's ``weight_by_edge_order`` reads.
    """
    g = nx.Graph()
    for work, person, order in conn.execute(_CREDITS[reduced]):
        add_arc(g, work, person, JOB)
        g.edges[WorkNode(work), PersonNode(person)]["order"] = order
    for node in g:
        g.nodes[node]["name"] = _label(conn, node.id)
        if not node.is_person:
            g.nodes[node]["year"] = _year(conn, node.id)
    return g
