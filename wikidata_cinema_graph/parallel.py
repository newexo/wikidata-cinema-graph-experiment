"""Stage 1's full pass, in parallel: a reader process, parse workers, one writer.

The reader process decompresses the dump with several threads and cuts it into
numbered batches of whole lines. Worker processes route each line and parse the
kept ones, and send back only the records. The calling process is the only one
that touches SQLite: it commits the batches strictly in order, each with its
progress row, so progress is always a contiguous run of lines, exactly as in
the single-process pass in ``stage1``.

Stopping early never closes the multi-threaded reader, which deadlocks:

- the reader stops itself at a limit by exiting without closing the file,
  after flushing its queues (a queue's feeder thread would otherwise die
  holding the last batches);
- on a failure or Ctrl-C, the calling process terminates the reader and the
  workers, which ignore Ctrl-C themselves.
"""

import os
import queue
import signal
import time
import traceback
from collections.abc import Callable
from multiprocessing import get_context
from pathlib import Path

import indexed_bzip2
import orjson

from . import extract, lines, stage1
from .awards import AWARD_ROOTS

POLL_SECONDS = 5.0


def cut_after(data: bytes, n: int) -> int | None:
    """The position just after the ``n``-th newline, or None if there are fewer."""
    pos = 0
    for _ in range(n):
        found = data.find(b"\n", pos)
        if found < 0:
            return None
        pos = found + 1
    return pos


def count_lines(data: bytes) -> int:
    """Lines in ``data``, counting a last line with no newline."""
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def check_processes(processes) -> None:
    """Raise if any process has exited with a failure."""
    for p in processes:
        if p.exitcode not in (None, 0):
            raise RuntimeError(f"{p.name} exited with {p.exitcode}")


def _finish(*queues) -> None:
    for q in queues:
        q.close()
        q.join_thread()


def _reader(path, threads, batch_bytes, started_line, limit, work_q, done_q, workers):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        f = indexed_bzip2.open(str(path), parallelization=threads)
        rest = b""
        skipped = 0
        while skipped < started_line:  # resume: count lines, parse nothing
            chunk = f.read(batch_bytes)
            if not chunk:
                break
            data = rest + chunk
            cut = cut_after(data, started_line - skipped)
            if cut is None:
                skipped += data.count(b"\n")
                rest = data[data.rfind(b"\n") + 1 :]
            else:
                skipped = started_line
                rest = data[cut:]
        if skipped < started_line:
            done_q.put(("mismatch", skipped))
            return
        seq, line_no, ended = 0, started_line, False
        while True:
            chunk = f.read(batch_bytes)
            data = rest + chunk
            if chunk:
                cut = data.rfind(b"\n") + 1
                batch, rest = data[:cut], data[cut:]
            else:
                batch, rest, ended = data, b"", True
            n = count_lines(batch)
            if limit is not None and line_no + n >= limit:
                batch = batch[: cut_after(batch, limit - line_no) or len(batch)]
                n = limit - line_no
                ended = False
            if n:
                work_q.put((seq, line_no + 1, batch))
                seq += 1
                line_no += n
            if ended or (limit is not None and line_no >= limit):
                break
        done_q.put(("read", seq, line_no, ended))
    except BaseException:
        done_q.put(("error", "reader", traceback.format_exc()))
    finally:
        for _ in range(workers):
            work_q.put(None)
        _finish(work_q, done_q)
        os._exit(0)  # never close the multi-threaded reader


def _worker(work_q, done_q, award_roots):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        while (item := work_q.get()) is not None:
            seq, first_line, batch = item
            records, kept = [], 0
            parts = batch.split(b"\n")
            if batch.endswith(b"\n"):
                parts.pop()
            for i, raw in enumerate(parts):
                if not raw.startswith(b"{"):
                    continue
                route = lines.route(raw, award_roots=award_roots)
                if route.keep:
                    try:
                        entity = orjson.loads(raw.rstrip(b","))
                    except orjson.JSONDecodeError as e:
                        done_q.put(("bad line", f"dump line {first_line + i:,}: {e}"))
                        return
                    records.extend(extract.extract(entity, route))
                    kept += 1
            done_q.put(
                ("batch", seq, first_line + len(parts) - 1, len(parts), kept, records)
            )
    except BaseException:
        done_q.put(("error", "worker", traceback.format_exc()))
    finally:
        _finish(done_q)


def _blocks(processes, done_q, started_line):
    """Yield the workers' batches as blocks, in order."""
    waiting, next_seq, total = {}, 0, None
    dump_ended = False
    while total is None or next_seq < total:
        try:
            message = done_q.get(timeout=POLL_SECONDS)
        except queue.Empty:
            check_processes(processes)
            continue
        kind = message[0]
        if kind == "batch":
            _, seq, last_line, n, kept, records = message
            waiting[seq] = stage1.Block(last_line, n, kept, records)
        elif kind == "read":
            _, total, _, dump_ended = message
        elif kind == "mismatch":
            raise stage1.DumpMismatch(
                f"the dump ended at line {message[1]:,}, before the last"
                f" committed line {started_line:,}"
            )
        elif kind == "bad line":
            raise ValueError(message[1])
        else:
            raise RuntimeError(f"the {message[1]} failed:\n{message[2]}")
        while next_seq in waiting:
            yield waiting.pop(next_seq)
            next_seq += 1
    yield stage1.Block(0, 0, 0, [], dump_ended=dump_ended)


def _stop(processes) -> None:
    for p in processes:
        if p.is_alive():
            p.terminate()
    for p in processes:
        p.join(timeout=10)
        if p.is_alive():
            p.kill()
            p.join()


def run(
    path: Path,
    conn,
    *,
    dump_name: str,
    dump_size: int,
    workers: int = 4,
    threads: int = 8,
    batch_bytes: int = 64 << 20,
    limit: int | None = None,
    award_roots=AWARD_ROOTS,
    clock: Callable[[], float] = time.monotonic,
    report: Callable[[stage1.Progress], None] | None = None,
) -> stage1.Summary:
    """Read the dump at ``path`` into ``conn`` in parallel, resuming after the
    last committed block."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    run_id, started_line, finished = stage1._start_run(
        conn,
        dump_name=dump_name,
        dump_size=dump_size,
        limit=limit,
        workers=workers,
        batch_bytes=batch_bytes,
    )
    if not stage1._wanted(finished, limit, started_line):
        return stage1._write_blocks(
            conn, run_id, started_line, finished, iter(()), clock, report
        )

    ctx = get_context("spawn")
    work_q = ctx.Queue(maxsize=2 * workers)  # bounds the batches in memory
    done_q = ctx.Queue()
    processes = [
        ctx.Process(
            target=_reader,
            name="reader",
            args=(
                path,
                threads,
                batch_bytes,
                started_line,
                limit,
                work_q,
                done_q,
                workers,
            ),
        )
    ] + [
        ctx.Process(
            target=_worker, name=f"worker-{i + 1}", args=(work_q, done_q, award_roots)
        )
        for i in range(workers)
    ]
    for p in processes:
        p.start()
    try:
        return stage1._write_blocks(
            conn,
            run_id,
            started_line,
            finished,
            _blocks(processes, done_q, started_line),
            clock,
            report,
        )
    finally:
        _stop(processes)
        work_q.cancel_join_thread()
        done_q.cancel_join_thread()
