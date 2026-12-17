"""Cheap checks on a raw dump line, made before any line is parsed.

Each line of the dump is one item's JSON, compact and with its keys in a fixed
order. A property's statements are found by their claim key, such as
``"P31":[{"mainsnak"``. A qualifier with the same property is written
``"P31":[{"snaktype"``, so the claim key never matches one. A property's
statements are then read one at a time until the first statement of another
property.

These checks depend on the dump's layout, which Wikidata keeps stable but does
not promise. They only decide which lines to parse, and what is kept is read
from the parsed item, so a layout change would make lines go unparsed rather
than be misread.
"""

import re
from dataclasses import dataclass

from .awards import AWARD_ROOTS

HUMAN = "Q5"

_ID = re.compile(rb'^\{"type":"(?:item|property|lexeme)","id":"([A-Z]\d+)"')
_SNAK = re.compile(
    rb'"mainsnak":\{"snaktype":"(\w+)","property":"(P\d+)"'
    rb'(?:,"datavalue":\{"value":\{"entity-type":"item","numeric-id":\d+,"id":"(Q\d+)")?'
)


def item_id(line: bytes) -> str:
    """The item's ID, read from the start of its line."""
    m = _ID.match(line)
    if m is None:
        raise ValueError(f"not an item line: {line[:60]!r}")
    return m.group(1).decode()


def _claim_key(prop: str) -> bytes:
    return f'"{prop}":[{{"mainsnak"'.encode()


def has_claim(line: bytes, prop: str) -> bool:
    """Whether the item has a statement for ``prop``, not just a qualifier."""
    return _claim_key(prop) in line


def claim_values(line: bytes, prop: str) -> list[str]:
    """The item IDs that ``prop``'s statements point at, in order.

    Statements with no value or an unknown value give nothing. Ranks are not
    read here, so a deprecated statement is included.
    """
    start = line.find(_claim_key(prop))
    if start < 0:
        return []
    values = []
    target = prop.encode()
    for m in _SNAK.finditer(line, start):
        if m.group(2) != target:
            break
        if m.group(3):
            values.append(m.group(3).decode())
    return values


@dataclass(frozen=True)
class Route:
    """What a line holds that stage 1 wants."""

    cast: bool = False
    awards: bool = False
    subclass: bool = False
    human: bool = False
    award_link: bool = False

    @property
    def keep(self) -> bool:
        return (
            self.cast or self.awards or self.subclass or self.human or self.award_link
        )


def route(line: bytes, award_roots=AWARD_ROOTS) -> Route:
    """Decide what to keep from a line, without parsing it.

    ``award_link`` is set when the item is an instance or part of one of
    ``award_roots``. Only items are kept; properties and lexemes never are.
    """
    if not line.startswith(b'{"type":"item"'):
        return Route()
    return Route(
        cast=has_claim(line, "P161"),
        awards=has_claim(line, "P166") or has_claim(line, "P1411"),
        subclass=has_claim(line, "P279"),
        human=HUMAN in claim_values(line, "P31"),
        award_link=any(
            v in award_roots for p in ("P31", "P361") for v in claim_values(line, p)
        ),
    )
