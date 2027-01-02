"""Compare each model's answers with one marker's marks. See README.md."""

import argparse
import csv
import sys
from pathlib import Path

from wikidata_cinema_graph import familiarity as familiarity_


def main(argv=None) -> int:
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
        **familiarity_.read_marks(args.actors_marks, "actor"),
        **familiarity_.read_marks(args.films_marks, "film"),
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


if __name__ == "__main__":
    sys.exit(main())
