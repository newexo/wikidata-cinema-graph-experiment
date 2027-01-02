"""The commands the tests run, by the working names of what they do.

Every test reaches a command through here, so that moving a command changes
one line, not the tests that pin its behaviour.
"""

from .. import cli

load_from_dump = cli.main
decide_kind = cli.stage2
choose_core = cli.stage3
build_professional_graph = cli.core_graph
measure_core = cli.stage4
fame_sheets = cli.fame_sheets
familiarity = cli.familiarity
evidence = cli.evidence
familiarity_summary = cli.familiarity_summary
