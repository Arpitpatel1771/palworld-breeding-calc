"""Core data models for the breeding engine.

These are plain dataclasses on purpose: the engine stays pure-python and
dependency-free (no pydantic), so it can be unit-tested in isolation.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# Canonical short work-suitability keys, in Palworld's in-game display order.
# Palworld 1.0 has exactly these 12 work suitabilities (no "oil extraction");
# the dataset in ./data is normalized to these keys — single source of truth.
WORK_KEYS: tuple[str, ...] = (
    "kindling",
    "watering",
    "planting",
    "generating_electricity",
    "handiwork",
    "gathering",
    "lumbering",
    "mining",
    "medicine",
    "cooling",
    "transporting",
    "farming",
)


@dataclass(frozen=True)
class PalSpecies:
    codename: str            # internal id / join key, e.g. "BlackGriffon"
    display_name: str        # e.g. "Necromus"
    combi_rank: int          # breeding power
    order_index: int         # canonical order; used for tie-breaks
    work: dict[str, int]     # {"handiwork": 4, "mining": 3, ...}, levels 0-10
    breedable: bool = True
    verified: str | None = None  # "1.0-verified" | "pre-1.0-pending" | "unconfirmed"


@dataclass(frozen=True)
class SpecialCombo:
    parent_a: str            # codename
    parent_b: str            # codename (unordered match unless gender-locked)
    child: str               # codename
    # Gender fields carried through from the dataset but not used in v1 (see §4).
    # They are the seam for adding gender-locked specials later.
    gender_a: str | None = None
    gender_b: str | None = None


@dataclass
class RosterState:
    """Persisted user state (mirrors ./state/roster.json)."""

    owned: set[str] = field(default_factory=set)      # codenames the user has
    completed: set[str] = field(default_factory=set)  # codenames marked bred
