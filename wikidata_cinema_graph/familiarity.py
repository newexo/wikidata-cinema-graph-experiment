"""Ask local models whether they recognise the fame sheets' items. See README.md.

Each item is asked about on its own: whether the model recognises it, and after
a yes, to name a film the actor appeared in or an actor in the film. The name is
checked against the core's credits. Made-up decoys, matching no label in the
database, measure how often a model says yes to something that does not exist.
"""

import csv
import json
import random
import re
import sqlite3
import unicodedata
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SEED = 20261219
DECOYS = 50
URL = "http://localhost:11434/api/chat"
TOKENS = 40
EVIDENCE_TOKENS = 80
EVIDENCE_COLUMNS = ["kind", "number", "qid", "shown", "answer", "named", "verified"]
COLUMNS = ["kind", "number", "qid", "shown", "answer", "yes", "followup", "verified"]

HONORIFICS = {
    "Miss", "Mr", "Mrs", "Ms", "Sir", "Dame", "Dr", "Lady", "Lord",
    "Brother", "Sister", "Father", "Mother", "Saint", "King", "Queen",
}  # fmt: skip
STOP = {
    "the", "a", "an", "of", "in", "on", "at", "to", "and", "for", "with",
    "from", "is", "le", "la", "les", "el", "der", "die", "das", "de",
}  # fmt: skip


class TooFew(Exception):
    """The core cannot give as many distinct decoys as were asked for."""


@dataclass(frozen=True)
class Item:
    kind: str  # "actor" or "film"
    number: str  # the sheet's row number, or d1, d2, ... for a decoy
    qid: str  # empty for a decoy
    text: str
    year: str

    @property
    def shown(self) -> str:
        return f"{self.text} ({self.year})" if self.year else self.text


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"^(the|a|an) ", "", s.strip())
    return re.sub(r"\s+", " ", s).strip()


def matches(answer: str, candidates: list[str]) -> bool:
    """Whether an answer names one of the candidates, loosely."""
    a = norm(answer)
    if len(a) < 3:
        return False
    for c in map(norm, candidates):
        if len(c) >= 3 and (
            a == c or (len(c) >= 6 and c in a) or (len(a) >= 6 and a in c)
        ):
            return True
    return False


def parse_yes(answer: str) -> bool | None:
    words = re.findall(r"[a-z]+", answer.lower())
    if not words:
        return None
    return {"yes": True, "no": False}.get(words[0])


def _two_words(conn: sqlite3.Connection, sql: str) -> list[str]:
    return [x for (x,) in conn.execute(sql) if x and len(x.split()) == 2]


def decoys(
    conn: sqlite3.Connection, years: list[int], seed: int = SEED, count: int = DECOYS
) -> tuple[list[str], list[tuple[str, str]]]:
    """Made-up actors and films, matching no label in the database.

    An actor joins a first name and a surname of two-word core actors; a film
    joins the first word of one two-word core title to the second of another,
    with a year drawn from ``years``. Actors are drawn first, then films, from
    one generator.
    """
    labels = {
        norm(x)
        for (x,) in conn.execute("SELECT label FROM names WHERE label IS NOT NULL")
    }
    people = sorted(
        p
        for p in _two_words(
            conn, "SELECT n.label FROM core_actors c JOIN names n ON n.qid = c.person"
        )
        if p.isascii()
    )
    firsts = sorted(
        {p.split()[0] for p in people}
        - HONORIFICS
        - {p.split()[0] for p in people if not p.split()[0].isalpha()}
    )
    lasts = sorted({p.split()[1] for p in people})
    pairs = sorted(
        {
            tuple(t.split())
            for t in _two_words(
                conn, "SELECT n.label FROM core_films c JOIN names n ON n.qid = c.work"
            )
            if all(
                w.isalpha() and w[0].isupper() and w.lower() not in STOP
                for w in t.split()
            )
        }
    )
    rng = random.Random(seed)
    tries = 1000 * count
    actors: list[str] = []
    while len(actors) < count:
        tries -= 1
        if tries < 0 or not firsts or not lasts:
            raise TooFew(f"only {len(actors)} decoy actors could be made")
        name = f"{rng.choice(firsts)} {rng.choice(lasts)}"
        if norm(name) not in labels and name not in actors:
            actors.append(name)
    films: list[tuple[str, str]] = []
    while len(films) < count:
        tries -= 1
        if tries < 0 or len(pairs) < 2:
            raise TooFew(f"only {len(films)} decoy films could be made")
        (a, _), (_, b) = rng.sample(pairs, 2)
        title = f"{a} {b}"
        if norm(title) not in labels and title not in [t for t, _ in films]:
            films.append((title, str(rng.choice(years))))
    return actors, films


def _read(path: Path) -> list[list[str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))[1:]


def items(
    conn: sqlite3.Connection,
    directory: Path,
    prefix: str = "",
    seed: int = SEED,
    count: int = DECOYS,
) -> list[Item]:
    """The sheets' actors, their decoys, the sheets' films and theirs."""
    directory = Path(directory)
    actors = _read(directory / f"{prefix}actors-sheet.csv")
    films = _read(directory / f"{prefix}films-sheet.csv")
    akey = dict(_read(directory / f"{prefix}actors-key.csv"))
    fkey = dict(_read(directory / f"{prefix}films-key.csv"))
    years = [int(y) for (_, _, y, _) in films if y.isdigit()]
    fake_actors, fake_films = decoys(conn, years, seed, count)
    return (
        [Item("actor", n, akey[n], name, "") for n, name, _ in actors]
        + [Item("actor", f"d{i}", "", x, "") for i, x in enumerate(fake_actors, 1)]
        + [Item("film", n, fkey[n], title, year) for n, title, year, _ in films]
        + [Item("film", f"d{i}", "", t, y) for i, (t, y) in enumerate(fake_films, 1)]
    )


def questions(item: Item) -> tuple[str, str]:
    """The yes/no question, and the follow-up asked after a yes."""
    if item.kind == "actor":
        return (
            f"Do you recognise {item.shown} as an actor? Answer only yes or no.",
            f"Name one film in which the actor {item.shown} appeared."
            " Answer with the film's title only.",
        )
    return (
        f"Do you recognise the film {item.shown}? Answer only yes or no.",
        f"Name one actor who appeared in the film {item.shown}."
        " Answer with the actor's name only.",
    )


def _credited(conn: sqlite3.Connection, item: Item) -> list[str]:
    if item.kind == "actor":
        sql = (
            "SELECT n.label FROM credits c JOIN names n ON n.qid = c.work"
            " WHERE c.person = ?"
        )
    else:
        sql = (
            "SELECT n.label FROM credits c JOIN names n ON n.qid = c.person"
            " WHERE c.work = ?"
        )
    return [x for (x,) in conn.execute(sql, (item.qid,)) if x]


def run(conn: sqlite3.Connection, ask, all_items: list[Item], path: Path) -> None:
    """Ask about each item not already in ``path``, appending a row per item."""
    path = Path(path)
    done = set()
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            done = {(r["kind"], r["number"]) for r in csv.DictReader(f)}
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(COLUMNS)
        for item in all_items:
            if (item.kind, item.number) in done:
                continue
            question, followup = questions(item)
            answer = ask(question)
            yes = parse_yes(answer)
            follow, verified = "", ""
            if yes:
                follow = ask(followup)
                first = follow.splitlines()[0].strip(" *\"'.") if follow else ""
                verified = int(bool(item.qid) and matches(first, _credited(conn, item)))
            w.writerow(
                [item.kind, item.number, item.qid, item.shown, answer,
                 "" if yes is None else int(yes), follow, verified]
            )  # fmt: skip
            f.flush()


def ollama(model: str, url: str = URL, num_predict: int = TOKENS):
    """An ask function for one model of the local Ollama server."""
    options = {"temperature": 0, "seed": 0, "num_predict": num_predict}

    def ask(prompt: str) -> str:
        body = json.dumps(
            {
                "model": model,
                "stream": False,
                "options": options,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)["message"]["content"].strip()

    return ask


def evidence_prompt(item: Item) -> str:
    """Evidence question A: up to three films or actors, or unknown."""
    if item.kind == "actor":
        return (
            f"Name up to three films in which the actor {item.shown} appeared. Answer"
            " with the film titles only, one per line. If you don't know this actor,"
            " answer only: unknown"
        )
    return (
        f"Name up to three actors who appeared in the film {item.shown}. Answer with"
        " the actors' names only, one per line. If you don't know this film, answer"
        " only: unknown"
    )


def named(answer: str) -> list[str]:
    """Up to three names from an answer, without list markers, years or unknown."""
    out = []
    for line in answer.splitlines():
        line = re.sub(r"^\s*(\d+[.)]|[-*•])\s*", "", line).strip(" *\"'.")
        line = re.sub(r"\s*\(\d{4}\)\s*$", "", line)
        if line and not line.lower().startswith("unknown"):
            out.append(line)
    return out[:3]


def run_evidence(
    conn: sqlite3.Connection, ask, all_items: list[Item], path: Path
) -> None:
    """Ask question A about each item not already in ``path``, a row per item."""
    path = Path(path)
    done = set()
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            done = {(r["kind"], r["number"]) for r in csv.DictReader(f)}
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(EVIDENCE_COLUMNS)
        for item in all_items:
            if (item.kind, item.number) in done:
                continue
            answer = ask(evidence_prompt(item))
            names = named(answer)
            credited = _credited(conn, item) if item.qid else []
            verified = sum(matches(n, credited) for n in names) if item.qid else 0
            w.writerow(
                [item.kind, item.number, item.qid, item.shown, answer,
                 len(names), verified]
            )  # fmt: skip
            f.flush()


def kappa(a: list[int], b: list[int]) -> float:
    """Cohen's kappa between two lists of 0 and 1; NaN when it is undefined."""
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


@dataclass(frozen=True)
class Summary:
    kind: str
    items: int
    yes: float
    decoy_yes: float
    verified: float
    kappa_yes: float
    kappa_verified: float
    yes_if_marked: float
    yes_if_unmarked: float
    verified_if_marked: float
    verified_if_unmarked: float


def _share(xs: list[int]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def summarise(rows: list[dict], marks: dict[tuple[str, str], int]) -> list[Summary]:
    """Compare one model's rows with a marker's marks, by kind."""
    out = []
    for kind in ("actor", "film"):
        real = [r for r in rows if r["kind"] == kind and r["number"][0] != "d"]
        fake = [r for r in rows if r["kind"] == kind and r["number"][0] == "d"]
        if not real:
            continue
        y = [int(r["yes"] == "1") for r in real]
        v = [int(r["verified"] == "1") for r in real]
        h = [marks[(kind, r["number"])] for r in real]
        out.append(
            Summary(
                kind=kind,
                items=len(real),
                yes=_share(y),
                decoy_yes=_share([int(r["yes"] == "1") for r in fake]),
                verified=_share(v),
                kappa_yes=kappa(y, h),
                kappa_verified=kappa(v, h),
                yes_if_marked=_share([a for a, b in zip(y, h) if b]),
                yes_if_unmarked=_share([a for a, b in zip(y, h) if not b]),
                verified_if_marked=_share([a for a, b in zip(v, h) if b]),
                verified_if_unmarked=_share([a for a, b in zip(v, h) if not b]),
            )
        )
    return out


def auc(scores: list[float], labels: list[int]) -> float:
    """The chance that a labelled item scores above an unlabelled one, ties half."""
    pos = [s for s, x in zip(scores, labels) if x]
    neg = [s for s, x in zip(scores, labels) if not x]
    if not pos or not neg:
        return float("nan")
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


@dataclass(frozen=True)
class EvidenceSummary:
    kind: str
    items: int
    named: float
    decoy_named: float
    verified: float
    graded: float
    auc: float


def summarise_evidence(
    rows: list[dict], marks: dict[tuple[str, str], int]
) -> list[EvidenceSummary]:
    """Compare one model's evidence rows with a marker's marks, by kind."""
    out = []
    for kind in ("actor", "film"):
        real = [r for r in rows if r["kind"] == kind and r["number"][0] != "d"]
        fake = [r for r in rows if r["kind"] == kind and r["number"][0] == "d"]
        if not real:
            continue
        g = [int(r["verified"]) for r in real]
        h = [marks[(kind, r["number"])] for r in real]
        out.append(
            EvidenceSummary(
                kind=kind,
                items=len(real),
                named=_share([int(int(r["named"]) > 0) for r in real]),
                decoy_named=_share([int(int(r["named"]) > 0) for r in fake]),
                verified=_share([int(x > 0) for x in g]),
                graded=sum(g) / len(g),
                auc=auc(g, h),
            )
        )
    return out


def read_marks(path: Path, kind: str) -> dict[tuple[str, str], int]:
    """A marker's marks, by (kind, row number): 1 where the last column is y."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))[1:]
    return {(kind, r[0]): int(r[-1].strip().lower() == "y") for r in rows}
