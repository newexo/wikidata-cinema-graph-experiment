"""What a command checks before it runs: that its database exists, and that the
earlier steps it reads have written their tables.

A failed check is a refusal: the command prints ``refused: `` and the reason,
and exits 2, before it writes anything.
"""

import functools
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path

from . import store


class Refused(Exception):
    """A command will not run; the message says why."""


def database(db: Path, *, hint: str = "") -> None:
    """Refuse unless the database file exists.

    Connecting to a missing file would create an empty one, so this is checked
    first. ``hint`` says what to run first.
    """
    if not db.exists():
        raise Refused(f"{db} does not exist" + (f"; {hint}" if hint else ""))


def table(conn: sqlite3.Connection, db: Path, name: str, *, missing: str) -> None:
    """Refuse unless an earlier step has written the table ``name``.

    ``missing`` says what the database then lacks, and what to run first.
    """
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone():
        raise Refused(f"{db} has no {missing}")


def refusing(command: Callable[..., int]) -> Callable[..., int]:
    """Turn a command's refusal, or an older database, into a message and exit 2."""

    @functools.wraps(command)
    def wrapper(argv: list[str] | None = None) -> int:
        try:
            return command(argv)
        except (Refused, store.OlderDatabase) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 2

    return wrapper
