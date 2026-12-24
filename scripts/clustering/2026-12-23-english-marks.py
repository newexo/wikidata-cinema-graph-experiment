"""GEN-398 follow-up: recognition in each arm of the three-arm English-clusters sheet,
with Fisher's exact test between arms and a Mann-Whitney test of full-graph rank.

Usage: python -I analyse.py MARKS_CSV KEY_CSV
"""

import csv
import sys

import numpy as np
from scipy.stats import fisher_exact, mannwhitneyu

marks = {
    r["number"]: r["recognise as an actor (y/n)"].strip().lower() == "y"
    for r in csv.DictReader(open(sys.argv[1]))
}
names = {r["number"]: r["name"] for r in csv.DictReader(open(sys.argv[1]))}
key = list(csv.DictReader(open(sys.argv[2])))
arms = {}
for r in key:
    arms.setdefault(r["arm"], []).append(
        (marks[r["number"]], int(r["full_graph_rank"]), names[r["number"]])
    )
for arm, xs in arms.items():
    y = sum(m for m, _, _ in xs)
    print(
        f"{arm:15} {y:2d} of {len(xs)} recognised ({y / len(xs):.0%}); "
        f"median overall rank {int(np.median([r for _, r, _ in xs]))}"
    )


def fe(a, b):
    ya, yb = sum(m for m, _, _ in arms[a]), sum(m for m, _, _ in arms[b])
    t = [[ya, len(arms[a]) - ya], [yb, len(arms[b]) - yb]]
    return fisher_exact(t)[1]


for a, b in (
    ("modern English", "control"),
    ("old English", "control"),
    ("modern English", "old English"),
):
    print(f"Fisher exact, {a} vs {b}: p = {fe(a, b):.3f}")
allx = [x for xs in arms.values() for x in xs]
rec = [r for m, r, _ in allx if m]
non = [r for m, r, _ in allx if not m]
print(
    f"overall rank, recognised median {int(np.median(rec))}, "
    f"not {int(np.median(non))}; "
    f"Mann-Whitney p = {mannwhitneyu(rec, non).pvalue:.3f}"
)
for arm, xs in arms.items():
    print(
        f"{arm} recognised:",
        ", ".join(n for m, _, n in sorted(xs, key=lambda x: x[1]) if m),
    )
