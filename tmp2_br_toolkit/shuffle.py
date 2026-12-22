"""Choose which approved questions go into which positions: a pure function of its inputs.

The same candidates, positions, history, settings and seed always give the same batch, so a
batch can be reproduced from what the history stored.

Priority, from first to last:
1. never applied, the most recently added first;
2. applied fewer times;
3. out of the game for longer.
Ties are broken by the seed. Questions that left the game within the repeat interval are held
back while there are other candidates; relaxing the interval lets them in again.
"""

import random
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class Candidate:
    id: str
    options: int
    created_at: str
    topic: str | None = None
    difficulty: str | None = None
    applications: int = 0
    last_removed_at: str | None = None
    active: bool = False


@dataclass(frozen=True)
class Position:
    id: str
    options: int


@dataclass(frozen=True)
class Settings:
    size: int
    seed: str = ""
    topic: str | None = None
    difficulty: str | None = None
    include_active: bool = False
    repeat_days: int = 30
    relax_repeat: bool = False


@dataclass(frozen=True)
class Draw:
    seed: str
    placements: tuple[tuple[str, str], ...]
    requested: int
    eligible: int
    held_back: int
    compatible_positions: int
    excluded: dict[str, int] = field(default_factory=dict)

    @property
    def missing(self) -> int:
        return self.requested - len(self.placements)


def new_seed() -> str:
    return secrets.token_hex(4)


def _timestamp(value: str | None) -> float:
    return datetime.fromisoformat(value).timestamp() if value else 0.0


def priority(candidate: Candidate) -> tuple:
    if candidate.applications == 0:
        return (0, -_timestamp(candidate.created_at))
    return (1, candidate.applications, _timestamp(candidate.last_removed_at))


def draw(candidates: list[Candidate], positions: list[Position], settings: Settings, *, now: datetime | None = None) -> Draw:
    """Pick up to ``settings.size`` questions, each in a position with the same number of options."""
    if settings.size < 1:
        raise ValueError("O lote precisa de pelo menos uma pergunta.")
    if len({candidate.id for candidate in candidates}) != len(candidates):
        raise ValueError("Pergunta candidata repetida.")
    seed = settings.seed or new_seed()
    rng = random.Random(seed)
    now = now or datetime.now(UTC)
    recent_since = now - timedelta(days=max(settings.repeat_days, 0))
    option_counts = {position.options for position in positions}

    excluded = {"filters": 0, "active": 0, "incompatible": 0}
    eligible, held_back = [], []
    for candidate in sorted(candidates, key=lambda item: item.id):
        if (settings.topic and candidate.topic != settings.topic) or (
            settings.difficulty and candidate.difficulty != settings.difficulty
        ):
            excluded["filters"] += 1
        elif candidate.active and not settings.include_active:
            excluded["active"] += 1
        elif candidate.options not in option_counts:
            excluded["incompatible"] += 1
        elif (
            not settings.relax_repeat
            and candidate.last_removed_at
            and datetime.fromisoformat(candidate.last_removed_at) > recent_since
        ):
            held_back.append(candidate)
        else:
            eligible.append(candidate)

    tiebreak = {candidate.id: rng.random() for candidate in eligible}
    ordered = sorted(eligible, key=lambda item: (priority(item), tiebreak[item.id]))
    free = sorted(positions, key=lambda item: item.id)
    rng.shuffle(free)
    compatible = [position for position in free if any(candidate.options == position.options for candidate in eligible)]

    placements = []
    for candidate in ordered:
        if len(placements) == settings.size:
            break
        slot = next((position for position in free if position.options == candidate.options), None)
        if slot is None:
            continue
        free.remove(slot)
        placements.append((slot.id, candidate.id))

    usable_held = sum(1 for candidate in held_back if candidate.options in option_counts)
    return Draw(
        seed=seed,
        placements=tuple(placements),
        requested=settings.size,
        eligible=len(eligible),
        held_back=usable_held,
        compatible_positions=len(compatible),
        excluded=excluded,
    )
