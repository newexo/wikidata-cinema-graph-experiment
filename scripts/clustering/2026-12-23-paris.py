"""GEN-398 follow-up: Paris hierarchical clusters of the full credit graph's largest
component, cut into a chosen number of clusters, against language and decade.
Leiden at resolution 1.0 on the same component, for comparison.

Usage: python -I paris.py WIKIDATA_DB MARKS_DIR OUT_NPZ K [K ...]
"""

import csv
import math
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from sknetwork.clustering import Leiden
from sknetwork.hierarchy import Paris, cut_straight

from wikidata_cinema_graph import stage4

db, marks_dir, out = sys.argv[1:4]
ks = [int(k) for k in sys.argv[4:]]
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

# Largest connected component of the bipartite graph.
B = g.incidence.T.tocsr().astype(np.float64)  # films x people
nf, npl = B.shape
A = sp.bmat([[None, B], [B.T, None]]).tocsr()
ncomp, comp = connected_components(A, directed=False)
big = np.argmax(np.bincount(comp))
fkeep = np.flatnonzero(comp[:nf] == big)
pkeep = np.flatnonzero(comp[nf:] == big)
Bc = B[fkeep][:, pkeep].tocsr()
films = [g.films[i] for i in fkeep]
people = [g.people[i] for i in pkeep]
print(f"graph: {nf:,} films, {npl:,} actors, {B.nnz:,} credits, {ncomp:,} components")
print(
    f"largest component: {len(films):,} films ({len(films) / nf:.0%}), "
    f"{len(people):,} actors ({len(people) / npl:.0%}), {Bc.nnz:,} credits"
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


# The database has no labels for languages; these are their Wikidata items' names.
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


def label(q):
    return LANG.get(q) or names.get(q) or q


marks = {}
for which in ("reduced", "full-graph"):
    b = f"{marks_dir}/2026-12-21-{which}-top-pagerank-actors"
    key = {r["number"]: r["qid"] for r in csv.DictReader(open(f"{b}-key.csv"))}
    for r in list(csv.reader(open(f"{b}-marks-reuben-brasher.csv")))[1:]:
        marks[key[r[0]]] = int(r[-1].strip().lower() == "y")
pidx = {p: i for i, p in enumerate(people)}
have_l = [i for i, w in enumerate(films) if w in lang]
have_d = [i for i, w in enumerate(films) if w in decade]
ll = [lang[films[i]] for i in have_l]
dd = [decade[films[i]] for i in have_d]
print(
    f"in the component: {len(have_l):,} films with a language, "
    f"{len(have_d):,} with a year; "
    f"one cluster purity: language {Counter(ll).most_common(1)[0][1] / len(ll):.2f}, "
    f"decade {Counter(dd).most_common(1)[0][1] / len(dd):.2f}"
)


def report(name, fl, pl, show=12):
    sizes = Counter(fl)
    cl = [fl[i] for i in have_l]
    cd = [fl[i] for i in have_d]
    rng = np.random.default_rng(398)
    print(f"\n== {name}: {len(sizes):,} film clusters")
    print(
        f"language: NMI {nmi(cl, ll):.2f} "
        f"(shuffled {nmi(list(rng.permutation(cl)), ll):.2f}), "
        f"purity {purity(cl, ll):.2f}"
    )
    print(
        f"decade:   NMI {nmi(cd, dd):.2f} "
        f"(shuffled {nmi(list(rng.permutation(cd)), dd):.2f}), "
        f"purity {purity(cd, dd):.2f}"
    )
    psizes = Counter(pl)
    tab = defaultdict(lambda: [0, 0])
    for p, v in marks.items():
        if p in pidx:
            tab[pl[pidx[p]]][v] += 1
    print(
        "cluster  films  actors  English  top languages  median decade  "
        "marked: recognised, not"
    )
    for c, n in sizes.most_common(show):
        members = np.flatnonzero(fl == c)
        ls = Counter(lang[films[i]] for i in members if films[i] in lang)
        tot = max(1, sum(ls.values()))
        top = ", ".join(f"{label(q)} {k / tot:.0%}" for q, k in ls.most_common(3))
        ds = [decade[films[i]] for i in members if films[i] in decade]
        no, yes = tab[c]
        print(
            f"  {c:4d} {n:7,} {psizes[c]:7,}  {ls.get('Q1860', 0) / tot:4.0%}  {top}  "
            f"{int(np.median(ds)) if ds else '-'}  {yes} {no}"
        )
    rest = [c for c in tab if c not in dict(sizes.most_common(show))]
    if rest:
        print(
            f"  other clusters: marked {sum(tab[c][1] for c in rest)} recognised, "
            f"{sum(tab[c][0] for c in rest)} not"
        )


saved = {"films": np.array(films), "people": np.array(people)}
t = time.time()
paris = Paris()
paris.fit(Bc, force_bipartite=True)
dendrogram = paris.dendrogram_full_
print(f"\nParis: {time.time() - t:.0f} s")
for k in ks:
    labels = cut_straight(dendrogram, n_clusters=k)
    fl, pl = labels[: len(films)], labels[len(films) :]
    report(f"Paris, {k} clusters", fl, pl)
    saved[f"paris{k}_films"], saved[f"paris{k}_people"] = fl, pl

t = time.time()
leiden = Leiden(resolution=1.0, random_state=398, sort_clusters=True)
leiden.fit(Bc, force_bipartite=True)
print(f"\nLeiden: {time.time() - t:.0f} s")
report("Leiden, resolution 1.0", leiden.labels_row_, leiden.labels_col_)
saved["leiden_films"], saved["leiden_people"] = leiden.labels_row_, leiden.labels_col_
np.savez_compressed(out, **saved)
