"""Choose core: the award-recognised films and their actors, and the reduced
core. See README.md."""

import argparse
import sys
from pathlib import Path

from wikidata_cinema_graph import core, directories, preconditions, reduction, store


@preconditions.refusing
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage 3: find the core films and core actors, rebuilding"
        " stage 3's tables in the SQLite file stages 1 and 2 wrote."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--categories",
        type=Path,
        default=directories.data(core.CATEGORIES),
        help="the reviewed list of core award categories (default: %(default)s)",
    )
    parser.add_argument(
        "--top-billed",
        type=int,
        default=reduction.TOP_BILLED,
        help="how many credits of each English-language core film the reduced"
        f" core keeps, by billing (default: {reduction.TOP_BILLED})",
    )
    args = parser.parse_args(argv)
    if args.top_billed < 1:
        parser.error("--top-billed must be at least 1")

    preconditions.database(args.db, hint="run stage 1 first")
    conn = store.connect(args.db)
    try:
        preconditions.table(conn, args.db, "films", missing="films; run stage 2 first")
        s = core.build(conn, core.load_categories(args.categories))
        r = reduction.build(conn, top_billed=args.top_billed)
    finally:
        conn.close()
    print(
        f"{s.categories:,} core categories ({s.honorary_categories:,} honorary);"
        f" {s.credits:,} credits kept, {s.not_human:,} not human and"
        f" {s.no_label:,} without a label dropped; {s.core_films:,} core films"
        f" ({s.dropped_without_cast:,} more dropped without a cast),"
        f" {s.core_actors:,} core actors ({s.honorary_actors:,} by an honorary award)",
        flush=True,
    )
    print(
        f"reduced core: {r.films:,} English-language core films"
        f" ({r.not_english:,} not English and {r.no_language:,} with no language"
        f" dropped); top {r.top_billed} billed: {r.credits:,} credits kept,"
        f" {r.beyond_top_billed:,} dropped; {r.actors:,} actors"
        f" ({r.core_actors_dropped:,} core actors dropped)",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
