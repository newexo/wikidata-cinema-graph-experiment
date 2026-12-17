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

## Creating a Development Environment

The project is developed in a Conda environment named `wikidata-graph`, with Poetry
managing the dependencies:

```bash
conda create -n wikidata-graph python=3.12
conda activate wikidata-graph
pip install poetry==2.5.1
```

Art Graph, the graph library this project builds on, is installed from a git
tag of its repository, so the first install needs network access to GitHub.

### Installing Project Dependencies

After you activate the environment, install project dependencies using Poetry. The project defines two dependency groups:

**dev group**: Testing and code quality tools (pytest, ruff, coverage, vulture, deptry). Installed by default, because a fresh clone should be able to run `make check` immediately.

**notebook group**: Interactive development and visualization tools (jupyter, jupyterlab, matplotlib, seaborn). Marked `optional = true`, so it is installed only when asked for.

Install the runtime and dev dependencies:

```bash
poetry install
```

Add the notebook group when you need Jupyter or plotting:

```bash
poetry install --with notebook
```

Install runtime dependencies alone, without dev tooling:

```bash
poetry install --only main
```

A group is excluded from the default install only if it is declared
`optional = true` in `pyproject.toml`:

```toml
[tool.poetry.group.notebook]
optional = true

[tool.poetry.group.notebook.dependencies]
...
```

Without that stanza the group installs with every `poetry install`, and
`--with <group>` has no effect. Declare any heavy or situational group optional.

## Overview of the Project Structure

The project uses a standard layout for a Poetry-based Python package. The top-level directory contains the source package, its tests, supporting data, notebooks and the configuration files that define the development workflow. A typical structure is:

```
wikidata-cinema-graph-experiment/
    wikidata_cinema_graph/           # Main Python package
        __init__.py
        _version.py
        directories.py
        py.typed              # Marks the package as typed for consumers
        tests/
            test_directories.py
            test_example.py
            test_version.py
            test_data/
                ...
    data/                     # Repository-level data; sdist only, never a wheel
    notebooks/                # Jupyter notebooks for exploration or documentation
    scripts/                  # Development tooling and entry-point scripts
        import_boundaries.py
    .github/
        workflows/            # Continuous integration
        dependabot.yml        # Automated dependency updates
    pyproject.toml            # Project metadata, dependencies and tool config
    poetry.lock               # Dependency lockfile
    Makefile                  # Commands for formatting, linting, testing and coverage
    README.md                 # Project documentation
    LICENSE                   # Project license
```

The package directory sits at the repository root rather than under `src/`.
Recent versions of `poetry new` generate a `src/` layout; this project does not
follow that, because the package directory is where the tests live and a flat
layout keeps existing projects from having to relocate it. Note the consequence:
from the repository root, `import wikidata_cinema_graph` resolves to the source tree
even when the package is also installed. `make test-wheel` changes directory
before running precisely to avoid that.

Running `make coverage-html` creates a directory named `htmlcov` in the project root. This directory contains an HTML report that summarizes test coverage and supports interactive inspection. Git usually ignores this directory because it serves only local development needs.

This structure separates the importable package from its tests and from supplementary materials. The `pyproject.toml` file defines all project metadata and dependencies. The Makefile provides a consistent interface for checks that support development quality, and the tests in the package directory help maintain correctness throughout the project lifecycle.

## Directory Resolution Utilities

The project includes a module named `directories.py` that centralizes the logic for resolving absolute paths to important project locations. Rather than assembling paths manually or relying on assumptions about the current working directory, the module provides functions that locate the package directory, the project root, the data directories and the test directories. Each function returns a `pathlib.Path` — either the directory itself, or a fully qualified path when given a filename.

### Two kinds of data directory

Where data belongs depends on the project, so the module addresses both cases
and neither is the default:

| Function | Resolves to | Ships in a wheel | Use for |
|---|---|---|---|
| `directories.data()` | `<repo>/data/` | No | Data that must never be packaged: large files, private material, generated output |
| `directories.package_data()` | `<package>/data/` | Yes | Reference data that belongs to the library and must be readable after installation |

Poetry copies only files inside the package directory into a wheel. A repository-level
`data/` directory can reach a source distribution through `include` in
`pyproject.toml`, but never a wheel. Consequently `directories.data()` and
`directories.base()` are meaningful in a source checkout and not in an installed
package; if your code must read its data after `pip install`, put that data in
`<package>/data/` and reach it with `directories.package_data()`.

### Example Usage

The following example illustrates how to import the module and construct the absolute path to a file located in the project’s `data/` directory:

```python
from wikidata_cinema_graph import directories

# Construct the path to a file named "example.csv" inside the data directory
filepath = directories.data("example.csv")

with open(filepath, "r") as f:
    contents = f.read()

print(contents)
```

This pattern avoids hard-coded paths and ensures that file resolution remains consistent regardless of the user’s current working directory or the environment in which the code is executed.

## Import Conventions

Imports belong at the top of the module. Two situations justify departing from
that, and each has one correct form.

### Default

All imports at module top, grouped standard library, third-party, first-party.
Ruff enforces placement and ordering; `make format` sorts them.

### Optional dependencies

A package declared in an optional dependency group may be absent at runtime.
Import it at the top inside a guard and fail at the point of use, naming the
group to install:

```python
try:
    import yaml
except ImportError:
    yaml = None


def load(path):
    if yaml is None:
        raise RuntimeError("pyyaml required: poetry install --with <group>")
```

This keeps every dependency visible in one place at the top of the file.

### Expensive imports

Defer an import into the function that needs it only when the module is slow to
import and is needed on some code paths but not others. Measure before deciding:

```bash
python -X importtime -c "import mlflow" 2>&1 | tail -1
```

Representative costs, for calibration:

```
pathlib, json        4-5 ms
yaml, dotenv        15-17 ms
bs4                    55 ms
matplotlib            108 ms
pdfplumber            158 ms
seaborn               546 ms
mlflow               1918 ms
```

Below 100 ms, import at the top regardless. At or above 100 ms, defer only if
the code path is conditional, and give the reason inline:

```python
def log_run(metrics):
    import mlflow  # deferred: ~1.9 s import, only used when tracking is on
```

### Both optional and expensive

Defer, and convert the `ImportError` into a message naming the group:

```python
def convert(path):
    try:
        from docling.document_converter import DocumentConverter
    except ImportError as exc:
        raise RuntimeError("docling required: poetry install --with docling") from exc
```

### Not acceptable

- Deferring an import to work around a circular import. Fix the cycle instead.
- Deferring standard library or inexpensive imports.
- Suppressing placement warnings rather than using one of the forms above.

### Isolate optional dependencies behind a boundary

A conditional import is a cost, not a solution. Before writing one, ask whether
the dependency belongs behind an interface.

An optional dependency should be imported by exactly one library module. That
module owns the dependency: it defines the interface the rest of the code
depends on, implements that interface, and exposes a factory. Callers receive an
implementation by injection and never import the dependency themselves.

```python
# providers.py -- the only module that imports any model SDK
class LLMProvider(Protocol):
    def generate(self, prompt: str) -> str: ...


class AnthropicProvider(BaseLLMProvider):
    def _client(self):
        import anthropic  # optional dependency, owned here

        return anthropic.Anthropic(...)


def create_provider(config) -> LLMProvider: ...


# every other module
def summarise(text, provider: LLMProvider):
    return provider.generate(text)
```

`make import-boundaries` enforces this. It checks packages declared optional —
Poetry groups marked `optional = true`, and extras in either the
`[project.optional-dependencies]` or `[tool.poetry.extras]` form. Core
dependencies are deliberately out of scope, since spreading `pandas` across ten
modules is normal while spreading an optional service client across ten modules
is a missing boundary.

A distribution declared in `[project.dependencies]` is excluded even when it
also appears inside an extra. That happens with the forwarding idiom, where a
core dependency is named in an extra only to select the vendor extras beneath
it:

```toml
dependencies = ["reusable-llm-provider"]

[project.optional-dependencies]
anthropic = ["reusable-llm-provider[anthropic]"]
```

The carrier is genuinely core and will always be installed, so watching it could
only ever produce a false leak. Entry points
(`main.py`, `cli.py`, `__main__.py`, `app.py`, and the `scripts/`, `bin/` and
`notebooks/` directories) are exempt, because wiring implementations together is
what an entry point is for.

When a boundary already exists and callers bypass it, route them through it
rather than adding another guarded import.

### Declaration follows use

If library source imports a package, it must be declared as a runtime dependency
or in an optional group — never as a development dependency. `make deps-check`
verifies this.

## Testing the Built Package

The wheel ships the test suite, so the installed package can be verified rather
than only the source tree:

```bash
make test-wheel
```

This builds a wheel, installs it into a throwaway virtualenv, and runs
`pytest --pyargs wikidata_cinema_graph.tests` from outside the repository. Tests that
assert on repository layout (`base()`, `data()`) detect that they are not running
from a checkout and skip. Continuous integration runs this on every push, which
catches packaging mistakes that a source-tree test run cannot see.

## Dead Code and Dependency Hygiene

```bash
make deadcode     # unused functions, classes, variables, unreachable code
make deps-check   # imported but undeclared, or declared in the wrong group
```

`make deadcode` is advisory rather than a gate. A library's public API is
uncalled by construction, so Vulture reports it as dead; read the output rather
than trusting it.

For a project that already carries dead code, baseline it once:

```bash
make deadcode-baseline
```

Commit the resulting `deadcode-whitelist.py`. `make deadcode` picks it up
automatically once it exists, so existing dead code stops blocking work while
newly dead code still surfaces.

Use the target rather than running Vulture by hand: it tolerates Vulture's exit
code 3, and it formats the output, which otherwise ends with a trailing blank
line that `ruff format --check` rejects.

## Makefile-Based Workflow

The Makefile provides a simple interface for common development tasks and runs all tools inside the Poetry environment. After you create and activate a development environment and install dependencies, issue the following commands from the project root:

| Command                  | Description                                                        |
|--------------------------|--------------------------------------------------------------------|
| `make test`              | Run the test suite.                                                |
| `make format`            | Apply safe lint fixes, then format, with Ruff.                     |
| `make format-check`      | Verify formatting without rewriting files. Used by CI.             |
| `make lint`              | Run Ruff lint checks.                                              |
| `make check`             | Formatting check, lint and tests. Does not modify files.           |
| `make coverage`          | Run tests with coverage enforcement.                               |
| `make coverage-html`     | Create an HTML coverage report.                                    |
| `make import-boundaries` | Verify optional dependencies stay isolated behind one module.      |
| `make deps-check`        | Verify imported packages are declared, and in the right group.     |
| `make deadcode`          | Report unused code. Advisory, not a gate.                          |
| `make deadcode-baseline` | Baseline existing dead code so only new dead code surfaces.        |
| `make test-wheel`        | Build a wheel and run the shipped tests against the installed one. |

`make check` deliberately does not reformat. Run `make format` to fix what is
fixable, then `make check` to verify.

These commands support routine quality checks and keep the workflow consistent across local development and continuous integration.

The coverage threshold is defined in the Makefile. Projects should adjust this value to reflect their own testing standards.
