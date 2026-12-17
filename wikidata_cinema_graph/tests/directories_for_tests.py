from .. import directories


def dump_line(qid):
    """A line copied unchanged from the dump of 7 December 2026."""
    return directories.test_data("dump_lines").joinpath(f"{qid}.json").read_bytes()
