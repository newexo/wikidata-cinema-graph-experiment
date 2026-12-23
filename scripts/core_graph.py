"""Save the core as an artist-graph graph file. See README.md."""

import sys

from wikidata_cinema_graph.cli import core_graph

if __name__ == "__main__":
    sys.exit(core_graph())
