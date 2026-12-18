"""Award roots: the awards whose categories stage 1 keeps links for.

A category is linked to its award by "instance of" (P31) or "part of" (P361),
inconsistently, so stage 1 keeps both kinds of link from any item that points
at a root. Stage 3 decides which categories count. The roots beyond the core
are the plan's candidates for widening it, kept now so that widening needs no
new pass over the dump. A festival's single top prize, such as the Palme d'Or,
is an award in its own right, not a root; its award statements are kept anyway.
"""

ACADEMY_AWARDS = "Q19020"
BAFTA_FILM_AWARDS = "Q732997"
GOLDEN_GLOBES = "Q1011547"

CORE_AWARD_ROOTS = frozenset({ACADEMY_AWARDS, BAFTA_FILM_AWARDS, GOLDEN_GLOBES})

OTHER_AWARD_ROOTS = frozenset(
    {
        "Q268200",  # Actor Awards, formerly the Screen Actors Guild Awards
        "Q7585305",  # Critics' Choice Awards
        "Q311836",  # Film Independent Spirit Awards
        "Q286069",  # AACTA Awards
        "Q3459735",  # Canadian Screen Awards
        "Q2639596",  # Irish Film & Television Awards
        "Q189887",  # Sundance Film Festival
    }
)

AWARD_ROOTS = CORE_AWARD_ROOTS | OTHER_AWARD_ROOTS
