"""Stage 1: one pass over the dump, in blocks that can be resumed.

A block is a fixed number of dump lines. Its records and its progress row are
committed together, so an interrupted run loses at most the block it was in.
A later run skips, without parsing, every line up to the last committed one.
A limit counts dump lines from the start of the file, so a trial can be
extended, or turned into the full pass, by running again with a higher limit or
none.
"""

import argparse
import json
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path

from . import dump, extract, lines, store
from ._version import __version__
from .awards import AWARD_ROOTS


class DumpMismatch(Exception):
    """The database was started from a different dump."""


@dataclass(frozen=True)
class Progress:
    block: int
    last_line: int
    lines_kept: int
    records: int
    elapsed: float
    lines_per_second: float


@dataclass(frozen=True)
class Summary:
    run: int
    started_line: int
    last_line: int
    lines_kept: int
    records: int
    finished_dump: bool
    elapsed: float


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _resume_point(conn, dump_name, dump_size):
    """The last committed line, and whether the dump was read to its end."""
    first = conn.execute(
        "SELECT dump_name, dump_size FROM runs ORDER BY run LIMIT 1"
    ).fetchone()
    if first is not None and first != (dump_name, dump_size):
        raise DumpMismatch(
            f"this database was started from {first[0]} ({first[1]:,} bytes),"
            f" not {dump_name} ({dump_size:,} bytes)"
        )
    (last_line,) = conn.execute("SELECT max(last_line) FROM progress").fetchone()
    (finished,) = conn.execute("SELECT max(finished_dump) FROM runs").fetchone()
    return last_line or 0, bool(finished)


def run(
    dump_lines: Iterable[bytes],
    conn,
    *,
    dump_name: str,
    dump_size: int,
    block_size: int = 10_000,
    limit: int | None = None,
    award_roots=AWARD_ROOTS,
    clock: Callable[[], float] = time.monotonic,
    report: Callable[[Progress], None] | None = None,
) -> Summary:
    """Read ``dump_lines`` into ``conn``, resuming after the last committed block."""
    if block_size < 1:
        raise ValueError("block_size must be at least 1")
    started_line, finished = _resume_point(conn, dump_name, dump_size)
    run_id = conn.execute(
        "INSERT INTO runs (dump_name, dump_size, block_size, line_limit,"
        " started_line, started_at, version) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (dump_name, dump_size, block_size, limit, started_line, _now(), __version__),
    ).lastrowid
    conn.commit()
    store.drop_indexes(conn)

    (block,) = conn.execute("SELECT coalesce(max(block), 0) FROM progress").fetchone()
    start = clock()
    line_no = started_line
    kept = records = block_kept = block_records = block_lines = 0
    reached_end = False

    def commit_block():
        nonlocal block, block_kept, block_records, block_lines
        block += 1
        elapsed = clock() - start
        progress = Progress(
            block,
            line_no,
            block_kept,
            block_records,
            elapsed,
            (line_no - started_line) / elapsed if elapsed > 0 else 0.0,
        )
        conn.execute(
            "INSERT INTO progress VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                block,
                run_id,
                line_no,
                block_kept,
                block_records,
                elapsed,
                progress.lines_per_second,
                _now(),
            ),
        )
        conn.commit()
        block_kept = block_records = block_lines = 0
        if report:
            report(progress)

    try:
        if not finished and (limit is None or limit > started_line):
            source = iter(dump_lines)
            skipped = sum(1 for _ in islice(source, started_line))  # no parsing
            if skipped < started_line:
                raise DumpMismatch(
                    f"the dump ended at line {skipped:,}, before the last"
                    f" committed line {started_line:,}"
                )
            for raw in source:
                line_no += 1
                block_lines += 1
                if raw.startswith(b"{"):
                    route = lines.route(raw, award_roots=award_roots)
                    if route.keep:
                        try:
                            entity = json.loads(raw.rstrip(b",\n"))
                        except ValueError as e:
                            raise ValueError(f"dump line {line_no:,}: {e}") from e
                        found = extract.extract(entity, route)
                        store.write(conn, found)
                        kept += 1
                        block_kept += 1
                        records += len(found)
                        block_records += len(found)
                if block_lines == block_size:
                    commit_block()
                if limit is not None and line_no >= limit:
                    break
            else:
                reached_end = True
            if block_lines:
                commit_block()
    except BaseException:
        conn.rollback()
        raise

    store.create_indexes(conn)
    elapsed = clock() - start
    conn.execute(
        "UPDATE runs SET last_line = ?, finished_dump = ?, finished_at = ?"
        " WHERE run = ?",
        (line_no, int(reached_end or finished), _now(), run_id),
    )
    conn.commit()
    return Summary(
        run_id, started_line, line_no, kept, records, reached_end or finished, elapsed
    )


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
    parser.add_argument("--block-size", type=int, default=10_000)
    args = parser.parse_args(argv)

    args.db.parent.mkdir(parents=True, exist_ok=True)
    conn = store.connect(args.db)
    try:
        with dump.lines(args.dump) as dump_lines:
            started, _ = _resume_point(conn, args.dump.name, args.dump.stat().st_size)
            if started:
                print(f"resuming after line {started:,}", flush=True)
            summary = run(
                dump_lines,
                conn,
                dump_name=args.dump.name,
                dump_size=args.dump.stat().st_size,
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
