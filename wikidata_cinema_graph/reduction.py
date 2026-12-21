"""Stage 3, part 2: reduce the core to English-language films and top billing.

- **Reduced films** are the core films whose original languages (P364) include
  English. The others are recorded in ``reduction_dropped_films``, as "not
  English", or as "no language" when the film states none.
- **Reduced credits** are the first ``top_billed`` credits of each reduced
  film, by billing rank: credits with a numeric cast ordinal (P1545) first, in
  ordinal order, then the rest in statement order. The others are recorded in
  ``reduction_dropped_credits``. Wikidata's statement order is close to
  billing, but it is not promised to be billing.
- **Reduced actors** are the people in the reduced credits. A core actor by an
  honorary award alone is not kept.

The core's own tables are left as they are. This part rebuilds its tables from
scratch every time, like the rest of stage 3.
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass

ENGLISH = "Q1860"
TOP_BILLED = 5

TABLES = {
    "reduced_films": "work TEXT PRIMARY KEY",
    "reduced_credits": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " person TEXT NOT NULL, rank INTEGER NOT NULL, PRIMARY KEY (work, position)",
    "reduced_actors": "person TEXT PRIMARY KEY",
    # Each dropped film says why: it is not English, or states no language.
    "reduction_dropped_films": "work TEXT PRIMARY KEY, reason TEXT NOT NULL",
    "reduction_dropped_credits": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " person TEXT NOT NULL, rank INTEGER NOT NULL, reason TEXT NOT NULL,"
    " PRIMARY KEY (work, position)",
}

_FILMS = """
    SELECT f.work,
        COALESCE(MAX(l.language = :english), -1) AS english
    FROM core_films f LEFT JOIN work_languages l ON l.work = f.work
    GROUP BY f.work"""

_CREDITS = """
    SELECT k.work, k.position, k.person, c.ordinal FROM credits k
    JOIN reduced_films USING (work)
    JOIN cast_members c ON c.work = k.work AND c.position = k.position"""


@dataclass(frozen=True)
class Summary:
    top_billed: int
    films: int
    not_english: int
    no_language: int
    credits: int
    beyond_top_billed: int
    actors: int
    core_actors_dropped: int


def _billing_key(position: int, ordinal: str | None) -> tuple[int, int, int]:
    if ordinal is not None and ordinal.isdigit():
        return (0, int(ordinal), position)
    return (1, 0, position)


def _count(conn: sqlite3.Connection, sql: str) -> int:
    return conn.execute(sql).fetchone()[0]


def build(conn: sqlite3.Connection, *, top_billed: int = TOP_BILLED) -> Summary:
    """Rebuild the reduced core from stage 3's core tables, and count it."""
    if top_billed < 1:
        raise ValueError(f"top_billed must be at least 1, not {top_billed}")
    with conn:
        for table, columns in TABLES.items():
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute(f"CREATE TABLE {table} ({columns})")
        for work, english in conn.execute(_FILMS, {"english": ENGLISH}).fetchall():
            if english == 1:
                conn.execute("INSERT INTO reduced_films VALUES (?)", (work,))
            else:
                reason = "no language" if english == -1 else "not English"
                conn.execute(
                    "INSERT INTO reduction_dropped_films VALUES (?, ?)", (work, reason)
                )

        casts: dict[str, list[tuple[int, str, str | None]]] = defaultdict(list)
        for work, position, person, ordinal in conn.execute(_CREDITS):
            casts[work].append((position, person, ordinal))
        beyond = f"beyond top {top_billed}"
        for work, cast in casts.items():
            cast.sort(key=lambda c: _billing_key(c[0], c[2]))
            for rank, (position, person, _) in enumerate(cast, start=1):
                if rank <= top_billed:
                    conn.execute(
                        "INSERT INTO reduced_credits VALUES (?, ?, ?, ?)",
                        (work, position, person, rank),
                    )
                else:
                    conn.execute(
                        "INSERT INTO reduction_dropped_credits VALUES (?, ?, ?, ?, ?)",
                        (work, position, person, rank, beyond),
                    )
        conn.execute(
            "INSERT INTO reduced_actors SELECT DISTINCT person FROM reduced_credits"
        )

    return Summary(
        top_billed=top_billed,
        films=_count(conn, "SELECT count(*) FROM reduced_films"),
        not_english=_count(
            conn,
            "SELECT count(*) FROM reduction_dropped_films WHERE reason = 'not English'",
        ),
        no_language=_count(
            conn,
            "SELECT count(*) FROM reduction_dropped_films WHERE reason = 'no language'",
        ),
        credits=_count(conn, "SELECT count(*) FROM reduced_credits"),
        beyond_top_billed=_count(
            conn, "SELECT count(*) FROM reduction_dropped_credits"
        ),
        actors=_count(conn, "SELECT count(*) FROM reduced_actors"),
        core_actors_dropped=_count(
            conn,
            "SELECT count(*) FROM core_actors"
            " WHERE person NOT IN (SELECT person FROM reduced_actors)",
        ),
    )
