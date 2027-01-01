"""A small synthetic world, written as a Wikidata dump and run through the pipeline.

The award families, film (Q11424), human (Q5), animated film (Q202866) and the
languages are Wikidata's own IDs, because the pipeline names them. Everything
else is invented, in the Q900000 range. Each film and person is there for one
of the cases the pipeline decides on:

- F1: a core film, named in a core category on the film, whose cast has cast
  ordinals (P1545) that reverse the statement order of its first two.
- F2: a core film named only as "for work" on a person's award. Its cast has a
  member with no item (not human), an unlabelled human, and six credited
  actors, so the reduced core's top 5 drops one.
- F3: a core film in French, and F4: a core film with no language, both
  dropped from the reduced core.
- F5: a film in no core category, whose actor A10 holds an honorary award and
  so is a core actor by that award alone.
- F6: an animated film, and F7: a film of a listed class, both excluded.
- F8: a core film whose cast appears nowhere else, a piece apart.
- F9: a core film with no label.
- F10: a core film whose only cast member is unlabelled, so it has no credits.
"""

import bz2
from pathlib import Path

from .. import core, films, reduction, stage1, store
from ..directories import test_data
from ..dump import lines
from .dump_line import line, statement, time_value

FILM = "Q11424"
HUMAN = "Q5"
ANIMATED = "Q202866"
ENGLISH, FRENCH = "Q1860", "Q150"
ACADEMY_AWARDS, BAFTA_FILM_AWARDS = "Q19020", "Q732997"

BEST_PICTURE, HONORARY, BEST_FILM = "Q900001", "Q900002", "Q900003"
LISTED_CLASS = "Q900010"

F1, F2, F3, F4, F5, F6, F7, F8, F9, F10 = (f"Q9001{n:02d}" for n in range(1, 11))
A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12 = (
    f"Q9002{n:02d}" for n in range(1, 13)
)
UNLABELLED = "Q900299"
NOT_HUMAN = "Q900298"  # has no item in the dump

# The synthetic versions of the reviewed lists, in the test data.
EXCLUSIONS = "synthetic/film_class_exclusions.csv"
CATEGORIES = "synthetic/core_award_categories.csv"

NUMBERS = "One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve".split()
PEOPLE = (A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12)
ACTORS = {a: f"Actor {n}" for a, n in zip(PEOPLE, NUMBERS)}


def _cast(*people):
    """Cast statements in order; a (person, ordinal) pair carries a P1545."""
    out = []
    for p in people:
        if isinstance(p, tuple):
            person, ordinal = p
            out.append(statement("P161", person, qualifiers={"P1545": ordinal}))
        else:
            out.append(statement("P161", p))
    return out


def _film(qid, title, cast, *, cls=FILM, language=ENGLISH, year=None, awards=()):
    claims = [statement("P31", cls), *cast]
    if language:
        claims.append(statement("P364", language))
    if year:
        claims.append(statement("P577", time_value(f"+{year}-05-01T00:00:00Z")))
    claims += [statement(prop, award) for prop, award in awards]
    return line(qid, claims, labels={"en": title} if title else None)


def _person(qid, name, awards=()):
    claims = [statement("P31", HUMAN)]
    claims += [
        statement("P166", award, qualifiers={"P1686": work} if work else None)
        for award, work in awards
    ]
    return line(qid, claims, labels={"en": name} if name else None)


def dump_lines() -> list[bytes]:
    """The world as the dump's lines, bracketed as the dump is."""
    nominated = [("P1411", BEST_PICTURE)]
    items = [
        line(BEST_PICTURE, [statement("P361", ACADEMY_AWARDS)]),
        line(HONORARY, [statement("P31", ACADEMY_AWARDS)]),
        line(BEST_FILM, [statement("P31", BAFTA_FILM_AWARDS)]),
        line(ANIMATED, [statement("P279", FILM)]),
        line(LISTED_CLASS, [statement("P279", FILM)]),
        _film(
            F1, "Alpha", _cast((A1, "2"), (A2, "1"), A3), year=1998, awards=nominated
        ),
        _film(F2, "Beta", _cast(A3, A4, NOT_HUMAN, UNLABELLED, A5, A6, A7, A8)),
        _film(F3, "Gamma", _cast(A4, A9), language=FRENCH, awards=nominated),
        _film(F4, "Delta", _cast(A9), language=None, awards=[("P166", BEST_FILM)]),
        _film(F5, "Epsilon", _cast(A1, A10)),
        _film(F6, "Zeta", _cast(A1), cls=ANIMATED, awards=nominated),
        _film(F7, "Eta", _cast(A2), cls=LISTED_CLASS),
        _film(F8, "Theta", _cast(A11, A12), awards=[("P166", BEST_FILM)]),
        _film(F9, None, _cast(A2), awards=nominated),
        _film(F10, "Kappa", _cast(UNLABELLED), awards=nominated),
        _person(UNLABELLED, None),
    ]
    awards = {A3: [(BEST_FILM, F2)], A5: [(HONORARY, None)], A10: [(HONORARY, None)]}
    items += [_person(a, name, awards.get(a, ())) for a, name in ACTORS.items()]
    return [b"[\n", *items, b"]\n"]


def build_demo_database(directory: Path) -> Path:
    """Write the world as a dump in ``directory``, run the pipeline on it through
    the reduced core, and return the database's path."""
    dump = directory / "synthetic.json.bz2"
    dump.write_bytes(bz2.compress(b"".join(dump_lines())))
    path = directory / "demo.db"
    conn = store.connect(path)
    try:
        with lines(dump) as dump_lines_:
            stage1.run(
                dump_lines_, conn, dump_name=dump.name, dump_size=dump.stat().st_size
            )
        films.build(conn, films.load_exclusions(test_data(EXCLUSIONS)))
        core.build(conn, core.load_categories(test_data(CATEGORIES)))
        reduction.build(conn)
    finally:
        conn.close()
    return path
