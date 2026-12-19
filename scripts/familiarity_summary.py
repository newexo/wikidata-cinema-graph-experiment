"""Compare each model's familiarity answers with one marker's marks. See README.md."""

import sys

from wikidata_cinema_graph.cli import familiarity_summary

if __name__ == "__main__":
    sys.exit(familiarity_summary())
