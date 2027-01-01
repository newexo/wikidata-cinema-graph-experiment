"""The core as an artist-graph professional graph. See README.md.

Read-only on the stage 3 database. Films and actors are artist-graph's
``WorkNode`` and ``PersonNode``, keyed by QID, built from artist-graph's
records, so the core works with the same code as a graph built from TMDb.
"""

import re
import sqlite3

import networkx as nx
from art_graph.cinema import ACTING, FILM
from art_graph.graph.grapher import add_credit
from art_graph.records import Credit, Job, Person, Work

# Each film's people, once each, with their position counted from 1: billing
# rank in the reduced core, and the first statement position in the full core.
_CREDITS = {
    True: """SELECT work, person, min(rank) FROM reduced_credits
             GROUP BY work, person ORDER BY work, min(rank)""",
    False: """SELECT c.work, c.person, min(c.position) + 1 FROM credits c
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

    Each credit is Wikidata's cast member (P161) as artist-graph's acting job,
    at its position, which artist-graph's ``billing`` rule reads. Persons are
    named and films titled by their labels, and films dated by the earliest of
    their dates, or None. A film or person with no label is left out, with its
    credits: artist-graph's records require a name.
    """
    g = nx.Graph()
    labels: dict[str, str | None] = {}
    years: dict[str, int | None] = {}
    for work, person, position in conn.execute(_CREDITS[reduced]).fetchall():
        for qid in (work, person):
            if qid not in labels:
                labels[qid] = _label(conn, qid)
        title, name = labels[work], labels[person]
        if title is None or name is None:
            continue
        if work not in years:
            years[work] = _year(conn, work)
        add_credit(
            g,
            Credit(
                person=Person(id=person, name=name),
                work=Work(id=work, title=title, kind=FILM, year=years[work]),
                jobs=(Job(name=ACTING, position=position),),
            ),
        )
    return g
