"""The commands' output and exit codes on the demo dump, pinned.

The pipeline is run command by command, as a person runs it, from the synthetic
dump to the core graph files. The counts are the ones derived by hand in
test_demo_database and test_characterization_stage4; the PageRank iteration
counts and changes were recorded from the code on 2027-01-01. Stage 1's timings
vary from run to run and are masked.
"""

import bz2
import contextlib
import csv
import io
import re

import pytest

from .. import core, directories, films, store
from . import commands
from .synthetic_world import (
    A3,
    A10,
    A11,
    CATEGORIES,
    EXCLUSIONS,
    F1,
    F8,
    dump_lines,
)

pytestmark = pytest.mark.characterization

MARKS = {
    "--actors-marks": "synthetic/actors-marks.csv",
    "--actors-key": "synthetic/actors-key.csv",
    "--films-marks": "synthetic/films-marks.csv",
    "--films-key": "synthetic/films-key.csv",
}


def _run(command, *args):
    """A command's exit code, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = command([str(a) for a in args])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def _masked(text):
    text = re.sub(r"[\d,]+ lines/s", "N lines/s", text)
    return re.sub(r", [\d,]+s$", ", Ns", text, flags=re.MULTILINE)


@pytest.fixture(scope="module")
def dump(tmp_path_factory):
    path = tmp_path_factory.mktemp("dump") / "synthetic.json.bz2"
    path.write_bytes(bz2.compress(b"".join(dump_lines())))
    return path


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory, dump):
    """Each command's result, run in order on one database."""
    d = tmp_path_factory.mktemp("pipeline")
    db = d / "demo.db"
    marks = [
        x for flag, path in MARKS.items() for x in (flag, directories.test_data(path))
    ]
    return {
        "stage1": _run(
            commands.load_from_dump, "--dump", dump, "--db", db, "--workers", "0"
        ),
        "stage2": _run(
            commands.decide_kind,
            "--db",
            db,
            "--exclusions",
            directories.test_data(EXCLUSIONS),
        ),
        "stage3": _run(
            commands.choose_core,
            "--db",
            db,
            "--categories",
            directories.test_data(CATEGORIES),
        ),
        "stage4 reduced": _run(commands.measure_core, "--db", db, "--reduced", *marks),
        "stage4 full": _run(commands.measure_core, "--db", db, *marks),
        "core_graph reduced": _run(
            commands.build_professional_graph, "--db", db, "--out", d / "r.json"
        ),
        "core_graph full": _run(
            commands.build_professional_graph,
            "--db",
            db,
            "--out",
            d / "f.json",
            "--full",
        ),
        "directory": d,
    }


def test_the_marks_name_the_intended_items():
    def column(path, name):
        with open(directories.test_data(path), newline="", encoding="utf-8") as f:
            return [row[name] for row in csv.DictReader(f)]

    assert column(MARKS["--actors-key"], "qid") == [A10, A11, A3]
    assert column(MARKS["--films-key"], "qid") == [F1, F8]


def test_stage1(pipeline):
    # 30 dump lines: the brackets and 28 items. Records as recorded.
    code, out, err = pipeline["stage1"]
    assert (code, err) == (0, "")
    assert _masked(out) == (
        "block 1: line 30, kept 28, 38 records, N lines/s, Ns\n"
        "end of the dump: read lines 1 to 30, kept 28, 38 records, Ns\n"
    )


def test_stage2(pipeline):
    # Film, animated and the listed class; F6 animated and F7 listed.
    assert pipeline["stage2"] == (
        0,
        "3 classes beneath film (1 animated, 0 pornographic, 1 listed);"
        " 8 films kept, 1 animated, 0 pornographic and 1 listed excluded\n",
        "",
    )


def test_stage3(pipeline):
    # F10 is dropped without a cast; A10 is core by an honorary award alone.
    # Reduced: F3 is French and F4 has no language; A8 is sixth in F2; A8, A9
    # and A10 are core actors outside the reduced core.
    assert pipeline["stage3"] == (
        0,
        "3 core categories (1 honorary); 17 credits kept, 1 not human and"
        " 2 without a label dropped; 6 core films (1 more dropped without a"
        " cast), 12 core actors (1 by an honorary award)\n"
        "reduced core: 4 English-language core films (1 not English and 1 with"
        " no language dropped); top 5 billed: 11 credits kept, 1 dropped;"
        " 9 actors (3 core actors dropped)\n",
        "",
    )


def _puzzles(label, one, two):
    return (
        f"{label}: {one} one-move, {two} two-move, {two} (100%) with a single"
        " solution\n"
    )


def _dominance(top10):
    return "".join(
        f"top {k} middle actors carry {share} of the paths between core actors\n"
        for k, share in (("10", top10), ("100", "100.0%"), ("1,000", "100.0%"))
    )


def _leaders(pairs):
    return (
        "most connected middle actors: "
        + "; ".join(f"Actor {name} ({n} core co-stars)" for name, n in pairs)
        + "\n"
    )


def _auc(variant, actors, actors_outside, films_outside=1):
    # Marked: A10, A11, A3 and F1, F8.
    return (
        f"AUC actors {variant}: {actors} ({actors_outside} of 3 marked items"
        " outside the largest component)\n"
        f"AUC films {variant}: 1.00 ({films_outside} of 2 marked items outside"
        " the largest component)\n"
    )


def test_stage4_reduced(pipeline):
    pagerank = (
        "2 components; largest 10 of 13 nodes (76.9%); converged in 169"
        " iterations, change 9.4e-13\n"
    )
    assert pipeline["stage4 reduced"] == (
        0,
        "reduced graph: 4 films with a credited cast, 9 actors, 11 credits\n"
        "reduced core: 4 films, 9 actors\n"
        + _puzzles("actor puzzles inside the core", 14, 8)
        + _puzzles("actor puzzles through any film", 14, 8)
        + _puzzles("film puzzles through any actor", 2, 1)
        + _dominance("100.0%")
        + _leaders(
            [
                ("Three", 7),
                ("Four", 5),
                ("Five", 5),
                ("Six", 5),
                ("Seven", 5),
                ("One", 3),
                ("Two", 3),
                ("Eleven", 2),
                ("Twelve", 2),
            ]
        )
        + "PageRank reduced: "
        + pagerank
        + _auc("reduced", "0.25", 2)
        + "PageRank billing: "
        + pagerank
        + _auc("billing", "0.25", 2)
        + "PageRank outward: "
        + pagerank
        + _auc("outward", "0.25", 2),
        "",
    )


def test_stage4_full(pipeline):
    full = (
        "2 components; largest 16 of 19 nodes (84.2%); converged in 166"
        " iterations, change 9.6e-13\n"
    )
    assert (
        pipeline["stage4 full"]
        == (
            0,
            "full graph: 7 films with a credited cast, 12 actors, 17 credits\n"
            "core: 6 films, 12 actors\n"
            + _puzzles("actor puzzles inside the core", 20, 15)
            + _puzzles("actor puzzles through any film", 21, 17)
            + _puzzles("film puzzles through any actor", 4, 3)
            # The top 10 carry 120 of the 122 pairs.
            + _dominance("98.4%")
            + _leaders(
                [
                    ("Three", 8),
                    ("Four", 7),
                    ("Five", 6),
                    ("Six", 6),
                    ("Seven", 6),
                    ("Eight", 6),
                    ("One", 4),
                    ("Two", 3),
                    ("Nine", 2),
                    ("Ten", 2),
                    ("Eleven", 2),
                    ("Twelve", 2),
                ]
            )
            + "PageRank full: "
            + full
            + _auc("full", "0.50", 1)
            + "PageRank core: 2 components; largest 14 of 17 nodes (82.4%); converged"
            " in 167 iterations, change 9.3e-13\n"
            + _auc("core", "0.25", 2)
            + "PageRank billing: "
            + full
            + _auc("billing", "0.50", 1)
            + "PageRank outward: "
            + full
            + _auc("outward", "0.50", 1),
            "",
        )
    )


def test_core_graph(pipeline):
    # Reduced: F1, F2, F8 (F9 has no label). Full: F1 to F4 and F8, A1 to A9,
    # A11 and A12.
    d = pipeline["directory"]
    assert pipeline["core_graph reduced"] == (
        0,
        f"reduced core: 3 films, 9 actors and 10 credits saved to {d / 'r.json'}\n",
        "",
    )
    assert pipeline["core_graph full"] == (
        0,
        f"full core: 5 films, 11 actors and 14 credits saved to {d / 'f.json'}\n",
        "",
    )


def test_stage1_in_parallel_reads_the_same(dump, tmp_path):
    code, out, err = _run(
        commands.load_from_dump,
        "--dump",
        dump,
        "--db",
        tmp_path / "p.db",
        "--workers",
        "1",
    )
    assert (code, err) == (0, "")
    assert _masked(out).splitlines()[-1] == (
        "end of the dump: read lines 1 to 30, kept 28, 38 records, Ns"
    )


def test_stage1_resumes_after_a_finished_dump(pipeline, dump):
    db = pipeline["directory"] / "demo.db"
    code, out, err = _run(
        commands.load_from_dump, "--dump", dump, "--db", db, "--workers", "0"
    )
    assert (code, err) == (0, "")
    assert _masked(out).startswith("resuming after line 30\n")


# Refusals. Each exits 2 and explains itself on stderr.


def test_stage1_refuses_another_dump(pipeline, tmp_path):
    other = tmp_path / "other.json.bz2"
    other.write_bytes(bz2.compress(b"".join(dump_lines())))
    db = pipeline["directory"] / "demo.db"
    code, out, err = _run(
        commands.load_from_dump, "--dump", other, "--db", db, "--workers", "0"
    )
    assert (code, out) == (2, "")
    assert err.startswith("refused: ")


@pytest.mark.parametrize(
    "command, message",
    [
        (commands.decide_kind, "does not exist; run stage 1 first"),
        (commands.choose_core, "does not exist; run stage 1 first"),
        (commands.measure_core, "does not exist; run stage 1 first"),
    ],
    ids=["stage2", "stage3", "stage4"],
)
def test_later_stages_refuse_a_missing_database(tmp_path, command, message):
    db = tmp_path / "missing.db"
    assert _run(command, "--db", db) == (2, "", f"refused: {db} {message}\n")
    assert not db.exists()


def test_core_graph_refuses_a_missing_database(tmp_path):
    db = tmp_path / "missing.db"
    assert _run(
        commands.build_professional_graph, "--db", db, "--out", tmp_path / "g.json"
    ) == (
        2,
        "",
        f"refused: {db} does not exist\n",
    )


def test_core_graph_refuses_to_overwrite(pipeline):
    d = pipeline["directory"]
    out = d / "r.json"
    assert _run(
        commands.build_professional_graph, "--db", d / "demo.db", "--out", out
    ) == (
        2,
        "",
        f"refused: {out} exists\n",
    )


@pytest.fixture(scope="module")
def stages(tmp_path_factory, dump):
    """Databases stopped after stage 1, stage 2, and stage 3 without reduction."""
    d = tmp_path_factory.mktemp("stages")
    paths = {}
    for name in ("stage1", "stage2", "core"):
        db = d / f"{name}.db"
        _run(commands.load_from_dump, "--dump", dump, "--db", db, "--workers", "0")
        paths[name] = db
    for name in ("stage2", "core"):
        conn = store.connect(paths[name])
        films.build(conn, films.load_exclusions(directories.test_data(EXCLUSIONS)))
        if name == "core":
            core.build(conn, core.load_categories(directories.test_data(CATEGORIES)))
        conn.commit()
        conn.close()
    return paths


def test_stage3_refuses_before_stage2(stages):
    db = stages["stage1"]
    assert _run(commands.choose_core, "--db", db) == (
        2,
        "",
        f"refused: {db} has no films; run stage 2 first\n",
    )


def test_stage4_refuses_before_stage3(stages):
    db = stages["stage2"]
    assert _run(commands.measure_core, "--db", db) == (
        2,
        "",
        f"refused: {db} has no core; run stage 3 first\n",
    )


def test_stage4_reduced_refuses_without_a_reduced_core(stages):
    db = stages["core"]
    assert _run(commands.measure_core, "--db", db, "--reduced") == (
        2,
        "",
        f"refused: {db} has no reduced core; run stage 3 from 0.3.6\n",
    )


@pytest.mark.parametrize(
    "full, need",
    [(False, "reduced core; run stage 3 from 0.3.6"), (True, "core; run stage 3")],
    ids=["reduced", "full"],
)
def test_core_graph_refuses_without_its_core(stages, tmp_path, full, need):
    db = stages["core"] if not full else stages["stage2"]
    args = ["--db", db, "--out", tmp_path / "g.json"] + (["--full"] if full else [])
    assert _run(commands.build_professional_graph, *args) == (
        2,
        "",
        f"refused: {db} has no {need}\n",
    )


def test_stage3_refuses_a_top_billed_below_1(stages):
    code, out, err = _run(
        commands.choose_core, "--db", stages["core"], "--top-billed", "0"
    )
    assert (code, out) == (2, "")
    assert err.endswith("error: --top-billed must be at least 1\n")


def test_stage4_refuses_marks_without_a_key(pipeline):
    db = pipeline["directory"] / "demo.db"
    marks = directories.test_data(MARKS["--actors-marks"])
    code, out, err = _run(commands.measure_core, "--db", db, "--actors-marks", marks)
    assert (code, out) == (2, "")
    assert err.endswith("error: --actors-marks and --actors-key go together\n")


# The commands that read the core for marking and for asking models.


def _asking_args(db, tmp_path):
    return ["--db", db, "--sheets", tmp_path, "--out", tmp_path / "out"] + [
        "--model",
        "m",
    ]


@pytest.mark.parametrize(
    "command",
    [commands.familiarity, commands.evidence],
    ids=["familiarity", "evidence"],
)
def test_asking_refuses_a_missing_database(tmp_path, command):
    db = tmp_path / "missing.db"
    assert _run(command, *_asking_args(db, tmp_path)) == (
        2,
        "",
        f"refused: {db} does not exist\n",
    )


@pytest.mark.parametrize(
    "command",
    [commands.familiarity, commands.evidence],
    ids=["familiarity", "evidence"],
)
def test_asking_refuses_a_database_without_credits(stages, tmp_path, command):
    db = stages["stage2"]
    assert _run(command, *_asking_args(db, tmp_path)) == (
        2,
        "",
        f"refused: {db} has no core; run stage 3 first\n",
    )


def test_fame_sheets_refuses_a_missing_database(tmp_path):
    db = tmp_path / "missing.db"
    assert _run(commands.fame_sheets, "--db", db, "--out", tmp_path / "out") == (
        2,
        "",
        f"refused: {db} does not exist\n",
    )


def test_fame_sheets_refuses_a_database_without_a_core(stages, tmp_path):
    db = stages["stage2"]
    assert _run(commands.fame_sheets, "--db", db, "--out", tmp_path / "out") == (
        2,
        "",
        f"refused: {db} has no core; run stage 3 first\n",
    )


@pytest.mark.parametrize(
    "command", [commands.decide_kind, commands.choose_core], ids=["stage2", "stage3"]
)
def test_later_stages_refuse_an_older_database(tmp_path, command):
    db = tmp_path / "older.db"
    conn = store.connect(db)
    conn.execute("DROP TABLE work_genres")
    conn.close()
    code, out, err = _run(command, "--db", db)
    assert (code, out) == (2, "")
    assert err.startswith("refused: ")
    assert "work_genres" in err


def test_stage1_refuses_an_older_database(tmp_path, dump):
    db = tmp_path / "older.db"
    conn = store.connect(db)
    conn.execute("DROP TABLE work_genres")
    conn.close()
    code, out, err = _run(
        commands.load_from_dump, "--dump", dump, "--db", db, "--workers", "0"
    )
    assert (code, out) == (2, "")
    assert err.startswith("refused: ")
    assert "work_genres" in err
