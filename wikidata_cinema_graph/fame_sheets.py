"""Seeded marking sheets for choosing a measure of fame. See README.md.

A sample of core actors and core films is drawn with a seeded generator, so
the same database and seed always give the same sheets. A sheet shows only
what a marker reads, a name or a title and year, and its key maps each row's
number back to the Wikidata item.
"""

import csv
import random
import sqlite3
from dataclasses import dataclass
from pathlib import Path

# The sheets of 2026-12-19 were drawn with these.
SEED = 20261219
ACTORS = 200
FILMS = 100

NO_LABEL = "(no label)"
FILES = ("actors-sheet.csv", "films-sheet.csv", "actors-key.csv", "films-key.csv")


class TooFew(Exception):
    """The core holds fewer actors or films than the sample asks for."""


@dataclass(frozen=True)
class Sample:
    actors: list[str]
    films: list[str]


def _sorted(conn: sqlite3.Connection, sql: str) -> list[str]:
    return sorted(q for (q,) in conn.execute(sql))


def draw(
    conn: sqlite3.Connection, seed: int = SEED, actors: int = ACTORS, films: int = FILMS
) -> Sample:
    """Draw actors, then films, without repeats, from the core sorted by QID."""
    core_actors = _sorted(conn, "SELECT person FROM core_actors")
    core_films = _sorted(conn, "SELECT work FROM core_films")
    for kind, wanted, have in (
        ("actors", actors, core_actors),
        ("films", films, core_films),
    ):
        if wanted > len(have):
            raise TooFew(f"{wanted:,} {kind} asked for, but the core has {len(have):,}")
    rng = random.Random(seed)
    return Sample(rng.sample(core_actors, actors), rng.sample(core_films, films))


def _label(conn: sqlite3.Connection, qid: str) -> str:
    row = conn.execute("SELECT label FROM names WHERE qid = ?", (qid,)).fetchone()
    return row[0] if row and row[0] else NO_LABEL


def _year(conn: sqlite3.Connection, work: str) -> str:
    (time,) = conn.execute(
        "SELECT min(time) FROM work_dates WHERE work = ?", (work,)
    ).fetchone()
    if time is None:
        return ""
    return time[1:5] if time.startswith("+") else time[:5]


def tables(conn: sqlite3.Connection, sample: Sample) -> dict[str, list[tuple]]:
    """The rows of each file, header first, keyed by file name."""
    return {
        "actors-sheet.csv": [("number", "name", "recognise as an actor (y/n)")]
        + [(i, _label(conn, q), "") for i, q in enumerate(sample.actors, 1)],
        "films-sheet.csv": [("number", "title", "year", "recognise as a film (y/n)")]
        + [
            (i, _label(conn, q), _year(conn, q), "")
            for i, q in enumerate(sample.films, 1)
        ],
        "actors-key.csv": [("number", "qid")] + list(enumerate(sample.actors, 1)),
        "films-key.csv": [("number", "qid")] + list(enumerate(sample.films, 1)),
    }


def write(directory: Path, tables: dict[str, list[tuple]]) -> None:
    """Write each table as CSV, refusing before writing any if one exists."""
    directory = Path(directory)
    existing = [name for name in tables if (directory / name).exists()]
    if existing:
        raise FileExistsError(f"already exists in {directory}: {', '.join(existing)}")
    for name, rows in tables.items():
        with open(directory / name, "x", newline="", encoding="utf-8") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
