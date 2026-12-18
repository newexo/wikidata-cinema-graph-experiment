"""Stage 2: which works with a cast are films.

A film is a work that is an instance of film (Q11424) or of any class beneath
it, through any chain of "subclass of" (P279) links that stage 1 kept. The
class tree is walked with a recursive query, never held whole in memory, and
Wikidata's cycles end the walk rather than loop it.

A work is excluded if **any** of its classes is animated film (Q202866) or
beneath it, or is on the reviewed exclusion list or beneath a class on it.
Animated films are excluded because their casts are recorded as voice actors
(P725), which stage 1 does not read.

Stage 2 runs in seconds, so it rebuilds its tables from scratch every time.
"""

import csv
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import directories

FILM = "Q11424"
ANIMATED_FILM = "Q202866"

EXCLUSIONS = "film_class_exclusions.csv"

TABLES = {
    # excluded_by: the listed class this class is, or lies beneath; else NULL.
    "film_classes": "class TEXT PRIMARY KEY, animated INTEGER NOT NULL,"
    " excluded_by TEXT",
    "films": "work TEXT PRIMARY KEY",
    # class: the animated or listed class that excluded the work.
    "excluded_films": "work TEXT PRIMARY KEY, class TEXT NOT NULL,"
    " reason TEXT NOT NULL",
}

_BENEATH = """
    WITH RECURSIVE beneath(class) AS (
        SELECT ?
        UNION
        SELECT links.subject FROM links JOIN beneath
            ON links.target = beneath.class AND links.property = 'P279'
    )
    SELECT class FROM beneath"""

# Per film work: whether any class is animated, the first animated class, and
# the first listed class that excludes it.
_WORKS = """
    SELECT work_classes.work, MAX(film_classes.animated),
        MIN(CASE WHEN film_classes.animated THEN work_classes.class END),
        MIN(film_classes.excluded_by)
    FROM work_classes JOIN film_classes ON film_classes.class = work_classes.class
    GROUP BY work_classes.work"""


@dataclass(frozen=True)
class Summary:
    classes: int
    animated_classes: int
    listed_classes: int
    films: int
    animated: int
    listed: int


def load_exclusions(path: Path | str | None = None) -> dict[str, str]:
    """The reviewed exclusion list: class ID to the reason it is excluded."""
    if path is None:
        path = directories.package_data(EXCLUSIONS)
    with open(path, newline="") as f:
        return {row["qid"]: row["reason"] for row in csv.DictReader(f)}


def _beneath(conn: sqlite3.Connection, qid: str) -> set[str]:
    return {row[0] for row in conn.execute(_BENEATH, (qid,))}


def build(conn: sqlite3.Connection, exclusions: dict[str, str]) -> Summary:
    """Rebuild stage 2's tables from stage 1's, and count the result.

    A listed class that is not beneath film is refused before anything is
    written: it is a mistake in the list, and would silently exclude nothing.
    """
    film = _beneath(conn, FILM)
    stray = sorted(set(exclusions) - film)
    if stray:
        raise ValueError(f"not beneath film ({FILM}): {', '.join(stray)}")
    animated = _beneath(conn, ANIMATED_FILM)
    excluded_by: dict[str, str] = {}
    for listed in sorted(exclusions):
        for c in _beneath(conn, listed):
            excluded_by.setdefault(c, listed)

    with conn:
        for table, columns in TABLES.items():
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute(f"CREATE TABLE {table} ({columns})")
        conn.executemany(
            "INSERT INTO film_classes VALUES (?, ?, ?)",
            [(c, c in animated, excluded_by.get(c)) for c in sorted(film)],
        )
        kept, excluded = [], []
        for work, is_animated, animated_class, listed_class in conn.execute(_WORKS):
            if is_animated:
                excluded.append((work, animated_class, "animated"))
            elif listed_class is not None:
                excluded.append((work, listed_class, "listed"))
            else:
                kept.append((work,))
        conn.executemany("INSERT INTO films VALUES (?)", kept)
        conn.executemany("INSERT INTO excluded_films VALUES (?, ?, ?)", excluded)

    return Summary(
        classes=len(film),
        animated_classes=len(animated & film),
        listed_classes=len(excluded_by),
        films=len(kept),
        animated=sum(1 for e in excluded if e[2] == "animated"),
        listed=sum(1 for e in excluded if e[2] == "listed"),
    )
