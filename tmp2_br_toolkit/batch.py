"""Turn a shuffle draw into the state each position should reach, and only the changes needed.

The base is always the game's original plus, when chosen, the approved corrections. A new batch
replaces the previous one: its positions that the draw does not reuse go back to the base.
"""

from dataclasses import dataclass

QUESTION, CORRECTION, ORIGINAL = "question", "correction", "original"


@dataclass(frozen=True)
class Target:
    kind: str
    id: str | None = None


def plan_batch(
    placements: dict[str, str],
    installed: dict[str, str],
    pool: set[str],
    corrections: dict[str, str],
    *,
    with_corrections: bool,
) -> dict[str, Target]:
    """Positions whose content must change, and what each must hold afterwards.

    ``placements`` maps positions to the drawn questions, ``installed`` maps positions to what
    the toolkit put there (questions of the pool or corrections), and ``corrections`` maps
    positions to their approved correction for the original currently in the game.
    """
    def base(slot: str) -> Target:
        if slot in corrections and (with_corrections or installed.get(slot) == corrections[slot]):
            return Target(CORRECTION, corrections[slot])
        return Target(ORIGINAL)

    desired = {slot: Target(QUESTION, question) for slot, question in placements.items()}
    for slot, question in installed.items():
        if slot not in desired and question in pool:
            desired[slot] = base(slot)
    if with_corrections:
        for slot in corrections:
            desired.setdefault(slot, base(slot))
    return {slot: target for slot, target in desired.items() if target.id != installed.get(slot)}
