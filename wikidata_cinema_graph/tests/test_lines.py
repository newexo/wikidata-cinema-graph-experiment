import pytest

from .. import awards, lines
from . import directories_for_tests as d
from .dump_line import line, statement


def test_item_id():
    assert lines.item_id(line("Q42", [])) == "Q42"
    assert lines.item_id(line("P31", [], kind="property")) == "P31"


def test_claim_values_reads_one_property():
    ln = line(
        "Q1", [statement("P31", "Q5"), statement("P31", "Q6"), statement("P279", "Q7")]
    )
    assert lines.claim_values(ln, "P31") == ["Q5", "Q6"]
    assert lines.claim_values(ln, "P279") == ["Q7"]
    assert lines.claim_values(ln, "P361") == []


def test_claim_values_skips_a_qualifier_with_the_same_property():
    # A qualifier "P31" inside another statement comes before the real P31.
    ln = line(
        "Q1",
        [
            statement("P166", "Q103916", qualifiers={"P31": "Q999"}),
            statement("P31", "Q5"),
        ],
    )
    assert lines.claim_values(ln, "P31") == ["Q5"]


def test_claim_values_ignores_no_value_and_unknown_value():
    ln = line(
        "Q1",
        [
            statement("P31", snaktype="novalue"),
            statement("P31", "Q5"),
            statement("P31", snaktype="somevalue"),
        ],
    )
    assert lines.claim_values(ln, "P31") == ["Q5"]


def test_has_claim():
    ln = line("Q1", [statement("P166", "Q103916", qualifiers={"P161": "Q2"})])
    assert lines.has_claim(ln, "P166")
    assert not lines.has_claim(ln, "P161")  # only a qualifier


def test_route_a_line_with_nothing_wanted():
    r = lines.route(line("Q1", [statement("P31", "Q13442814")]))
    assert not r.keep
    assert r == lines.Route()


def test_route_a_work_with_cast():
    r = lines.route(line("Q1", [statement("P31", "Q11424"), statement("P161", "Q2")]))
    assert r.cast and r.keep
    assert not (r.awards or r.subclass or r.human or r.award_link)


def test_route_a_human_with_an_award():
    r = lines.route(line("Q2", [statement("P31", "Q5"), statement("P1411", "Q103916")]))
    assert r.human and r.awards
    assert not r.cast


@pytest.mark.parametrize("prop", ["P166", "P1411"])
def test_route_awards(prop):
    assert lines.route(line("Q1", [statement(prop, "Q3")])).awards


def test_route_a_class():
    assert lines.route(line("Q1", [statement("P279", "Q11424")])).subclass


@pytest.mark.parametrize("prop", ["P31", "P361"])
def test_route_an_award_category(prop):
    r = lines.route(line("Q1", [statement(prop, awards.ACADEMY_AWARDS)]))
    assert r.award_link


def test_route_takes_its_award_roots():
    ln = line("Q1", [statement("P361", "Q77")])
    assert not lines.route(ln).award_link
    assert lines.route(ln, award_roots={"Q77"}).award_link


def test_route_a_property_line_is_never_kept():
    ln = line("P1", [statement("P31", "Q5"), statement("P279", "Q2")], kind="property")
    assert not lines.route(ln).keep


def test_real_award_category_line():
    ln = d.dump_line("Q103916")  # Academy Award for Best Actor
    assert lines.item_id(ln) == "Q103916"
    assert awards.ACADEMY_AWARDS in lines.claim_values(ln, "P31")
    r = lines.route(ln)
    assert r.award_link and not r.cast and not r.human


def test_real_class_line():
    ln = d.dump_line("Q24869")  # feature film
    assert lines.claim_values(ln, "P279") == ["Q11424"]
    assert lines.route(ln).subclass


def test_item_id_rejects_a_line_that_is_not_an_entity():
    with pytest.raises(ValueError, match="not an item line"):
        lines.item_id(b"[\n")
