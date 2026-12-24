"""GEN-398: Leiden clusters of Wikidata's full credit graph against language and decade.
Usage: python -I cluster.py WIKIDATA_DB MARKS_DIR RESOLUTION [RESOLUTION ...]"""

import csv
import math
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict

import numpy as np
from sknetwork.clustering import Leiden

from wikidata_cinema_graph import stage4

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
db, marks_dir = sys.argv[1:3]
resolutions = [float(r) for r in sys.argv[3:]]
conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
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
print(
    f"graph: {len(g.films):,} films, {len(g.people):,} actors, "
    f"{g.incidence.nnz:,} credits"
)
print(
    f"films with an original language {sum(w in lang for w in g.films):,}, "
    f"with a year {sum(w in decade for w in g.films):,}"
)


def nmi(a, b):
    """Normalised mutual information (arithmetic mean) of two labelings."""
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


# marks: the owner's 2026-12-21 recognition of reduced-core actors
marks = {}
for which in ("reduced", "full-graph"):
    b = f"{marks_dir}/2026-12-21-{which}-top-pagerank-actors"
    key = {r["number"]: r["qid"] for r in csv.DictReader(open(f"{b}-key.csv"))}
    for r in list(csv.reader(open(f"{b}-marks-reuben-brasher.csv")))[1:]:
        marks[key[r[0]]] = int(r[-1].strip().lower() == "y")
pi = {p: i for i, p in enumerate(g.people)}
film_t = g.incidence.T.tocsr()  # films x people
people_t = g.incidence.tocsr()  # people x films

# direct test, no clustering: share of each marked actor's credits in
# English-language films
eng = np.array([lang.get(w) == "Q1860" for w in g.films])


def english_share(p):
    row = people_t[pi[p]].indices
    known = [i for i in row if g.films[i] in lang]
    return (sum(eng[i] for i in known) / len(known)) if known else float("nan")


for y in (1, 0):
    s = [english_share(p) for p, v in marks.items() if v == y and p in pi]
    s = [x for x in s if x == x]
    print(
        f"marked {'recognised' if y else 'not recognised'}: {len(s)} actors, "
        f"median share of credits in English-language films {np.median(s):.2f}, "
        f"mean {np.mean(s):.2f}"
    )

for res in resolutions:
    t = time.time()
    leiden = Leiden(resolution=res, random_state=398, sort_clusters=True)
    leiden.fit(film_t, force_bipartite=True)
    fl, pl = leiden.labels_row_, leiden.labels_col_
    sizes = Counter(fl)
    print(
        f"\n== resolution {res}: {len(sizes):,} film clusters "
        f"in {time.time() - t:.0f} s;"
        f" the 10 largest hold "
        f"{sum(v for _, v in sizes.most_common(10)) / len(fl):.0%} of films"
    )
    have_l = [i for i, w in enumerate(g.films) if w in lang]
    have_d = [i for i, w in enumerate(g.films) if w in decade]
    cl = [fl[i] for i in have_l]
    ll = [lang[g.films[i]] for i in have_l]
    cd = [fl[i] for i in have_d]
    dd = [decade[g.films[i]] for i in have_d]
    rng = np.random.default_rng(398)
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
    print("largest clusters: films, main language and share, median decade")
    for c, n in sizes.most_common(12):
        members = [i for i in range(len(fl)) if fl[i] == c]
        ls = Counter(lang[g.films[i]] for i in members if g.films[i] in lang)
        top, k = ls.most_common(1)[0] if ls else ("-", 0)
        ds = [decade[g.films[i]] for i in members if g.films[i] in decade]
        print(
            f"  {c:4d} {n:7,} {LANG.get(top, top):10} "
            f"{k / max(1, sum(ls.values())):.0%}  "
            f"{int(np.median(ds)) if ds else '-'}"
        )
    # marked actors: is their cluster mainly English-language?
    eng_by_cluster = defaultdict(lambda: [0, 0])
    for i, w in enumerate(g.films):
        if w in lang:
            eng_by_cluster[fl[i]][0] += lang[w] == "Q1860"
            eng_by_cluster[fl[i]][1] += 1
    dec_by = defaultdict(list)
    for i, w in enumerate(g.films):
        if w in decade:
            dec_by[fl[i]].append(decade[w])
    tab = defaultdict(lambda: [0, 0])
    for p, v in marks.items():
        if p in pi:
            tab[pl[pi[p]]][v] += 1
    print(
        "marked actors by cluster: cluster, main language share English, "
        "median decade, recognised, not"
    )
    for c, (no, yes) in sorted(tab.items(), key=lambda kv: -sum(kv[1])):
        e, n = eng_by_cluster[c]
        print(
            f"  {c:4d} English {e / max(1, n):.0%}  "
            f"{int(np.median(dec_by[c])) if dec_by[c] else '-'}  "
            f"{yes:3d} {no:3d}"
        )
    for y in (1, 0):
        s = [eng_by_cluster[pl[pi[p]]] for p, v in marks.items() if v == y and p in pi]
        mostly = sum(1 for e, n in s if n and e / n > 0.5)
        print(
            f"marked {'recognised' if y else 'not recognised'}: "
            f"{mostly} of {len(s)} in a mainly English-language cluster"
        )
