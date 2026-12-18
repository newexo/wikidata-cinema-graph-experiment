"""Stage 1's tables in the project's SQLite file.

Each stage writes its own tables in one file, so a later stage can be rerun in
minutes. Stage 1 writes the records ``extract`` produces, plus a ``runs`` row
per run and a ``progress`` row per committed block.

Indexes slow bulk inserts, so a run drops them at its start and creates them
at its end.
"""

import sqlite3
from pathlib import Path

from . import extract

TABLES = {
    "names": """
        qid TEXT PRIMARY KEY, label TEXT, label_language TEXT, enwiki TEXT,
        sitelinks INTEGER NOT NULL, revision INTEGER""",
    "aliases": "qid TEXT NOT NULL, position INTEGER NOT NULL, alias TEXT NOT NULL,"
    " PRIMARY KEY (qid, position)",
    "humans": "qid TEXT PRIMARY KEY",
    "works": "qid TEXT PRIMARY KEY",
    "work_classes": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " class TEXT NOT NULL, PRIMARY KEY (work, position)",
    "work_languages": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " language TEXT NOT NULL, PRIMARY KEY (work, position)",
    "work_genres": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " genre TEXT NOT NULL, PRIMARY KEY (work, position)",
    "work_dates": "work TEXT NOT NULL, position INTEGER NOT NULL, time TEXT NOT NULL,"
    " precision INTEGER NOT NULL, PRIMARY KEY (work, position)",
    "cast_members": "work TEXT NOT NULL, position INTEGER NOT NULL,"
    " person TEXT NOT NULL, ordinal TEXT, PRIMARY KEY (work, position)",
    # One award statement can appear twice on an item, so it has no natural key.
    "award_statements": """
        subject TEXT NOT NULL, property TEXT NOT NULL, award TEXT NOT NULL,
        for_work TEXT, ceremony TEXT, date TEXT, rank TEXT NOT NULL""",
    "links": "subject TEXT NOT NULL, property TEXT NOT NULL, target TEXT NOT NULL",
    "runs": """
        run INTEGER PRIMARY KEY, dump_name TEXT NOT NULL, dump_size INTEGER NOT NULL,
        block_size INTEGER, workers INTEGER, batch_bytes INTEGER,
        line_limit INTEGER, started_line INTEGER NOT NULL,
        last_line INTEGER, finished_dump INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL, finished_at TEXT, version TEXT NOT NULL""",
    "progress": """
        block INTEGER PRIMARY KEY, run INTEGER NOT NULL REFERENCES runs,
        last_line INTEGER NOT NULL, lines_kept INTEGER NOT NULL,
        records INTEGER NOT NULL, elapsed REAL NOT NULL,
        lines_per_second REAL NOT NULL, written_at TEXT NOT NULL""",
}

INDEXES = {
    "cast_members_person": "cast_members (person)",
    "award_statements_subject": "award_statements (subject)",
    "award_statements_award": "award_statements (award)",
    "award_statements_for_work": "award_statements (for_work)",
    "links_subject": "links (subject, property)",
    "links_target": "links (target, property)",
    "work_classes_class": "work_classes (class)",
}


class OlderDatabase(Exception):
    """The database was written by a stage 1 that lacked some of its tables."""


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the database, creating stage 1's tables in a new one.

    A database that already has stage 1's tables but lacks one, because an
    older stage 1 wrote it, is refused: resuming it would fill the new table for
    the later lines only.
    """
    conn = sqlite3.connect(path)
    existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    missing = sorted(set(TABLES) - existing)
    if "runs" in existing and missing:
        conn.close()
        raise OlderDatabase(
            f"{path} was written by an older stage 1 without {', '.join(missing)};"
            " start a new database"
        )
    conn.execute("PRAGMA journal_mode = WAL")
    for table, columns in TABLES.items():
        conn.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")
    conn.commit()
    return conn


def create_indexes(conn: sqlite3.Connection) -> None:
    for name, target in INDEXES.items():
        conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {target}")
    conn.commit()


def drop_indexes(conn: sqlite3.Connection) -> None:
    for name in INDEXES:
        conn.execute(f"DROP INDEX IF EXISTS {name}")
    conn.commit()


def _names(conn, qid, names: extract.Names) -> None:
    cursor = conn.execute(
        "INSERT OR IGNORE INTO names VALUES (?, ?, ?, ?, ?, ?)",
        (
            qid,
            names.label,
            names.label_language,
            names.enwiki,
            names.sitelinks,
            names.revision,
        ),
    )
    if cursor.rowcount:  # an item that is both a human and a work is named once
        conn.executemany(
            "INSERT INTO aliases VALUES (?, ?, ?)",
            [(qid, i, alias) for i, alias in enumerate(names.aliases)],
        )


def _work(conn, work: extract.Work) -> None:
    q = work.qid
    conn.execute("INSERT INTO works VALUES (?)", (q,))
    conn.executemany(
        "INSERT INTO work_classes VALUES (?, ?, ?)",
        [(q, i, c) for i, c in enumerate(work.classes)],
    )
    conn.executemany(
        "INSERT INTO work_languages VALUES (?, ?, ?)",
        [(q, i, lang) for i, lang in enumerate(work.languages)],
    )
    conn.executemany(
        "INSERT INTO work_genres VALUES (?, ?, ?)",
        [(q, i, g) for i, g in enumerate(work.genres)],
    )
    conn.executemany(
        "INSERT INTO work_dates VALUES (?, ?, ?, ?)",
        [(q, i, t, p) for i, (t, p) in enumerate(work.dates)],
    )
    conn.executemany(
        "INSERT INTO cast_members VALUES (?, ?, ?, ?)",
        [(q, c.order, c.person, c.ordinal) for c in work.cast],
    )


def write(conn: sqlite3.Connection, records) -> None:
    """Insert records. The caller commits, so a block is written whole or not."""
    for r in records:
        if isinstance(r, extract.Human):
            _names(conn, r.qid, r.names)
            conn.execute("INSERT INTO humans VALUES (?)", (r.qid,))
        elif isinstance(r, extract.Work):
            _names(conn, r.qid, r.names)
            _work(conn, r)
        elif isinstance(r, extract.AwardStatement):
            conn.execute(
                "INSERT INTO award_statements VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    r.subject,
                    r.property,
                    r.award,
                    r.for_work,
                    r.ceremony,
                    r.date,
                    r.rank,
                ),
            )
        elif isinstance(r, extract.Link):
            conn.execute(
                "INSERT INTO links VALUES (?, ?, ?)", (r.subject, r.property, r.target)
            )
        else:
            raise TypeError(f"not a stage 1 record: {r!r}")
