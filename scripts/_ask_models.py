"""Shared by familiarity.py and evidence.py: ask local Ollama models about the
fame sheets' items, one CSV of answers per model. Not a command itself."""

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

from wikidata_cinema_graph import familiarity as familiarity_
from wikidata_cinema_graph import preconditions


def ask(argv, description: str, run, num_predict: int) -> int:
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

    preconditions.database(args.db)
    conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        preconditions.table(conn, args.db, "credits", missing="core; run stage 3 first")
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
