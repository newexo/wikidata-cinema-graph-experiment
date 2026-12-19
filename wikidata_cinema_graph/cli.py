"""The stage commands, ``scripts/stage1.py`` to ``scripts/stage3.py``, and
``scripts/fame_sheets.py``.

See README.md.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from . import core, dump, films, parallel, store
from . import fame_sheets as fame_sheets_
from .stage1 import DumpMismatch, Progress, _resume_point, run

# Measured on the first 2 million lines of the 7 December 2026 dump: the worker
# count barely mattered, and 4 MB batches were near the fastest. See README.md.
DEFAULT_WORKERS = 6
DEFAULT_BATCH_MB = 4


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
        help="the reviewed list of excluded film classes; the packaged one by default",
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
        help="the reviewed list of core award categories; the packaged one by default",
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
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'films'"
        ).fetchone():
            print(
                f"refused: {args.db} has no films; run stage 2 first", file=sys.stderr
            )
            return 2
        s = core.build(conn, core.load_categories(args.categories))
    finally:
        conn.close()
    print(
        f"{s.categories:,} core categories ({s.honorary_categories:,} honorary);"
        f" {s.credits:,} credits kept, {s.not_human:,} not human and"
        f" {s.no_label:,} without a label dropped; {s.core_films:,} core films"
        f" ({s.core_films_without_cast:,} without a cast), {s.core_actors:,} core"
        f" actors ({s.honorary_actors:,} by an honorary award)",
        flush=True,
    )
    return 0


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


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
