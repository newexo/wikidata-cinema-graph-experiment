"""Ask local models for evidence about the fame sheets' items. See README.md."""

import sys

from wikidata_cinema_graph.cli import evidence

if __name__ == "__main__":
    sys.exit(evidence())
