"""Ask local Ollama models whether they recognise the fame sheets' items and
their decoys. See README.md."""

import sys

from _ask_models import ask

from wikidata_cinema_graph import familiarity as familiarity_
from wikidata_cinema_graph import preconditions


@preconditions.refusing
def main(argv=None) -> int:
    return ask(
        argv,
        "Ask local Ollama models whether they recognise the fame sheets' items and"
        " their decoys, writing a CSV of answers per model.",
        familiarity_.run,
        familiarity_.TOKENS,
    )


if __name__ == "__main__":
    sys.exit(main())
