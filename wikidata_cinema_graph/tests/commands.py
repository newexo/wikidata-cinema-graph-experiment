"""The commands the tests run, by the working names of what they do.

Every test reaches a command through here, so that moving a command changes
one line, not the tests that pin its behaviour.
"""

import sys

from .. import directories

# The scripts are not a package; they are run as files, so the tests import
# them from their directory.
sys.path.insert(0, str(directories.base("scripts")))

import build_professional_graph as build_professional_graph_script  # noqa: E402
import choose_core as choose_core_script  # noqa: E402
import decide_kind as decide_kind_script  # noqa: E402
import evidence as evidence_script  # noqa: E402
import fame_sheets as fame_sheets_script  # noqa: E402
import familiarity as familiarity_script  # noqa: E402
import familiarity_summary as familiarity_summary_script  # noqa: E402
import load_from_dump as load_from_dump_script  # noqa: E402
import measure_core as measure_core_script  # noqa: E402

load_from_dump = load_from_dump_script.main
decide_kind = decide_kind_script.main
choose_core = choose_core_script.main
build_professional_graph = build_professional_graph_script.main
measure_core = measure_core_script.main
fame_sheets = fame_sheets_script.main
familiarity = familiarity_script.main
evidence = evidence_script.main
familiarity_summary = familiarity_summary_script.main
