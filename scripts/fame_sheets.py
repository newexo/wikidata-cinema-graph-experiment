"""Draw a seeded sample of core actors and core films, and write marking sheets
and their keys as CSV. See README.md."""

import argparse
import sqlite3
import sys
from pathlib import Path

from wikidata_cinema_graph import fame_sheets as fame_sheets_
from wikidata_cinema_graph import preconditions


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


@preconditions.refusing
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Draw a seeded sample of core actors and core films, and write"
        " marking sheets and their keys as CSV. The database is opened read-only."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--out", type=Path, required=True, help="the directory for the four files"
    )
    parser.add_argument("--seed", type=int, default=fame_sheets_.SEED)
    parser.add_argument("--actors", type=int, default=fame_sheets_.ACTORS)
    parser.add_argument("--films", type=int, default=fame_sheets_.FILMS)
    args = parser.parse_args(argv)

    preconditions.database(args.db)
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        preconditions.table(
            conn, args.db, "core_actors", missing="core; run stage 3 first"
        )
        try:
            sample = fame_sheets_.draw(conn, args.seed, args.actors, args.films)
        except fame_sheets_.TooFew as e:
            print(f"refused: {e}", file=sys.stderr)
            return 2
        tables = fame_sheets_.tables(conn, sample)
    finally:
        conn.close()
    try:
        fame_sheets_.write(args.out, tables)
    except FileExistsError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    films_rows = tables["films-sheet.csv"][1:]
    no_label = sum(1 for r in films_rows if r[1] == fame_sheets_.NO_LABEL)
    no_year = sum(1 for r in films_rows if not r[2])
    print(
        f"{len(sample.actors):,} actors and {len(sample.films):,} films drawn with"
        f" seed {args.seed}; {_plural(no_label, 'film')} without a label,"
        f" {no_year:,} without a year",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
