"""Records extracted from one parsed dump item.

``extract`` takes the item as parsed JSON and the line's ``Route``, and returns
plain records for stage 1 to write. Deprecated statements are skipped: they
record a fact Wikidata marks as wrong or superseded.
"""

from dataclasses import dataclass

from .lines import Route

CAST = "P161"
AWARD_PROPERTIES = ("P166", "P1411")  # award received, nominated for
FOR_WORK = "P1686"
CEREMONY = "P805"  # statement is subject of
POINT_IN_TIME = "P585"
SERIES_ORDINAL = "P1545"
ORIGINAL_LANGUAGE = "P364"
GENRE = "P136"
PUBLICATION_DATE = "P577"
LABEL_LANGUAGES = ("en", "mul")
# Sitelinks named "...wiki" that are not a Wikipedia language edition.
NOT_WIKIPEDIA = frozenset(
    {
        "commonswiki",
        "specieswiki",
        "metawiki",
        "mediawikiwiki",
        "wikidatawiki",
        "sourceswiki",
        "incubatorwiki",
        "wikimaniawiki",
        "outreachwiki",
        "wikifunctionswiki",
        "abstractwiki",
    }
)


@dataclass(frozen=True)
class Names:
    label: str | None
    label_language: str | None
    aliases: tuple[str, ...]
    enwiki: str | None
    sitelinks: int
    revision: int | None


@dataclass(frozen=True)
class Human:
    qid: str
    names: Names


@dataclass(frozen=True)
class Credit:
    person: str
    order: int
    ordinal: str | None


@dataclass(frozen=True)
class Work:
    qid: str
    names: Names
    classes: tuple[str, ...]
    languages: tuple[str, ...]
    genres: tuple[str, ...]
    dates: tuple[tuple[str, int], ...]
    cast: tuple[Credit, ...]


@dataclass(frozen=True)
class AwardStatement:
    subject: str
    property: str
    award: str
    for_work: str | None
    ceremony: str | None
    date: str | None
    rank: str


@dataclass(frozen=True)
class Link:
    subject: str
    property: str
    target: str


def _statements(entity, prop):
    return [
        s
        for s in entity.get("claims", {}).get(prop, [])
        if s.get("rank") != "deprecated"
    ]


def _value(snak):
    if snak.get("snaktype") != "value":
        return None
    value = snak["datavalue"]["value"]
    if isinstance(value, dict):
        return value.get("id", value.get("time"))
    return value


def _items(entity, prop):
    return tuple(v for s in _statements(entity, prop) if (v := _value(s["mainsnak"])))


def _qualifier(statement, prop):
    for snak in statement.get("qualifiers", {}).get(prop, []):
        if (v := _value(snak)) is not None:
            return v
    return None


def _names(entity) -> Names:
    labels = entity.get("labels", {})
    language = next((lang for lang in LABEL_LANGUAGES if lang in labels), None)
    aliases = entity.get("aliases", {})
    sitelinks = entity.get("sitelinks", {})
    return Names(
        label=labels[language]["value"] if language else None,
        label_language=language,
        # dict.fromkeys keeps the first of each alias, in order.
        aliases=tuple(
            dict.fromkeys(
                a["value"] for lang in LABEL_LANGUAGES for a in aliases.get(lang, [])
            )
        ),
        enwiki=sitelinks.get("enwiki", {}).get("title"),
        sitelinks=sum(
            1
            for site in sitelinks
            if site.endswith("wiki") and site not in NOT_WIKIPEDIA
        ),
        revision=entity.get("lastrevid"),
    )


def _dates(entity):
    dates = []
    for s in _statements(entity, PUBLICATION_DATE):
        if s["mainsnak"].get("snaktype") == "value":
            v = s["mainsnak"]["datavalue"]["value"]
            dates.append((v["time"], v["precision"]))
    return tuple(dates)


def _cast(entity):
    credits = []
    for s in _statements(entity, CAST):
        person = _value(s["mainsnak"])
        if person:
            credits.append(Credit(person, len(credits), _qualifier(s, SERIES_ORDINAL)))
    return tuple(credits)


def extract(entity: dict, route: Route) -> list:
    """The records stage 1 keeps from one item, as ``route`` says."""
    qid = entity["id"]
    records = []
    if route.human:
        records.append(Human(qid, _names(entity)))
    if route.cast:
        records.append(
            Work(
                qid,
                _names(entity),
                classes=_items(entity, "P31"),
                languages=_items(entity, ORIGINAL_LANGUAGE),
                genres=_items(entity, GENRE),
                dates=_dates(entity),
                cast=_cast(entity),
            )
        )
    if route.awards:
        for prop in AWARD_PROPERTIES:
            for s in _statements(entity, prop):
                award = _value(s["mainsnak"])
                if award:
                    records.append(
                        AwardStatement(
                            subject=qid,
                            property=prop,
                            award=award,
                            for_work=_qualifier(s, FOR_WORK),
                            ceremony=_qualifier(s, CEREMONY),
                            date=_qualifier(s, POINT_IN_TIME),
                            rank=s["rank"],
                        )
                    )
    if route.subclass:
        records += [Link(qid, "P279", t) for t in _items(entity, "P279")]
    if route.award_link:
        records += [Link(qid, p, t) for p in ("P31", "P361") for t in _items(entity, p)]
    return records
