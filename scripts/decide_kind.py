"""Decide kind: which works with a cast are films. See README.md."""

import argparse
import sys
from pathlib import Path

from wikidata_cinema_graph import directories, films, preconditions, store


@preconditions.refusing
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage 2: decide which works with a cast are films, rebuilding"
        " stage 2's tables in the SQLite file stage 1 wrote."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--exclusions",
        type=Path,
        default=directories.data(films.EXCLUSIONS),
        help="the reviewed list of excluded film classes (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    preconditions.database(args.db, hint="run stage 1 first")
    conn = store.connect(args.db)
    try:
        s = films.build(conn, films.load_exclusions(args.exclusions))
    finally:
        conn.close()
    print(
        f"{s.classes:,} classes beneath film ({s.animated_classes:,} animated,"
        f" {s.pornographic_classes:,} pornographic, {s.listed_classes:,} listed);"
        f" {s.films:,} films kept, {s.animated:,} animated,"
        f" {s.pornographic:,} pornographic and {s.listed:,} listed excluded",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
