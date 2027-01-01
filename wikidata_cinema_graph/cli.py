"""The stage commands, ``scripts/stage1.py`` to ``scripts/stage4.py``, and the
GEN-373 commands, ``scripts/fame_sheets.py``, ``scripts/familiarity.py``,
``scripts/evidence.py`` and ``scripts/familiarity_summary.py``, and
``scripts/core_graph.py``.

See README.md.
"""

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

from art_graph.cinegraph import graph_io

from . import core, directories, dump, films, parallel, reduction, store
from . import core_graph as core_graph_
from . import fame_sheets as fame_sheets_
from . import familiarity as familiarity_
from . import stage4 as stage4_
from .stage1 import DumpMismatch, Progress, _resume_point, run

# Measured on the first 2 million lines of the 7 December 2026 dump: the worker
# count barely mattered, and 4 MB batches were near the fastest. See README.md.
DEFAULT_WORKERS = 6
DEFAULT_BATCH_MB = 4

# The reviewed lists that condition stages 2 and 3, in the repository's data/.
EXCLUSIONS = "film_class_exclusions.csv"
CATEGORIES = "core_award_categories.csv"


def _print_progress(p: Progress) -> None:
    print(
        f"block {p.block:,}: line {p.last_line:,}, kept {p.lines_kept:,},"
        f" {p.records:,} records, {p.lines_per_second:,.0f} lines/s,"
        f" {p.elapsed:,.0f}s",
        flush=True,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage 1: read the Wikidata dump into the SQLite file,"
        " resuming after the last committed block."
    )
    parser.add_argument("--dump", type=Path, required=True, help="the .json.bz2 dump")
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--limit", type=int, help="stop after this dump line, counted from the start"
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="parse worker processes; 0 reads, parses and writes in this process",
    )
    parser.add_argument(
        "--threads", type=int, default=8, help="decompression threads, in parallel"
    )
    parser.add_argument(
        "--batch-mb",
        type=int,
        default=DEFAULT_BATCH_MB,
        help="batch size in MB, in parallel",
    )
    parser.add_argument(
        "--block-size",
        type=int,
        default=10_000,
        help="block size in lines, with 0 workers",
    )
    args = parser.parse_args(argv)

    args.db.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = store.connect(args.db)
    except store.OlderDatabase as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    try:
        dump_name, dump_size = args.dump.name, args.dump.stat().st_size
        started, _ = _resume_point(conn, dump_name, dump_size)
        if started:
            print(f"resuming after line {started:,}", flush=True)
        if args.workers:
            summary = parallel.run(
                args.dump,
                conn,
                dump_name=dump_name,
                dump_size=dump_size,
                workers=args.workers,
                threads=args.threads,
                batch_bytes=args.batch_mb << 20,
                limit=args.limit,
                report=_print_progress,
            )
        else:
            with dump.lines(args.dump) as dump_lines:
                summary = run(
                    dump_lines,
                    conn,
                    dump_name=dump_name,
                    dump_size=dump_size,
                    block_size=args.block_size,
                    limit=args.limit,
                    report=_print_progress,
                )
    except DumpMismatch as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    finally:
        conn.close()
    ending = (
        "end of the dump"
        if summary.finished_dump
        else f"stopped at line {summary.last_line:,}"
    )
    print(
        f"{ending}: read lines {summary.started_line + 1:,} to {summary.last_line:,},"
        f" kept {summary.lines_kept:,}, {summary.records:,} records,"
        f" {summary.elapsed:,.0f}s",
        flush=True,
    )
    return 0


def stage2(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage 2: decide which works with a cast are films, rebuilding"
        " stage 2's tables in the SQLite file stage 1 wrote."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--exclusions",
        type=Path,
        default=directories.data(EXCLUSIONS),
        help="the reviewed list of excluded film classes (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    # Connecting would create an empty file, so a wrong path must stop here.
    if not args.db.exists():
        print(f"refused: {args.db} does not exist; run stage 1 first", file=sys.stderr)
        return 2
    try:
        conn = store.connect(args.db)
    except store.OlderDatabase as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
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


def stage3(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage 3: find the core films and core actors, rebuilding"
        " stage 3's tables in the SQLite file stages 1 and 2 wrote."
    )
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--categories",
        type=Path,
        default=directories.data(CATEGORIES),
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

    # Connecting would create an empty file, so a wrong path must stop here.
    if not args.db.exists():
        print(f"refused: {args.db} does not exist; run stage 1 first", file=sys.stderr)
        return 2
    try:
        conn = store.connect(args.db)
    except store.OlderDatabase as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'films'"
        ).fetchone():
            print(
                f"refused: {args.db} has no films; run stage 2 first", file=sys.stderr
            )
            return 2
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
    return {qid[number]: v for (_, number), v in _marks(marks, "").items()}


def stage4(argv=None) -> int:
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

    if not args.db.exists():
        print(f"refused: {args.db} does not exist; run stage 1 first", file=sys.stderr)
        return 2
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'core_films'"
        ).fetchone():
            print(f"refused: {args.db} has no core; run stage 3 first", file=sys.stderr)
            return 2
        if (
            args.reduced
            and not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table'"
                " AND name = 'reduced_films'"
            ).fetchone()
        ):
            print(
                f"refused: {args.db} has no reduced core; run stage 3 from 0.3.6",
                file=sys.stderr,
            )
            return 2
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
        variants = (("reduced", g.cast, False), ("billing", g.cast, True))
    else:
        variants = (
            ("full", g.cast, False),
            ("core", {w: ps for w, ps in g.cast.items() if w in core_films}, False),
            ("billing", g.cast, True),
        )
    for variant, cast, weighted in variants:
        pr = stage4_.pagerank(cast, weighted=weighted)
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


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def core_graph(argv: list[str] | None = None) -> int:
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

    if not args.db.exists():
        print(f"refused: {args.db} does not exist", file=sys.stderr)
        return 2
    if args.out.exists():
        print(f"refused: {args.out} exists", file=sys.stderr)
        return 2
    table = "core_films" if args.full else "reduced_films"
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone():
            need = "core; run stage 3"
            if not args.full:
                need = "reduced core; run stage 3 from 0.3.6"
            print(f"refused: {args.db} has no {need}", file=sys.stderr)
            return 2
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


def fame_sheets(argv=None) -> int:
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

    if not args.db.exists():
        print(f"refused: {args.db} does not exist", file=sys.stderr)
        return 2
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'core_actors'"
        ).fetchone():
            print(f"refused: {args.db} has no core; run stage 3 first", file=sys.stderr)
            return 2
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


def _asking(argv, description: str, run, num_predict: int) -> int:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--db", type=Path, required=True, help="the SQLite file")
    parser.add_argument(
        "--sheets", type=Path, required=True, help="the directory of the sheets"
    )
    parser.add_argument(
        "--prefix",
        default="2026-12-19-",
        help="the sheets' file name prefix; 2026-12-19- by default",
    )
    parser.add_argument("--out", type=Path, required=True, help="the results directory")
    parser.add_argument(
        "--model", action="append", required=True, help="an Ollama model; repeatable"
    )
    parser.add_argument("--seed", type=int, default=familiarity_.SEED)
    parser.add_argument("--decoys", type=int, default=familiarity_.DECOYS)
    args = parser.parse_args(argv)

    if not args.db.exists():
        print(f"refused: {args.db} does not exist", file=sys.stderr)
        return 2
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'credits'"
        ).fetchone():
            print(f"refused: {args.db} has no core; run stage 3 first", file=sys.stderr)
            return 2
        try:
            items = familiarity_.items(
                conn, args.sheets, args.prefix, args.seed, args.decoys
            )
        except familiarity_.TooFew as e:
            print(f"refused: {e}", file=sys.stderr)
            return 2
        args.out.mkdir(parents=True, exist_ok=True)
        with open(args.out / "items.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["kind", "number", "qid", "text", "year"])
            w.writerows([(i.kind, i.number, i.qid, i.text, i.year) for i in items])
        for model in args.model:
            path = args.out / f"{model.replace(':', '_')}.csv"
            ask = familiarity_.ollama(model, num_predict=num_predict)
            run(conn, ask, items, path)
            print(f"{model}: {len(items):,} items answered in {path}", flush=True)
    finally:
        conn.close()
    return 0


def familiarity(argv=None) -> int:
    return _asking(
        argv,
        "Ask local Ollama models whether they recognise the fame sheets' items and"
        " their decoys, writing a CSV of answers per model.",
        familiarity_.run,
        familiarity_.TOKENS,
    )


def evidence(argv=None) -> int:
    return _asking(
        argv,
        "Ask local Ollama models to name up to three films of each actor and actors"
        " of each film on the fame sheets, or say unknown, and check the names"
        " against the core's credits.",
        familiarity_.run_evidence,
        familiarity_.EVIDENCE_TOKENS,
    )


def _marks(path: Path, kind: str) -> dict[tuple[str, str], int]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))[1:]
    return {(kind, r[0]): int(r[-1].strip().lower() == "y") for r in rows}


def familiarity_summary(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare each model's answers with one marker's marks."
    )
    parser.add_argument(
        "--results", type=Path, required=True, help="the familiarity command's --out"
    )
    parser.add_argument("--actors-marks", type=Path, required=True)
    parser.add_argument("--films-marks", type=Path, required=True)
    args = parser.parse_args(argv)

    marks = {
        **_marks(args.actors_marks, "actor"),
        **_marks(args.films_marks, "film"),
    }
    print(
        f"{'model':34} {'kind':5} {'n':>4} {'yes':>5} {'decoy':>6} {'verif':>6}"
        f" {'k(yes)':>7} {'k(ver)':>7} {'ver|y':>6} {'ver|n':>6}"
    )
    for path in sorted(args.results.glob("*.csv")):
        if path.name == "items.csv":
            continue
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if rows and "named" in rows[0]:
            for e in familiarity_.summarise_evidence(rows, marks):
                print(
                    f"{path.stem:34} {e.kind:5} {e.items:4} named {e.named:4.0%}"
                    f" decoys named {e.decoy_named:4.0%} verified {e.verified:4.0%}"
                    f" graded {e.graded:4.2f} auc {e.auc:4.2f}"
                )
            continue
        for s in familiarity_.summarise(rows, marks):
            print(
                f"{path.stem:34} {s.kind:5} {s.items:4} {s.yes:5.0%} {s.decoy_yes:6.0%}"
                f" {s.verified:6.0%} {s.kappa_yes:7.2f} {s.kappa_verified:7.2f}"
                f" {s.verified_if_marked:6.0%} {s.verified_if_unmarked:6.0%}"
            )
    a = [v for (k, _), v in marks.items() if k == "actor"]
    m = [v for (k, _), v in marks.items() if k == "film"]
    print(f"{sum(a)} of {len(a)} actors and {sum(m)} of {len(m)} films marked y")
    return 0
