import sqlite3

import pytest

from .synthetic_world import build_demo_database


@pytest.fixture(scope="session")
def demo_conn(tmp_path_factory):
    """A read-only connection to the demo database, built once per run."""
    path = build_demo_database(tmp_path_factory.mktemp("demo"))
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    yield conn
    conn.close()
