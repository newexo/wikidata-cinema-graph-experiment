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
pip install poetry==2.5.4
poetry install
```

## The pipeline

The pipeline is five steps, run in this order, each by its own script in
`scripts/`. Each step reads what the steps before it wrote into one SQLite
file, and refuses to run if they have not been run. The step names are working
names; the sections below, and the commands' messages, still number the first
four as stages 1 to 4.

| Step | Script | What it does |
| --- | --- | --- |
| 1. Load from dump | `load_from_dump.py` | Reads the dump into the SQLite file (stage 1) |
| 2. Decide kind | `decide_kind.py` | Decides which works are films (stage 2) |
| 3. Choose core | `choose_core.py` | Chooses the core and the reduced core (stage 3) |
| 4. Build professional graph | `build_professional_graph.py` | Saves the core as an artist-graph graph file |
| 5. Measure core | `measure_core.py` | Measures the credit graph and its core, and prints the measurements (stage 4) |

Building the professional graph and measuring the core both read the core, and
neither needs the other. The fame study's commands, `fame_sheets.py`,
`familiarity.py`, `evidence.py` and `familiarity_summary.py`, read the core too.

## Load from dump (stage 1)

Stage 1 is the only stage that reads the dump. It keeps what the later stages
need in a SQLite file:

- every item with a cast (P161), whatever its class, with its classes, original
  languages, genres (P136), publication dates and cast in statement order;
- every human's names;
- every award and nomination statement (P166, P1411), with its "for work",
  ceremony and date;
- every "subclass of" link (P279), and the "instance of" and "part of" links
  (P31, P361) of award categories.

Names are the label (English, else the multilingual default), aliases in those
languages, the English Wikipedia title, the number of Wikipedia language
editions and the revision ID. Deprecated statements are not kept.

```bash
python scripts/load_from_dump.py --dump /path/to/latest-all.json.bz2 \
    --db ~/datasets/wikidata-graph/wikidata-graph.db --limit 100000
```

The pass runs in parallel. A reader process decompresses the dump with
several threads (`--threads`, 8 by default) and cuts it into batches of whole
lines (`--batch-mb`, 4 by default). Worker processes (`--workers`, 6 by
default) pick out the lines stage 1 wants and parse them. The command's own
process is the only one that writes to SQLite, and it writes the batches in
order. With `--workers 0`, everything happens in one process, in blocks of
`--block-size` lines (10,000 by default).

On a 12-core machine with 32 GB of memory, the defaults read the whole
2026-12-07 dump (104 GB compressed, 122.5 million lines) in 67 minutes. No
single process used more than 1.3 GB of memory, and the database came to 2.6 GB.
The first 2 million lines alone took 44 seconds. The settings were chosen by
timing that slice: more workers barely helped, because the reader sets the
pace, and batches of 2 to 16 MB were all much faster than 64 MB ones.

Each batch, or block, is committed together with a row in the `progress`
table, and each run is recorded in `runs`, with how it was run. A run that is
stopped or fails loses only the batch it was in: running the same command
again skips, without parsing, every line up to the last committed one, and
carries on. Skipping still decompresses those lines, so resuming late in the
dump takes a while before anything new is read.

`--limit` counts dump lines from the start of the file, so a trial on the
first 100,000 lines can be inspected, then extended by running again with a
higher limit or none. A database is tied to the dump it was started from: a
run with a different dump is refused. So is a database written by an older
stage 1 that lacks one of the current tables, because resuming it would fill
that table for the later lines only; start a new database instead.

## Decide kind (stage 2)

Stage 2 reads the database stage 1 wrote, and decides which of its works are
films. A film is a work that is an instance of film (Q11424), or of any class
beneath it through "subclass of" links. It runs in seconds and rebuilds its
tables each time:

- `film_classes`: every class beneath film, marked if it is animated or
  pornographic, and with the listed class that excludes it, if any;
- `films`: the works kept;
- `excluded_films`: the works excluded, with the class or genre that excluded
  each and the reason.

A work is excluded if **any** of its classes or genres puts it under one of
three rules. When several apply, the reason given is the first:

1. **animated**: a class is animated film (Q202866) or beneath it. The casts
   of animated films are recorded as voice actors (P725), which stage 1 does
   not read.
2. **pornographic**: a class or genre is pornographic film (Q185529) or
   beneath it. Only works declared pornographic are excluded; erotic film and
   other neighbouring classes are kept.
3. **listed**: a class is on the reviewed exclusion list,
   `data/film_class_exclusions.csv`, or beneath a class
   on it. The list excludes what is not a released feature or short film, such
   as film projects, music videos, television specials and pilots, alternative
   cuts and advertisements, together with documentaries, fan, student,
   no-budget and direct-to-video films. Television films and short films are
   kept. A listed class that is not beneath film is refused as a mistake.

```bash
python scripts/decide_kind.py --db ~/datasets/wikidata-graph/wikidata-graph.db
```

`--exclusions` gives another list in the same format. On the 2026-12-07 dump
there are 875 classes beneath film, 70 of them animated, 20 pornographic and
178 listed or beneath a listed class. Of 210,410 works in a film class, 206,223
are kept as films, and 1,020 animated, 1,698 pornographic and 1,469 listed are
excluded.

## Choose core (stage 3)

Stage 3 reads the tables stages 1 and 2 wrote, and finds the core: the films
and actors that the Academy Awards (Q19020), the BAFTA Film Awards (Q732997)
and the Golden Globes (Q1011547) made known. It runs in under a minute and
rebuilds its tables each time:

- `core_categories`: the reviewed list of core award categories, with each
  one's family and kind;
- `credits`: the cast of each film, kept only where the person is a human with
  a label, in statement order. A person listed twice in a cast has two rows;
- `dropped_credits`: the other cast members, with the reason, "not human" or
  "no label";
- `core_films`: every film that won or was nominated in a core category,
  marked by whether the statement is on the film, names it as "for work" on a
  person, or both;
- `core_actors`: the credited casts of core films, and the recipients of an
  honorary core award who are credited in some film.

The category list, `data/core_award_categories.csv`,
holds each family's competitive film categories and the honorary awards that
mark fame, such as the Academy Honorary Award, the Cecil B. DeMille Award and
the BAFTA Fellowship. Television categories, ceremonies and the technical
awards for engineers and inventors are left out. A competitive winner or
nominee is a core actor only through the cast of a core film: directors,
writers and composers credited in some film as themselves are not made core
actors by their nominations. A listed category not linked to its family by
"instance of", "part of" or "subclass of" is refused as a mistake. A film
with no credited cast cannot be part of any path, so it is left out of the
core and counted.

```bash
python scripts/choose_core.py --db ~/datasets/wikidata-graph/wikidata-graph.db
```

`--categories` gives another list in the same format. On the 2026-12-07 dump,
121 categories (12 of them honorary) give 4,003 core films, after 13 without a
credited cast are dropped, and 27,245 core actors, 61 of them by an honorary
award alone.
Of 1,368,406 cast statements on films, 2,168 point to an item that is not a
human and 2,305 to a human with no label, and are dropped.

### The reduced core

Stage 3 then reduces the core to English-language films and their top-billed
actors, leaving the core's own tables as they are:

- `reduced_films`: the core films whose original languages (P364) include
  English (Q1860);
- `reduction_dropped_films`: the other core films, with the reason, "not
  English" or "no language";
- `reduced_credits`: the first `--top-billed` credits of each reduced film,
  default 5, with each one's billing rank. Credits with a numeric cast ordinal
  (P1545) rank first, in ordinal order, and the rest follow in statement order;
- `reduction_dropped_credits`: the reduced films' other credits, with their
  rank and the reason, such as "beyond top 5";
- `reduced_actors`: the people in `reduced_credits`. A core actor by an
  honorary award alone is kept only if they are top-billed in a reduced film.

Wikidata does not promise that statement order is billing order. Against IMDb
billing, on a sample of 37 English-language core films, a film's first five
credits held 91% of its three top-billed actors, and its first three held 80%.

On the 2026-12-07 dump, 3,433 of the 4,003 core films are English-language;
553 are dropped as not English and 17 for stating no language. With the top 5
billed, 16,112 of their 56,684 credits are kept, giving 6,225 actors; with the
top 3, 9,893 credits and 3,945 actors.

## Measure core (stage 4)

`scripts/measure_core.py` measures the credit graph and its core, and prints the
measurements. It only reads the SQLite file stage 3 wrote, and stores nothing.

- **Sizes:** films with a credited cast, actors and credits in the full graph,
  and the core's films and actors. A person credited twice in one film counts
  once.
- **Puzzle counts:** one-move and two-move puzzles, and the two-move puzzles
  that only one middle actor or film connects. They are counted exactly for
  three cases: core actors moving only through core films, core actors moving
  through any film, and core films moving through any actor. A pair already
  one move apart is not a two-move puzzle.
- **Dominance of prolific actors:** the share of paths between core actors
  that the top 10, 100 and 1,000 middle actors carry, and the actors who share
  a film with the most core actors.
- **PageRank:** for the full graph and the graph of core films and their casts,
  unweighted, and for the full graph under two weightings by billing, each a
  pair of artist-graph outward rules:
  - `billing`, the model cinema_game has used since 2020: each credit is
    weighted by the actor's share of the film's billing, art-graph's
    normalized exponential decay over its cast in statement order, and the
    same weight is used in both directions. From a film the surfer follows
    billing; from a person, each film in proportion to the person's share of
    it.
  - `outward`: from a film the surfer follows billing, as above; from a
    person, each of their films equally.

  PageRank is artist-graph's, computed on the largest connected component with
  damping 0.85, iterating until the total change is below 10⁻¹², and the
  command stops rather than print scores that have not converged. networkx's
  default tolerance is the number of nodes times 10⁻⁶, which on the full graph
  stops after one iteration. On the full graph each variant takes 20 to 35
  seconds.
- **Agreement with a marker's marks,** as AUC, when the marks and the key of a
  fame marking sheet are given. An item outside the largest component scores
  zero.

```bash
python scripts/measure_core.py --db ~/datasets/wikidata-graph/wikidata-graph.db \
    --actors-marks actors-marks.csv --actors-key sheets/actors-key.csv \
    --films-marks films-marks.csv --films-key sheets/films-key.csv
```

The marks are optional, but each sheet's marks and key go together. The last
column of a marks file is `y` for an item the marker recognised. On the
2026-12-07 dump it takes about 40 seconds:

| Endpoints | Moves through | One move | Two moves | Single solution |
| --- | --- | ---: | ---: | ---: |
| Core actors | Core films only | 760,350 | 29,328,621 | 18,794,389 (64%) |
| Core actors | Any film | 2,003,123 | 98,404,950 | 39,050,803 (40%) |
| Core films | Any actor | 152,315 | 4,159,743 | 865,873 (21%) |

The full graph has 205,700 films with a credited cast, 208,896 actors and
1,363,602 credits. Its largest component holds 95.6% of its 414,596 nodes, and
PageRank converges in about 160 iterations.

With `--reduced`, the command measures the reduced core that stage 3 writes
(see "The reduced core") in place of the full graph and its core: the films,
credits and actors of `reduced_films`, `reduced_credits` and `reduced_actors`,
each film's cast in billing rank. Every film and actor of the reduced graph is
in its core. PageRank is computed unweighted, `billing` and `outward`. It refuses
a database without the reduced core. On the 2026-12-07 dump, the reduced graph
has 3,433 films, 6,225 actors and 16,112 credits, with 30,316 one-move and
479,036 two-move actor puzzles, 403,571 (84%) of them with a single solution.
Its largest component holds 92.1% of its 9,658 nodes, and PageRank converges in
167 iterations.

```bash
python scripts/measure_core.py --db ~/datasets/wikidata-graph/wikidata-graph.db --reduced
```

## Build professional graph

`wikidata_cinema_graph.core_graph.core_graph(conn)` builds the reduced core as
an [artist-graph](https://github.com/newexo/artist-graph) professional graph, a
networkx graph of films and actors, so the core works with the same code as a
graph built from TMDb. With `reduced=False` it builds the full core instead:
the core films with every credited actor.

- It is built from artist-graph's records with `add_credit`. Films are
  `WorkNode`s and actors are `PersonNode`s, keyed by QID. Actors are named and
  films titled by their labels, and every film has the kind `film` and a
  `year`, the earliest year of its publication dates or `None`.
- A film or actor with no label is left out, with its credits, because
  artist-graph's records require a name. In the dump of 7 December 2026, one
  film of the core had no label, and every actor had one.
- Every edge is Wikidata's cast member (P161) as artist-graph's `acting` job,
  at a position counted from 1: the billing rank in the reduced core, and the
  first statement position in the full core. artist-graph's `billing` rule
  reads it to weight the edges by billing.

`scripts/build_professional_graph.py` saves the graph as an artist-graph graph file, JSON
Lines that artist-graph's `graph_io.load` reads back, in the file format of
artist-graph 1.0. The
database is opened read-only, and an existing file is never overwritten.

```bash
python scripts/build_professional_graph.py --db ~/datasets/wikidata-graph/wikidata-graph.db --out ~/datasets/wikidata-graph/reduced-core.jsonl
python scripts/build_professional_graph.py --db ~/datasets/wikidata-graph/wikidata-graph.db --out ~/datasets/wikidata-graph/core.jsonl --full
```

On the 2026-12-07 dump, the reduced core's graph has 3,433 films, 6,225 actors
and 16,112 edges, and the full core's has 4,003 films, 27,184 actors and 64,231
edges. Each builds in a few seconds.

## Fame marking sheets

A measure of fame for reducing the core is still to be chosen. One way to test
a measure is to see whether people recognise what it ranks highly, so
`scripts/fame_sheets.py` draws a seeded sample of core actors and core films
and writes marking sheets for people to fill in:

- `actors-sheet.csv`: `number,name,recognise as an actor (y/n)`;
- `films-sheet.csv`: `number,title,year,recognise as a film (y/n)`;
- `actors-key.csv` and `films-key.csv`: `number,qid`, mapping each sheet's
  rows back to the Wikidata items.

A sheet shows only a name, or a title and year, so a marker isn't prompted by
anything else. The sample is drawn uniformly without replacement from the core
sorted by QID, actors first and then films, with Python's `random.Random`, so
the same database and seed always give the same files. A film's year is that of
its earliest publication date, and a film with no label is shown as
"(no label)". The database is opened read-only, and an existing file is never
overwritten.

```bash
python scripts/fame_sheets.py --db ~/datasets/wikidata-graph/wikidata-graph.db --out sheets/
```

`--seed`, `--actors` and `--films` default to 20261219, 200 and 100, the values
the sheets of 2026-12-19 were drawn with from the core of the 2026-12-07 dump.
That core still had the 13 films without a cast, which version 0.3.4 dropped.
The actors sheet is drawn the same from either core, but the films sheet is
not: to draw the films sheet of 2026-12-19 again, rebuild stage 3 with version
0.3.3 or earlier.

## Familiarity of local models

`scripts/familiarity.py` asks local models, through an Ollama server, whether
they recognise the items of the fame marking sheets, to compare a model's
familiarity with a person's. Each item is asked about on its own:

- "Do you recognise *name* as an actor? Answer only yes or no." For a film:
  "Do you recognise the film *title (year)*? Answer only yes or no."
- After a yes, the model is asked to name one film the actor appeared in, or one
  actor in the film, and the answer is checked against the core's `credits`,
  loosely: after lower-casing and dropping punctuation and a leading article.

The sheets' items are joined by decoys, made-up actors and films that match no
label in the database, so that a model's yes can be compared with its yes to
something that does not exist. A decoy actor joins a first name and a surname
of different two-word core actors; a decoy film joins the first word of one
two-word core title to the second word of another, with a year from the sheet.
The decoys are drawn with a seeded generator, so the same database, sheets and
seed always give the same items. Each model is asked with temperature 0 and a
fixed seed, and its answers are appended to a CSV named after it, so a stopped
run resumes where it left off.

```bash
python scripts/familiarity.py --db ~/datasets/wikidata-graph/wikidata-graph.db \
    --sheets sheets/ --out results/ --model llama3.1 --model gemma2
python scripts/familiarity_summary.py --results results/ \
    --actors-marks actors-marks.csv --films-marks films-marks.csv
```

`scripts/evidence.py` asks for evidence instead of a yes or no: "Name up to
three films in which the actor *name* appeared", or "Name up to three actors
who appeared in the film *title (year)*", each with "If you don't know this
actor (film), answer only: unknown". Up to three names are read from the answer,
one per line, and each is checked against the credits. It takes the same
arguments as `familiarity.py`, writes a CSV per model with `named` and
`verified` counts, and allows longer answers.

The summary gives, for each model and kind, the share of yes answers to real
items and to decoys, the share verified, Cohen's kappa between the model and the
marker, and the share verified among the items the marker did and did not
recognise. For evidence files it gives the share of items with a name given,
for real items and decoys, the share and mean number verified, and the AUC: the
chance that an item the marker recognised has more verified names than one they
didn't. The database is opened read-only.

## Development

`make check` runs the formatting check, the linter and the tests, as CI does.
`make format` fixes formatting and import order. The other targets, and the
conventions they enforce, come from [the template](https://github.com/newexo/template)
this project was created from; its README explains them.

The template's wheel test does not apply here. Nothing installs this project:
the pipeline runs from a checkout, and the reviewed lists that condition it
live in `data/`.

### The demo database

The tests build a small demo database from a synthetic world, declared in
`wikidata_cinema_graph/tests/synthetic_world.py`. The world is written out as a
dump in Wikidata's exact line layout and run through the real pipeline, from
reading the dump to the reduced core, with synthetic versions of the two
reviewed lists in `wikidata_cinema_graph/tests/test_data/synthetic/`. It uses
Wikidata's own IDs only where the pipeline names them, such as film (Q11424)
and the award families, and invents the rest. Each of its films and people is
there for one case the pipeline decides on, as its docstring lists.

`wikidata_cinema_graph/tests/test_demo_database.py` pins what the pipeline
makes of it: each stage's tables, the core graph, stage 4's incidence matrix,
and artist-graph's uniform and billing weight matrices. Every expected value is
derived by hand from the world, and the comments say how.
These are characterization tests too, run by `make characterization`.

### The characterization tests

The characterization tests pin the pipeline's current behaviour on the demo
database, so that a refactoring which changes any step's output fails. They are
marked `characterization`, left out of `make test` and CI, and run locally:

```
make characterization
```

- `test_demo_database.py`, above, pins each stage's tables on the demo
  database.
- `test_characterization_pagerank.py` checks that each of stage 4's PageRank
  variants, uniform, `billing` and `outward`, agrees with artist-graph's
  PageRank under rules written independently in the test, and that both agree
  with networkx's PageRank on a directed graph carrying the frozen weights.
- `test_characterization_stage4.py` pins stage 4's measurements: sizes,
  puzzles, dominance, PageRank and AUC against synthetic marks.
- `test_characterization_scripts.py` runs each script on the synthetic dump,
  as a person would, and pins its output, its exit code and its refusals.

Sizes, puzzles, dominance and AUC are derived by hand. PageRank scores, and the
iteration counts the commands print, were recorded from the code, and say so.
