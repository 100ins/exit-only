"""Prepare one draft for publication, keeping its original contents for replay."""

from copy import deepcopy

from .generation import compile_game, generation_settings, repair_narrative
from .repair import repair_structure


def prepare_game(draft, settings):
    """Return the compiled game and the list of local changes. No network access."""
    settings = generation_settings(settings)
    try:
        return compile_game(draft, settings), []
    except ValueError:
        repaired = deepcopy(draft)
        changes = []
        repair_structure(repaired, changes)
        repair_narrative(repaired, settings, changes)
        if not changes:
            raise
    return compile_game(repaired, settings), changes
