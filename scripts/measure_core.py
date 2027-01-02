"""Measure core: measure the credit graph and its core, read-only, and print the
measurements. See README.md."""

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

from wikidata_cinema_graph import familiarity as familiarity_
from wikidata_cinema_graph import preconditions
from wikidata_cinema_graph import stage4 as stage4_


def _puzzle_line(label: str, p: stage4_.Puzzles) -> str:
    share = f" ({p.single_solution / p.two_moves:.0%})" if p.two_moves else ""
    return (
        f"{label}: {p.one_move:,} one-move, {p.two_moves:,} two-move,"
        f" {p.single_solution:,}{share} with a single solution"
    )


def _marked(marks: Path, key: Path) -> dict[str, int]:
    """A marker's marks, by qid: 1 where the last column is y."""
    with open(key, newline="", encoding="utf-8") as f:
        qid = {r["number"]: r["qid"] for r in csv.DictReader(f)}
    return {
        qid[number]: v for (_, number), v in familiarity_.read_marks(marks, "").items()
    }


@preconditions.refusing
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage 4: measure the credit graph and its core, read-only on"
        " the SQLite file stage 3 wrote, and print the measurements."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    for kind in ("actors", "films"):
        parser.add_argument(
            f"--{kind}-marks", type=Path, help=f"a marker's marks of the {kind} sheet"
        )
        parser.add_argument(
            f"--{kind}-key", type=Path, help=f"the {kind} sheet's key, number to qid"
        )
    parser.add_argument(
        "--reduced",
        action="store_true",
        help="measure the reduced core alone: its top-billed credits in English-"
        "language core films",
    )
    args = parser.parse_args(argv)
    marked = {}
    for kind, label in (("actors", "actor"), ("films", "film")):
        marks, key = getattr(args, f"{kind}_marks"), getattr(args, f"{kind}_key")
        if (marks is None) != (key is None):
            parser.error(f"--{kind}-marks and --{kind}-key go together")
        if marks is not None:
            marked[kind] = (label, _marked(marks, key))

    preconditions.database(args.db, hint="run stage 1 first")
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        preconditions.table(
            conn, args.db, "core_films", missing="core; run stage 3 first"
        )
        if args.reduced:
            preconditions.table(
                conn,
                args.db,
                "reduced_films",
                missing="reduced core; run stage 3 from 0.3.6",
            )
        g = stage4_.load(conn, reduced=args.reduced)
        names = dict(conn.execute("SELECT qid, label FROM names"))
    finally:
        conn.close()

    s = stage4_.sizes(g)
    graph, core_name = (
        ("reduced graph", "reduced core")
        if args.reduced
        else (
            "full graph",
            "core",
        )
    )
    print(
        f"{graph}: {s.films:,} films with a credited cast, {s.actors:,} actors,"
        f" {s.credits:,} credits",
        flush=True,
    )
    print(f"{core_name}: {s.core_films:,} films, {s.core_actors:,} actors", flush=True)
    print(
        _puzzle_line("actor puzzles inside the core", stage4_.actor_puzzles_in_core(g))
    )
    print(_puzzle_line("actor puzzles through any film", stage4_.actor_puzzles(g)))
    print(_puzzle_line("film puzzles through any actor", stage4_.film_puzzles(g)))
    d = stage4_.dominance(g)
    for k, share in d.shares.items():
        print(
            f"top {k:,} middle actors carry {share:.1%}"
            " of the paths between core actors"
        )
    print(
        "most connected middle actors: "
        + "; ".join(f"{names.get(p) or p} ({n:,} core co-stars)" for p, n in d.leaders),
        flush=True,
    )
    core_films = {g.films[i] for i in g.core_films}
    if args.reduced:
        # Every film in the reduced graph is a core film.
        variants = (
            ("reduced", g.cast, stage4_.UNIFORM),
            ("billing", g.cast, stage4_.BILLING),
            ("outward", g.cast, stage4_.OUTWARD),
        )
    else:
        variants = (
            ("full", g.cast, stage4_.UNIFORM),
            (
                "core",
                {w: ps for w, ps in g.cast.items() if w in core_films},
                stage4_.UNIFORM,
            ),
            ("billing", g.cast, stage4_.BILLING),
            ("outward", g.cast, stage4_.OUTWARD),
        )
    for variant, cast, rules in variants:
        pr = stage4_.pagerank(cast, rules=rules)
        print(
            f"PageRank {variant}: {pr.components:,} components; largest"
            f" {pr.largest:,} of {pr.nodes:,} nodes ({pr.largest / pr.nodes:.1%});"
            f" converged in {pr.iterations:,} iterations, change {pr.change:.1e}",
            flush=True,
        )
        for kind, (label, marks) in marked.items():
            outside = sum((label, q) not in pr.scores for q in marks)
            print(
                f"AUC {kind} {variant}: {stage4_.auc(pr.scores, label, marks):.2f}"
                f" ({outside:,} of {len(marks):,} marked items outside the largest"
                " component)",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
