import json

import pytest

from .. import awards, extract, lines
from . import directories_for_tests as d
from .dump_line import line, statement, time_value


def run(ln):
    return extract.extract(json.loads(ln.rstrip(b",\n")), lines.route(ln))


def only(records, kind):
    found = [r for r in records if isinstance(r, kind)]
    assert len(found) == 1, found
    return found[0]


def test_nothing_from_an_unwanted_line():
    assert run(line("Q1", [statement("P31", "Q13442814")])) == []


def test_names():
    ln = line(
        "Q2",
        [statement("P31", "Q5")],
        labels={"de": "Ada D", "en": "Ada Lark"},
        aliases={"en": ["A. Lark"], "mul": ["Ada L."], "fr": ["Ada F"]},
        sitelinks={
            "enwiki": "Ada Lark",
            "frwiki": "Ada Lark (actrice)",
            "commonswiki": "x",
            "specieswiki": "x",
            "enwikiquote": "x",
        },
    )
    human = only(run(ln), extract.Human)
    assert human.names == extract.Names(
        label="Ada Lark",
        label_language="en",
        aliases=("A. Lark", "Ada L."),
        enwiki="Ada Lark",
        sitelinks=2,
        revision=123,
    )
    assert human.qid == "Q2"


def test_an_alias_in_both_languages_is_kept_once():
    ln = line(
        "Q2",
        [statement("P31", "Q5")],
        aliases={"en": ["Ada Lark", "A. Lark"], "mul": ["Ada Lark", "Ada L."]},
    )
    names = only(run(ln), extract.Human).names
    assert names.aliases == ("Ada Lark", "A. Lark", "Ada L.")


def test_label_falls_back_to_mul():
    ln = line("Q2", [statement("P31", "Q5")], labels={"mul": "Ada Lark", "de": "Ada D"})
    names = only(run(ln), extract.Human).names
    assert (names.label, names.label_language) == ("Ada Lark", "mul")


def test_no_label():
    ln = line("Q2", [statement("P31", "Q5")], labels={"de": "Ada D"})
    names = only(run(ln), extract.Human).names
    assert (names.label, names.label_language, names.enwiki) == (None, None, None)


def test_work():
    ln = line(
        "Q100",
        [
            statement("P31", "Q11424"),
            statement("P31", "Q24869"),
            statement("P31", "Q999", rank="deprecated"),
            statement("P364", "Q1860"),
            statement("P136", "Q185529"),
            statement("P136", "Q130232"),
            statement("P136", "Q998", rank="deprecated"),
            statement("P577", time_value("+1997-12-19T00:00:00Z")),
            statement("P577", time_value("+1998-00-00T00:00:00Z", precision=9)),
            statement("P161", "Q2", qualifiers={"P1545": "1"}),
            statement("P161", "Q3"),
            statement("P161", "Q4", rank="deprecated"),
            statement("P161", snaktype="somevalue"),
        ],
        labels={"en": "First Film"},
    )
    work = only(run(ln), extract.Work)
    assert work.qid == "Q100"
    assert work.names.label == "First Film"
    assert work.classes == ("Q11424", "Q24869")
    assert work.languages == ("Q1860",)
    assert work.genres == ("Q185529", "Q130232")
    assert work.dates == (("+1997-12-19T00:00:00Z", 11), ("+1998-00-00T00:00:00Z", 9))
    assert work.cast == (
        extract.Credit(person="Q2", order=0, ordinal="1"),
        extract.Credit(person="Q3", order=1, ordinal=None),
    )


def test_award_statements_with_qualifiers():
    ln = line(
        "Q2",
        [
            statement("P31", "Q5"),
            statement(
                "P166",
                "Q103916",
                qualifiers={
                    "P1686": "Q100",
                    "P805": "Q50",
                    "P585": time_value("+2016-02-28T00:00:00Z"),
                },
            ),
            statement("P1411", "Q400007", rank="preferred"),
            statement("P1411", "Q593098", rank="deprecated"),
        ],
    )
    got = [r for r in run(ln) if isinstance(r, extract.AwardStatement)]
    assert got == [
        extract.AwardStatement(
            subject="Q2",
            property="P166",
            award="Q103916",
            for_work="Q100",
            ceremony="Q50",
            date="+2016-02-28T00:00:00Z",
            rank="normal",
        ),
        extract.AwardStatement(
            subject="Q2",
            property="P1411",
            award="Q400007",
            for_work=None,
            ceremony=None,
            date=None,
            rank="preferred",
        ),
    ]


def test_subclass_links():
    ln = line("Q24869", [statement("P279", "Q11424"), statement("P31", "Q77")])
    assert run(ln) == [extract.Link(subject="Q24869", property="P279", target="Q11424")]


def test_award_category_links_keep_all_p31_and_p361():
    ln = line(
        "Q103916",
        [
            statement("P31", "Q96474691"),
            statement("P31", "Q19020"),
            statement("P361", "Q19020"),
        ],
    )
    assert run(ln) == [
        extract.Link(subject="Q103916", property="P31", target="Q96474691"),
        extract.Link(subject="Q103916", property="P31", target="Q19020"),
        extract.Link(subject="Q103916", property="P361", target="Q19020"),
    ]


def test_a_line_can_give_several_kinds_of_record():
    ln = line(
        "Q2",
        [statement("P31", "Q5"), statement("P166", "Q103916"), statement("P161", "Q3")],
        labels={"en": "Odd"},
    )
    kinds = {type(r) for r in run(ln)}
    assert kinds == {extract.Human, extract.Work, extract.AwardStatement}


def test_real_award_category():
    ln = d.dump_line("Q103916")  # Academy Award for Best Actor
    links = [r for r in run(ln) if isinstance(r, extract.Link)]
    assert extract.Link("Q103916", "P31", "Q19020") in links


@pytest.mark.parametrize(
    ("qid", "root"),
    [("Q400007", awards.BAFTA_FILM_AWARDS), ("Q593098", awards.GOLDEN_GLOBES)],
)
def test_real_categories_name_their_award_both_ways(qid, root):
    # BAFTA and Golden Globe acting categories: instance of, and part of, the award.
    records = run(d.dump_line(qid))
    assert extract.Link(qid, "P31", root) in records
    assert extract.Link(qid, "P361", root) in records


def test_real_class():
    ln = d.dump_line("Q24869")  # feature film
    assert extract.Link("Q24869", "P279", "Q11424") in run(ln)


def test_real_film():
    work = only(run(d.dump_line("Q44578")), extract.Work)  # Titanic (1997)
    # Titanic has no English label, only the multilingual one.
    assert (work.names.label, work.names.label_language) == ("Titanic", "mul")
    assert work.names.enwiki == "Titanic (1997 film)"
    assert work.classes == ("Q11424",)
    assert work.languages == ("Q1860",)  # English
    assert "Q130232" in work.genres and len(work.genres) == 7  # drama film among 7
    assert work.dates[0] == ("+1997-12-19T00:00:00Z", 11)
    assert work.cast[0] == extract.Credit("Q38111", 0, None)  # DiCaprio first
    assert len(work.cast) == 51


def test_real_person():
    records = run(d.dump_line("Q38111"))  # Leonardo DiCaprio
    names = only(records, extract.Human).names
    assert names.label == "Leonardo DiCaprio"
    assert names.enwiki == "Leonardo DiCaprio"
    assert len(names.aliases) == len(set(names.aliases))
    assert (
        extract.AwardStatement(
            subject="Q38111",
            property="P166",
            award="Q103916",  # Academy Award for Best Actor
            for_work="Q18002795",  # The Revenant
            ceremony="Q20022969",  # 88th Academy Awards
            date="+2016-02-28T00:00:00Z",
            rank="normal",
        )
        in records
    )


def test_real_animated_film_has_no_cast():
    # Toy Story's voice cast is recorded as "voice actor" (P725), not cast
    # member (P161), so stage 1 keeps only its award statements.
    records = run(d.dump_line("Q171048"))
    assert records
    assert all(isinstance(r, extract.AwardStatement) for r in records)


def test_real_award_root():
    # The Academy Awards item is a subclass of another award; it is kept as a class.
    assert run(d.dump_line("Q19020")) == [extract.Link("Q19020", "P279", "Q4220917")]
