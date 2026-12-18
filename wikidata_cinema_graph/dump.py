"""Reading the dump's lines.

``indexed_bzip2`` decompresses bz2 with several threads, but with more than
one it deadlocks when the file is closed before its end: the main thread holds
the GIL while waiting for a block-finder thread that needs the GIL. A run that
stops at a limit closes early, so this reader uses one thread.
"""

import io
from contextlib import contextmanager
from pathlib import Path

import indexed_bzip2

BUFFER = 4 << 20


@contextmanager
def lines(path: Path | str):
    """The dump's lines as bytes, each with its newline."""
    with indexed_bzip2.open(str(path), parallelization=1) as raw:
        yield io.BufferedReader(raw, buffer_size=BUFFER)
