"""Ask local models whether they recognise the fame sheets' items. See README.md."""

import sys

from wikidata_cinema_graph.cli import familiarity

if __name__ == "__main__":
    sys.exit(familiarity())
