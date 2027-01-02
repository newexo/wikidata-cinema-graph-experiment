"""Ask local Ollama models to name films of each actor and actors of each film
on the fame sheets, and check the names against the core's credits. See README.md."""

import sys

from _ask_models import ask

from wikidata_cinema_graph import familiarity as familiarity_
from wikidata_cinema_graph import preconditions


@preconditions.refusing
def main(argv=None) -> int:
    return ask(
        argv,
        "Ask local Ollama models to name up to three films of each actor and actors"
        " of each film on the fame sheets, or say unknown, and check the names"
        " against the core's credits.",
        familiarity_.run_evidence,
        familiarity_.EVIDENCE_TOKENS,
    )


if __name__ == "__main__":
    sys.exit(main())
