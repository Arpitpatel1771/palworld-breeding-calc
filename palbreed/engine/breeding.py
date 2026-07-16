"""The breeding engine: breed(a, b) plus precomputed lookup structures.

Rules (implemented exactly, in priority order — see spec §4):

1. Same species:  A == B  -> child is A.
2. Special combo: if (A, B) is in the special table (unordered) -> that child.
                  Specials override the formula.
3. Formula:       target = floor((rank_A + rank_B + 1) / 2)
                  child = breedable species whose combi_rank is closest to target;
                  tie-break -> lower order_index.

Gender is deferred in v1: any owned species is assumed to supply both sexes, so
special combos are matched unordered and gender fields are ignored. The seam for
gender-locked specials is `SpecialCombo.gender_a/gender_b`, carried but unused.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass

from .models import PalSpecies, SpecialCombo


def _pair_key(a: str, b: str) -> tuple[str, str]:
    """Unordered key for a parent pair."""
    return (a, b) if a <= b else (b, a)


@dataclass
class BreedingEngine:
    by_codename: dict[str, PalSpecies]
    # breedable species sorted by (combi_rank, order_index) for nearest-rank lookup
    _breedable_sorted: list[PalSpecies]
    _sorted_ranks: list[int]
    # unordered special-combo lookup
    _specials: dict[tuple[str, str], str]
    # Optional precomputed unordered pair -> child table (fs-backed index). When
    # present, breed() is an O(1) dict lookup instead of the rule computation.
    # This is the hot-path accelerator for closure / what-to-catch.
    _pair_table: dict[tuple[str, str], str] | None = None

    @classmethod
    def build(
        cls,
        species: list[PalSpecies],
        specials: list[SpecialCombo],
        pair_table: dict[tuple[str, str], str] | None = None,
    ) -> "BreedingEngine":
        by_codename = {s.codename: s for s in species}
        breedable_sorted = sorted(
            (s for s in species if s.breedable),
            key=lambda s: (s.combi_rank, s.order_index),
        )
        sorted_ranks = [s.combi_rank for s in breedable_sorted]
        specials_map: dict[tuple[str, str], str] = {}
        for c in specials:
            specials_map[_pair_key(c.parent_a, c.parent_b)] = c.child
        return cls(
            by_codename=by_codename,
            _breedable_sorted=breedable_sorted,
            _sorted_ranks=sorted_ranks,
            _specials=specials_map,
            _pair_table=pair_table,
        )

    def attach_pair_table(self, pair_table: dict[tuple[str, str], str]) -> None:
        """Attach an fs-loaded pair table to accelerate breed() lookups."""
        self._pair_table = pair_table

    # ------------------------------------------------------------------ #
    # Core breed rule
    # ------------------------------------------------------------------ #
    def breed(self, a: str, b: str) -> str | None:
        """Return the child codename for parents (a, b), or None if unknown parents.

        Fast path: an O(1) lookup in the precomputed pair table if attached.
        Slow path: same-species / specials / nearest-rank formula.
        """
        table = self._pair_table
        if table is not None:
            if a not in self.by_codename or b not in self.by_codename:
                return None
            return table.get(_pair_key(a, b))
        return self._breed_compute(a, b)

    def _breed_compute(self, a: str, b: str) -> str | None:
        """Rule-based breed (spec §4). Used to build the table and as fallback."""
        pa = self.by_codename.get(a)
        pb = self.by_codename.get(b)
        if pa is None or pb is None:
            return None

        # 1. Same species.
        if a == b:
            return a

        # 2. Special combo (unordered).
        special = self._specials.get(_pair_key(a, b))
        if special is not None:
            return special

        # 3. Formula: nearest breedable rank to target, tie-break lower order_index.
        target = (pa.combi_rank + pb.combi_rank + 1) // 2
        return self._nearest_by_rank(target)

    def compute_pair_table(self) -> dict[tuple[str, str], str]:
        """Compute the full unordered pair -> child table via the rules.

        Includes same-species self-pairs and special combos. Roster-independent,
        so it can be persisted to disk and reused across runs.
        """
        table: dict[tuple[str, str], str] = {}
        codes = [s.codename for s in self._breedable_sorted]
        for i, a in enumerate(codes):
            for j in range(i, len(codes)):
                b = codes[j]
                child = self._breed_compute(a, b)
                if child is not None:
                    table[_pair_key(a, b)] = child
        # Specials whose parents aren't in the breedable-sorted pool.
        for (pa, pb), child in self._specials.items():
            if pa in self.by_codename and pb in self.by_codename:
                table[_pair_key(pa, pb)] = child
        return table

    def _nearest_by_rank(self, target: int) -> str | None:
        ranks = self._sorted_ranks
        pool = self._breedable_sorted
        if not pool:
            return None

        # `i` = first index whose rank >= target. So pool[i] is the nearest
        # candidate at-or-above target, pool[i-1] the nearest strictly below.
        i = bisect.bisect_left(ranks, target)

        best_dist: int | None = None
        winning_ranks: set[int] = set()
        for idx in (i - 1, i):
            if 0 <= idx < len(pool):
                d = abs(pool[idx].combi_rank - target)
                if best_dist is None or d < best_dist:
                    best_dist = d
                    winning_ranks = {pool[idx].combi_rank}
                elif d == best_dist:
                    winning_ranks.add(pool[idx].combi_rank)

        # Among every species whose rank achieves the best distance (there can be
        # several sharing a rank, or an equidistant rank on each side), the
        # tie-break is the lowest order_index. pool is sorted by
        # (combi_rank, order_index), so scanning the relevant blocks and taking
        # the min order_index is exact.
        best: PalSpecies | None = None
        for s in pool:
            if s.combi_rank in winning_ranks:
                if best is None or s.order_index < best.order_index:
                    best = s
        return best.codename if best else None

    # ------------------------------------------------------------------ #
    # Reverse index: child -> list of unordered parent pairs that make it
    # ------------------------------------------------------------------ #
    def build_reverse_index(self) -> dict[str, list[tuple[str, str]]]:
        """child_codename -> list of unordered (parentA, parentB) pairs.

        Iterates every unordered breedable pair once (~299^2/2 ~ 45k, trivial),
        then merges in special combos. Includes same-species self-pairs.
        """
        reverse: dict[str, list[tuple[str, str]]] = {}

        # Fast path: derive straight from the precomputed table.
        if self._pair_table is not None:
            for pair, child in self._pair_table.items():
                reverse.setdefault(child, []).append(pair)
            return reverse

        pool = [s.codename for s in self._breedable_sorted]

        for i, a in enumerate(pool):
            for j in range(i, len(pool)):
                b = pool[j]
                child = self.breed(a, b)
                if child is None:
                    continue
                reverse.setdefault(child, []).append(_pair_key(a, b))

        # Specials are already produced by breed() above (breed() checks the
        # special table), so they're covered. But ensure any special child whose
        # parents aren't both "breedable"-flagged is still present.
        for (pa, pb), child in self._specials.items():
            if pa in self.by_codename and pb in self.by_codename:
                lst = reverse.setdefault(child, [])
                key = _pair_key(pa, pb)
                if key not in lst:
                    lst.append(key)

        return reverse
