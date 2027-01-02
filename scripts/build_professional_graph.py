"""Build professional graph: save the reduced core, or the full core, as an
artist-graph graph file. See README.md."""

import argparse
import sqlite3
import sys
from pathlib import Path

from art_graph.graph import graph_io

from wikidata_cinema_graph import core_graph as core_graph_
from wikidata_cinema_graph import preconditions


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


@preconditions.refusing
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Save the reduced core, or with --full the full core, as an"
        " artist-graph graph file. The database is opened read-only."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--out", type=Path, required=True, help="the graph file to write"
    )
    parser.add_argument(
        "--full", action="store_true", help="the full core, not the reduced one"
    )
    args = parser.parse_args(argv)

    preconditions.database(args.db)
    if args.out.exists():
        print(f"refused: {args.out} exists", file=sys.stderr)
        return 2
    table = "core_films" if args.full else "reduced_films"
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        need = "core; run stage 3"
        if not args.full:
            need = "reduced core; run stage 3 from 0.3.6"
        preconditions.table(conn, args.db, table, missing=need)
        g = core_graph_.core_graph(conn, reduced=not args.full)
    finally:
        conn.close()
    graph_io.save(g, args.out)
    films_ = sum(1 for n in g if not n.is_person)
    print(
        f"{'full' if args.full else 'reduced'} core: {_plural(films_, 'film')},"
        f" {_plural(len(g) - films_, 'actor')} and"
        f" {_plural(g.number_of_edges(), 'credit')} saved to {args.out}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
