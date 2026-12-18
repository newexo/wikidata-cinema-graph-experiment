"""Stage 1: one pass over the dump, in blocks that can be resumed.

A block is a fixed number of dump lines. Its records and its progress row are
committed together, so an interrupted run loses at most the block it was in.
A later run skips, without parsing, every line up to the last committed one.
A limit counts dump lines from the start of the file, so a trial can be
extended, or turned into the full pass, by running again with a higher limit or
none.
"""

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import islice

from . import extract, lines, store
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


@dataclass(frozen=True)
class Block:
    """Consecutive dump lines ending at ``last_line``, and what was kept from them."""

    last_line: int
    lines: int
    lines_kept: int
    records: list
    dump_ended: bool = False


def _blocks_from_lines(source, started_line, block_size, limit, award_roots):
    """Route and extract lines in this process, a block at a time."""
    skipped = sum(1 for _ in islice(source, started_line))  # no parsing
    if skipped < started_line:
        raise DumpMismatch(
            f"the dump ended at line {skipped:,}, before the last"
            f" committed line {started_line:,}"
        )
    line_no = started_line
    kept, found, n = 0, [], 0
    for raw in source:
        line_no += 1
        n += 1
        if raw.startswith(b"{"):
            route = lines.route(raw, award_roots=award_roots)
            if route.keep:
                try:
                    entity = json.loads(raw.rstrip(b",\n"))
                except ValueError as e:
                    raise ValueError(f"dump line {line_no:,}: {e}") from e
                found.extend(extract.extract(entity, route))
                kept += 1
        at_limit = limit is not None and line_no >= limit
        if n == block_size or at_limit:
            yield Block(line_no, n, kept, found)
            kept, found, n = 0, [], 0
        if at_limit:
            return
    yield Block(line_no, n, kept, found, dump_ended=True)


def _start_run(
    conn,
    *,
    dump_name,
    dump_size,
    limit,
    block_size=None,
    workers=None,
    batch_bytes=None,
):
    """Record a run: a single-process run has a block size in lines, a parallel
    run has workers and a batch size in bytes."""
    started_line, finished = _resume_point(conn, dump_name, dump_size)
    run_id = conn.execute(
        "INSERT INTO runs (dump_name, dump_size, block_size, workers, batch_bytes,"
        " line_limit, started_line, started_at, version)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            dump_name,
            dump_size,
            block_size,
            workers,
            batch_bytes,
            limit,
            started_line,
            _now(),
            __version__,
        ),
    ).lastrowid
    conn.commit()
    return run_id, started_line, finished


def _write_blocks(conn, run_id, started_line, finished, blocks, clock, report):
    """Commit each block with its progress row, in order, and finish the run."""
    store.drop_indexes(conn)
    (block,) = conn.execute("SELECT coalesce(max(block), 0) FROM progress").fetchone()
    start = clock()
    line_no, kept, records, reached_end = started_line, 0, 0, False
    try:
        for b in blocks:
            reached_end = b.dump_ended
            if not b.lines:
                continue
            store.write(conn, b.records)
            block += 1
            line_no = b.last_line
            kept += b.lines_kept
            records += len(b.records)
            elapsed = clock() - start
            progress = Progress(
                block,
                line_no,
                b.lines_kept,
                len(b.records),
                elapsed,
                (line_no - started_line) / elapsed if elapsed > 0 else 0.0,
            )
            conn.execute(
                "INSERT INTO progress VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    block,
                    run_id,
                    line_no,
                    b.lines_kept,
                    len(b.records),
                    elapsed,
                    progress.lines_per_second,
                    _now(),
                ),
            )
            conn.commit()
            if report:
                report(progress)
    except BaseException:
        conn.rollback()
        raise

    store.create_indexes(conn)
    elapsed = clock() - start
    ended = reached_end or finished
    conn.execute(
        "UPDATE runs SET last_line = ?, finished_dump = ?, finished_at = ?"
        " WHERE run = ?",
        (line_no, int(ended), _now(), run_id),
    )
    conn.commit()
    return Summary(run_id, started_line, line_no, kept, records, ended, elapsed)


def _wanted(finished, limit, started_line):
    return not finished and (limit is None or limit > started_line)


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
    """Read ``dump_lines`` into ``conn`` in this process, resuming after the
    last committed block."""
    if block_size < 1:
        raise ValueError("block_size must be at least 1")
    run_id, started_line, finished = _start_run(
        conn,
        dump_name=dump_name,
        dump_size=dump_size,
        block_size=block_size,
        limit=limit,
    )
    blocks = (
        _blocks_from_lines(
            iter(dump_lines), started_line, block_size, limit, award_roots
        )
        if _wanted(finished, limit, started_line)
        else iter(())
    )
    return _write_blocks(conn, run_id, started_line, finished, blocks, clock, report)
