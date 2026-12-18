"""Stage 1: read the Wikidata dump into the SQLite file. See README.md."""

import sys

from wikidata_cinema_graph.stage1 import main

if __name__ == "__main__":
    sys.exit(main())
