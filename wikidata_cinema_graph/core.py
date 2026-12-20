"""Stage 3, part 1: the core films and core actors.

The core award categories are a reviewed list of categories of three award
families: the Academy Awards, the BAFTA Film Awards and the Golden Globes. Each
listed category is linked to its family in Wikidata by "instance of", "part
of" or "subclass of", and is either competitive or honorary.

- **Credits** are stage 2's films' cast members, kept only if the person is a
  human with a label. The others are recorded in ``dropped_credits`` with the
  reason.
- **Core films** are films that won or were nominated in a core category,
  whether the statement is on the film or names it as "for work" on a person,
  and that have a credited cast. A film with no cast cannot be part of any
  path, so it is dropped and counted.
- **Core actors** are the credited casts of core films, and the recipients of
  an honorary core award who are credited in some film. A competitive winner
  or nominee is a core actor only through the cast of a core film.

Stage 3 runs in seconds, so it rebuilds its tables from scratch every time.
"""

import csv
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import directories

FAMILIES = {
    "Q19020": "Academy Awards",
    "Q732997": "BAFTA Film Awards",
    "Q1011547": "Golden Globes",
}

KINDS = ("competitive", "honorary")

CATEGORIES = "core_award_categories.csv"

TABLES = {
    "core_categories": "category TEXT PRIMARY KEY, family TEXT NOT NULL,"
    " kind TEXT NOT NULL",
    "credits": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " person TEXT NOT NULL, PRIMARY KEY (work, position)",
    "dropped_credits": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " person TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY (work, position)",
    # on_film and for_work: whether a core statement on the film, or naming it
    # as "for work", put it in the core.
    "core_films": "work TEXT PRIMARY KEY, on_film INTEGER NOT NULL,"
    " for_work INTEGER NOT NULL",
    # via: "cast" for a core film's cast member, else "honorary".
    "core_actors": "person TEXT PRIMARY KEY, via TEXT NOT NULL",
}

INDEXES = {
    "credits_person": "credits (person)",
}

_FAMILY_LINKS = """
    SELECT target FROM links
    WHERE subject = ? AND property IN ('P31', 'P361', 'P279')"""

_CREDITS = """
    INSERT INTO credits
    SELECT c.work, c.position, c.person FROM cast_members c
    JOIN films f ON f.work = c.work
    JOIN humans h ON h.qid = c.person
    JOIN names n ON n.qid = c.person
    WHERE n.label IS NOT NULL"""

_DROPPED = """
    INSERT INTO dropped_credits
    SELECT c.work, c.position, c.person,
        CASE WHEN h.qid IS NULL THEN 'not human' ELSE 'no label' END
    FROM cast_members c
    JOIN films f ON f.work = c.work
    LEFT JOIN humans h ON h.qid = c.person
    LEFT JOIN credits k ON k.work = c.work AND k.position = c.position
    WHERE k.work IS NULL"""

# Films named in a core category, by a statement on the film or as "for work".
_NAMED = """
    SELECT work, MAX(on_film) AS on_film, MAX(for_work) AS for_work FROM (
        SELECT a.subject AS work, 1 AS on_film, 0 AS for_work
        FROM award_statements a JOIN core_categories c ON c.category = a.award
        UNION ALL
        SELECT a.for_work, 0, 1
        FROM award_statements a JOIN core_categories c ON c.category = a.award
    ) JOIN films USING (work)
    GROUP BY work"""

_CORE_FILMS = f"""
    INSERT INTO core_films
    SELECT work, on_film, for_work FROM ({_NAMED})
    WHERE work IN (SELECT work FROM credits)"""

_DROPPED_WITHOUT_CAST = f"""
    SELECT count(*) FROM ({_NAMED})
    WHERE work NOT IN (SELECT work FROM credits)"""

_CORE_ACTORS = """
    INSERT INTO core_actors
    SELECT DISTINCT k.person, 'cast' FROM credits k JOIN core_films USING (work)"""

_HONORARY_ACTORS = """
    INSERT OR IGNORE INTO core_actors
    SELECT DISTINCT a.subject, 'honorary' FROM award_statements a
    JOIN core_categories c ON c.category = a.award AND c.kind = 'honorary'
    WHERE a.subject IN (SELECT person FROM credits)"""


@dataclass(frozen=True)
class Summary:
    categories: int
    honorary_categories: int
    credits: int
    not_human: int
    no_label: int
    core_films: int
    dropped_without_cast: int
    core_actors: int
    honorary_actors: int


def load_categories(path: Path | str | None = None) -> dict[str, tuple[str, str]]:
    """The reviewed category list: category ID to its family and kind."""
    if path is None:
        path = directories.package_data(CATEGORIES)
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        if row["kind"] not in KINDS:
            raise ValueError(f"{row['qid']}: unknown kind {row['kind']!r}")
    return {row["qid"]: (row["family"], row["kind"]) for row in rows}


def _check(conn: sqlite3.Connection, categories: dict[str, tuple[str, str]]) -> None:
    outside = sorted({family for family, _ in categories.values()} - set(FAMILIES))
    if outside:
        raise ValueError(f"not a core award family: {', '.join(outside)}")
    stray = sorted(
        qid
        for qid, (family, _) in categories.items()
        if family not in {t for (t,) in conn.execute(_FAMILY_LINKS, (qid,))}
    )
    if stray:
        raise ValueError(f"not linked to their listed family: {', '.join(stray)}")


def _count(conn: sqlite3.Connection, sql: str) -> int:
    return conn.execute(sql).fetchone()[0]


def build(conn: sqlite3.Connection, categories: dict[str, tuple[str, str]]) -> Summary:
    """Rebuild the core's tables from stage 1's and stage 2's, and count them.

    A listed category that is not linked to its family, or a family outside the
    three, is refused before anything is written: it is a mistake in the list.
    """
    _check(conn, categories)
    with conn:
        for table, columns in TABLES.items():
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute(f"CREATE TABLE {table} ({columns})")
        for name, target in INDEXES.items():
            conn.execute(f"CREATE INDEX {name} ON {target}")
        conn.executemany(
            "INSERT INTO core_categories VALUES (?, ?, ?)",
            [(q, family, kind) for q, (family, kind) in sorted(categories.items())],
        )
        conn.execute(_CREDITS)
        conn.execute(_DROPPED)
        conn.execute(_CORE_FILMS)
        conn.execute(_CORE_ACTORS)
        conn.execute(_HONORARY_ACTORS)

    honorary = [kind for _, kind in categories.values()].count("honorary")
    return Summary(
        categories=len(categories),
        honorary_categories=honorary,
        credits=_count(conn, "SELECT count(*) FROM credits"),
        not_human=_count(
            conn, "SELECT count(*) FROM dropped_credits WHERE reason = 'not human'"
        ),
        no_label=_count(
            conn, "SELECT count(*) FROM dropped_credits WHERE reason = 'no label'"
        ),
        core_films=_count(conn, "SELECT count(*) FROM core_films"),
        dropped_without_cast=_count(conn, _DROPPED_WITHOUT_CAST),
        core_actors=_count(conn, "SELECT count(*) FROM core_actors"),
        honorary_actors=_count(
            conn, "SELECT count(*) FROM core_actors WHERE via = 'honorary'"
        ),
    )
