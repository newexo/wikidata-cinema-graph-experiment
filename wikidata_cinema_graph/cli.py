"""The stage commands, ``scripts/stage1.py`` and ``scripts/stage2.py``.

See README.md.
"""

import argparse
import sys
from pathlib import Path

from . import dump, films, parallel, store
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
