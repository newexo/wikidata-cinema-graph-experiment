"""GEN-398 follow-up: a three-arm blind marking sheet from Leiden clusters of
the component containing Kevin Bacon, merged into 17 groups.

Leiden (resolution 1.0, seed 398) clusters films and actors together. Its large
clusters (at least MIN_FILMS films) are joined by the credits between them and
merged greedily, one pair at a time, by Paris's rule: the pair with the largest
w_ij / (w_i * w_j). Each small cluster then joins the group it shares the most
credits with.

The sheet: at 17 groups, English divides into an old group (median decade 1930s)
and a modern one (2000s). 34 actors are drawn at random from the top 1,000 of the
modern group by full-graph PageRank, 33 from the old group's, and 33 controls from
the whole component's top 1,000, shuffled together. Excluded: Brahmanandam,
Matsunosuke Onoe, actors without a label, and every actor on an earlier
marking sheet.

Usage: python -I merge.py WIKIDATA_DB MARKS_DIR OUT_DIR
"""

import csv
import glob
import math
import os
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from sknetwork.clustering import Leiden

from wikidata_cinema_graph import stage4

BACON = "Q3454165"
EXCLUDE = {"Q3765029": "Brahmanandam", "Q1037179": "Matsunosuke Onoe"}
MIN_FILMS, KS, POOL, SEED = 1000, (17,), 1000, 398
DRAWS = {"modern English": 34, "old English": 33, "control": 33}
LANG = {
    "Q1860": "English",
    "Q1321": "Spanish",
    "Q188": "German",
    "Q150": "French",
    "Q652": "Italian",
    "Q7737": "Russian",
    "Q1568": "Hindi",
    "Q5287": "Japanese",
    "Q5885": "Tamil",
    "Q36236": "Malayalam",
    "Q9176": "Korean",
    "Q9027": "Swedish",
}

db, marks_dir, out_dir = sys.argv[1:4]
conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
names = dict(conn.execute("SELECT qid, label FROM names"))
g = stage4.load(conn)
lang = dict(
    conn.execute("SELECT work, language FROM work_languages WHERE position = 0")
)
YEAR = re.compile(r"^([+-]\d+)-")
years = defaultdict(list)
for w, t in conn.execute("SELECT work, time FROM work_dates"):
    if m := YEAR.match(t):
        years[w].append(int(m.group(1)))
decade = {w: min(ys) // 10 * 10 for w, ys in years.items()}

# The connected component containing Kevin Bacon.
B = g.incidence.T.tocsr().astype(np.float64)  # films x people
nf = B.shape[0]
_, comp = connected_components(
    sp.bmat([[None, B], [B.T, None]]).tocsr(), directed=False
)
bacon = comp[nf + g.people.index(BACON)]
fkeep = np.flatnonzero(comp[:nf] == bacon)
pkeep = np.flatnonzero(comp[nf:] == bacon)
Bc = B[fkeep][:, pkeep].tocsr()
films = [g.films[i] for i in fkeep]
people = [g.people[i] for i in pkeep]
print(
    f"Kevin Bacon's component: {len(films):,} of {nf:,} films, "
    f"{len(people):,} of {B.shape[1]:,} actors, {Bc.nnz:,} credits"
)


def nmi(a, b):
    n = len(a)
    ca, cb, cab = Counter(a), Counter(b), Counter(zip(a, b))

    def h(c):
        return -sum(v / n * math.log(v / n) for v in c.values())

    mi = sum(v / n * math.log(v * n / (ca[x] * cb[y])) for (x, y), v in cab.items())
    return 2 * mi / (h(ca) + h(cb))


def purity(clusters, labels):
    by = defaultdict(Counter)
    for c, label in zip(clusters, labels):
        by[c][label] += 1
    return sum(c.most_common(1)[0][1] for c in by.values()) / len(labels)


marks = {}
for which in ("reduced", "full-graph"):
    b = f"{marks_dir}/2026-12-21-{which}-top-pagerank-actors"
    key = {r["number"]: r["qid"] for r in csv.DictReader(open(f"{b}-key.csv"))}
    for r in list(csv.reader(open(f"{b}-marks-reuben-brasher.csv")))[1:]:
        marks[key[r[0]]] = int(r[-1].strip().lower() == "y")
# Every actor on any earlier sheet: a column of QIDs in any fame-marking CSV.
earlier = set()
for path in glob.glob(f"{marks_dir}/*.csv"):
    for row in csv.reader(open(path, newline="")):
        earlier |= {x for x in row if re.fullmatch(r"Q\d+", x)}
pidx = {p: i for i, p in enumerate(people)}
have_l = [i for i, w in enumerate(films) if w in lang]
have_d = [i for i, w in enumerate(films) if w in decade]
ll = [lang[films[i]] for i in have_l]
dd = [decade[films[i]] for i in have_d]


def describe(name, fl, pl, show=12):
    sizes = Counter(fl)
    cl = [fl[i] for i in have_l]
    cd = [fl[i] for i in have_d]
    rng = np.random.default_rng(SEED)
    print(f"\n== {name}: {len(sizes):,} film clusters")
    print(
        f"language: NMI {nmi(cl, ll):.2f} "
        f"(shuffled {nmi(list(rng.permutation(cl)), ll):.2f}), "
        f"purity {purity(cl, ll):.2f} "
        f"(one cluster {Counter(ll).most_common(1)[0][1] / len(ll):.2f})"
    )
    print(
        f"decade:   NMI {nmi(cd, dd):.2f} "
        f"(shuffled {nmi(list(rng.permutation(cd)), dd):.2f}), "
        f"purity {purity(cd, dd):.2f} "
        f"(one cluster {Counter(dd).most_common(1)[0][1] / len(dd):.2f})"
    )
    psizes = Counter(pl)
    tab = defaultdict(lambda: [0, 0])
    for p, v in marks.items():
        if p in pidx:
            tab[pl[pidx[p]]][v] += 1
    print(
        "  group    films  actors  English  top languages  median decade  "
        "marked: recognised, not"
    )
    for c, n in sizes.most_common(show):
        members = np.flatnonzero(fl == c)
        ls = Counter(lang[films[i]] for i in members if films[i] in lang)
        tot = max(1, sum(ls.values()))
        top = ", ".join(f"{LANG.get(q, q)} {k / tot:.0%}" for q, k in ls.most_common(3))
        ds = [decade[films[i]] for i in members if films[i] in decade]
        no, yes = tab[c]
        print(
            f"  {c:5} {n:8,} {psizes[c]:7,}  {ls.get('Q1860', 0) / tot:5.0%}   {top}   "
            f"{int(np.median(ds)) if ds else '-'}   {yes} {no}"
        )


# Leiden on the component.
leiden = Leiden(resolution=1.0, random_state=SEED, sort_clusters=True)
leiden.fit(Bc, force_bipartite=True)
lf, lp = leiden.labels_row_, leiden.labels_col_
describe("Leiden, resolution 1.0", lf, lp)

# Credits between Leiden clusters: films of cluster i with actors of cluster j.
nc = int(max(lf.max(), lp.max())) + 1
Pf = sp.csr_matrix((np.ones(len(lf)), (np.arange(len(lf)), lf)), shape=(len(lf), nc))
Pp = sp.csr_matrix((np.ones(len(lp)), (np.arange(len(lp)), lp)), shape=(len(lp), nc))
M = (Pf.T @ Bc @ Pp).toarray()
W = M + M.T  # symmetric; the diagonal holds credits inside a cluster, twice
film_counts = np.bincount(lf, minlength=nc)
large = [c for c in range(nc) if film_counts[c] >= MIN_FILMS]
print(
    f"\n{len(large)} large clusters (at least {MIN_FILMS:,} films) hold "
    f"{film_counts[large].sum() / len(lf):.0%} of the component's films"
)


def cname(c):
    members = np.flatnonzero(lf == c)
    ls = Counter(lang[films[i]] for i in members if films[i] in lang)
    q, k = ls.most_common(1)[0]
    ds = [decade[films[i]] for i in members if films[i] in decade]
    return f"{LANG.get(q, q)} {k / sum(ls.values()):.0%}, {int(np.median(ds))}s"


# Greedy merging by Paris's rule among the large clusters.
groups = {c: [c] for c in large}
weight = {c: W[c].sum() for c in large}
between = {(a, b): W[a, b] for a in large for b in large if a < b}
print("merges, closest first:")
step, assignment = 0, {}
while len(groups) > 1:
    keys = sorted(groups)
    a, b = max(
        ((x, y) for i, x in enumerate(keys) for y in keys[i + 1 :]),
        key=lambda xy: between[xy] / (weight[xy[0]] * weight[xy[1]]),
    )
    step += 1
    0 and print(
        f"  {step:2}. [{'; '.join(cname(c) for c in groups[a])}] + "
        f"[{'; '.join(cname(c) for c in groups[b])}]"
    )
    groups[a] += groups.pop(b)
    weight[a] += weight.pop(b)
    for x in groups:
        if x != a:
            lo, hi = min(a, x), max(a, x)
            between[(lo, hi)] = between.get((lo, hi), 0) + between.get(
                (min(b, x), max(b, x)), 0
            )
    if len(groups) in KS:
        assignment[len(groups)] = {
            c: gi
            for gi, cs in enumerate(sorted(groups.values(), key=len, reverse=True))
            for c in cs
        }
        print(f"      -> {len(groups)} groups")

saved = {}
for k in KS:
    big = assignment[k]
    # Each small cluster joins the group it shares the most credits with.
    to = {}
    for c in range(nc):
        if c in big:
            to[c] = big[c]
        else:
            score = defaultdict(float)
            for d, gi in big.items():
                score[gi] += W[c, d]
            to[c] = max(score, key=score.get) if score else -1
    fl = np.array([to[c] for c in lf])
    pl = np.array([to[c] for c in lp])
    describe(f"{k} groups", fl, pl)
    saved[k] = (fl, pl)

# The two English groups at 17.
fl, pl = saved[17]
eng = {}
for gi in set(fl):
    members = np.flatnonzero(fl == gi)
    ls = [lang[films[i]] for i in members if films[i] in lang]
    ds = [decade[films[i]] for i in members if films[i] in decade]
    eng[gi] = (
        sum(x == "Q1860" for x in ls) / max(1, len(ls)),
        len(members),
        int(np.median(ds)),
    )
english = [gi for gi, (e, n, d) in eng.items() if e >= 0.9 and n >= 5000]
assert len(english) == 2, english
old, modern = sorted(english, key=lambda gi: eng[gi][2])
for name, gi in (("old English", old), ("modern English", modern)):
    e, n, d = eng[gi]
    print(f"{name}: group {gi}, {n:,} films, {e:.0%} English, median decade {d}s")
pr = stage4.pagerank(g.cast)
print(f"full-graph PageRank: {pr.iterations} iterations, change {pr.change:.1e}")


def eligible(p):
    return p not in EXCLUDE and p not in earlier and names.get(p)


ranked = sorted(
    (p for p in people if ("actor", p) in pr.scores),
    key=lambda p: -pr.scores[("actor", p)],
)
pools = {
    "modern English": [p for p in ranked if pl[pidx[p]] == modern and eligible(p)][
        :POOL
    ],
    "old English": [p for p in ranked if pl[pidx[p]] == old and eligible(p)][:POOL],
    "control": [p for p in ranked if eligible(p)][:POOL],
}
rng = random.Random(SEED)
drawn, rows = set(), []
for arm, n in DRAWS.items():
    picks = rng.sample([p for p in pools[arm] if p not in drawn], n)
    drawn |= set(picks)
    rows += [(p, arm) for p in picks]
ctl = [p for p, a in rows if a == "control"]
print(
    "pools:",
    {a: len(v) for a, v in pools.items()},
    "| controls in modern English",
    sum(pl[pidx[p]] == modern for p in ctl),
    "in old English",
    sum(pl[pidx[p]] == old for p in ctl),
)
rank = {p: i + 1 for i, p in enumerate(ranked)}
for arm in DRAWS:
    rs = sorted(rank[p] for p, a in rows if a == arm)
    print(
        f"{arm}: full-graph ranks median {int(np.median(rs))}, range {rs[0]}-{rs[-1]}"
    )
rng.shuffle(rows)
os.makedirs(out_dir, exist_ok=True)
with open(f"{out_dir}/sheet.csv", "x", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["number", "name", "recognise as an actor (y/n)"])
    for n, (p, _) in enumerate(rows, 1):
        w.writerow([n, names[p], ""])
with open(f"{out_dir}/key.csv", "x", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["number", "qid", "arm", "full_graph_rank"])
    for n, (p, arm) in enumerate(rows, 1):
        w.writerow([n, p, arm, rank[p]])
assert not EXCLUDE.keys() & drawn and not earlier & drawn and len(drawn) == len(rows)
print(
    "excluded present in the component:", {q: EXCLUDE[q] for q in EXCLUDE if q in pidx}
)
