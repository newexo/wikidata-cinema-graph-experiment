# Wikidata Cinema Graph Experiment

An experiment in building a graph of films and the people who made them from
[Wikidata](https://www.wikidata.org/), using
[Art Graph](https://github.com/newexo/artist-graph). Films and people become
the nodes of an Art Graph professional graph, with an edge between a person and
each film they worked on.

The source is Wikidata's full JSON dump, `latest-all.json.bz2`, published at
[dumps.wikimedia.org](https://dumps.wikimedia.org/wikidatawiki/entities/). The
dump is over 100 GB compressed and about ten times that decompressed, so it is
read as a stream and never decompressed to disk. It is not part of this
repository: its location is given to the tools when they run.

Wikidata's structured data is released under
[CC0](https://creativecommons.org/publicdomain/zero/1.0/).

## Setup

```bash
conda create -n wikidata-graph python=3.12
conda activate wikidata-graph
pip install poetry==2.5.1
poetry install
```

## Stage 1: reading the dump

Stage 1 is the only stage that reads the dump. It keeps what the later stages
need in a SQLite file:

- every item with a cast (P161), whatever its class, with its classes, original
  languages, publication dates and cast in statement order;
- every human's names;
- every award and nomination statement (P166, P1411), with its "for work",
  ceremony and date;
- every "subclass of" link (P279), and the "instance of" and "part of" links
  (P31, P361) of award categories.

Names are the label (English, else the multilingual default), aliases in those
languages, the English Wikipedia title, the number of Wikipedia language
editions and the revision ID. Deprecated statements are not kept.

```bash
python scripts/stage1.py --dump /path/to/latest-all.json.bz2 \
    --db ~/datasets/wikidata-graph/wikidata-graph.db --limit 100000
```

The pass works in blocks of dump lines (`--block-size`, 10,000 by default).
Each block's rows are committed together with a row in the `progress` table,
and each run is recorded in `runs`. A run that is stopped or fails loses only
the block it was in: running the same command again skips, without parsing,
every line up to the last committed block, and carries on.

`--limit` counts dump lines from the start of the file, so a trial on the
first 100,000 lines can be inspected, then extended by running again with a
higher limit or none. A database is tied to the dump it was started from: a
run with a different dump is refused.

## Development

`make check` runs the formatting check, the linter and the tests, as CI does.
`make format` fixes formatting and import order. The other targets, and the
conventions they enforce, come from [the template](https://github.com/newexo/template)
this project was created from; its README explains them.
