"""Hand-made Wikidata dump lines, in the dump's exact compact layout.

The cheap checks in ``lines`` read raw bytes, so test lines must match the
dump byte for byte: no spaces, and keys in the dump's order.
"""

import json


def item_value(qid):
    return {
        "value": {"entity-type": "item", "numeric-id": int(qid[1:]), "id": qid},
        "type": "wikibase-entityid",
    }


def time_value(time, precision=11):
    return {
        "value": {
            "time": time,
            "timezone": 0,
            "before": 0,
            "after": 0,
            "precision": precision,
            "calendarmodel": "http://www.wikidata.org/entity/Q1985727",
        },
        "type": "time",
    }


def snak(prop, value=None, snaktype="value"):
    s = {"snaktype": snaktype, "property": prop}
    if snaktype == "value":
        if isinstance(value, dict):
            s["datavalue"] = value
            s["datatype"] = "time" if value["type"] == "time" else "string"
        elif value.startswith("Q"):
            s["datavalue"] = item_value(value)
            s["datatype"] = "wikibase-item"
        else:
            s["datavalue"] = {"value": value, "type": "string"}
            s["datatype"] = "string"
    return s


def statement(prop, value=None, rank="normal", qualifiers=None, snaktype="value"):
    st = {"mainsnak": snak(prop, value, snaktype), "type": "statement"}
    if qualifiers:
        st["qualifiers"] = {q: [snak(q, v)] for q, v in qualifiers.items()}
        st["qualifiers-order"] = list(qualifiers)
    st["id"] = f"X${prop}-{value}"
    st["rank"] = rank
    return st


def line(qid, claims, labels=None, aliases=None, sitelinks=None, kind="item"):
    """A dump line. ``claims`` is a list of statements, grouped by property in order."""
    grouped = {}
    for st in claims:
        grouped.setdefault(st["mainsnak"]["property"], []).append(st)
    entity = {
        "type": kind,
        "id": qid,
        "labels": {
            lang: {"language": lang, "value": v} for lang, v in (labels or {}).items()
        },
        "descriptions": {},
        "aliases": {
            lang: [{"language": lang, "value": v} for v in vs]
            for lang, vs in (aliases or {}).items()
        },
        "claims": grouped,
        "sitelinks": {
            site: {"site": site, "title": title, "badges": []}
            for site, title in (sitelinks or {}).items()
        },
        "lastrevid": 123,
        "modified": "2026-12-01T00:00:00Z",
    }
    return (
        json.dumps(entity, ensure_ascii=False, separators=(",", ":")) + ",\n"
    ).encode()
