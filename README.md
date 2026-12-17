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

## Development

`make check` runs the formatting check, the linter and the tests, as CI does.
`make format` fixes formatting and import order. The other targets, and the
conventions they enforce, come from [the template](https://github.com/newexo/template)
this project was created from; its README explains them.
