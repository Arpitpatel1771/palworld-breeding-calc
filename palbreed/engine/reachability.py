"""Reachability & shortest-chain computations over the breeding graph.

All functions are pure: they take an engine + an owned set and return data.
No caching of user state here; the API layer owns that.
"""

from __future__ import annotations

from dataclasses import dataclass

from .breeding import BreedingEngine


def _closure_core(
    engine: BreedingEngine, s: set[str], frontier: list[str]
) -> set[str]:
    """Grow `s` to a fixed point, starting from an unsettled `frontier`.

    Each newly-added member is paired against every current member; only pairs
    involving a frontier member are examined, so already-settled pairs aren't
    re-checked.
    """
    breed = engine.breed
    while frontier:
        new_frontier: list[str] = []
        members = list(s)
        for a in frontier:
            for b in members:
                child = breed(a, b)
                if child is not None and child not in s:
                    s.add(child)
                    new_frontier.append(child)
        frontier = new_frontier
    return s


def closure(engine: BreedingEngine, owned: set[str]) -> set[str]:
    """Transitive breeding closure of `owned`.

    Repeat until stable: for every pair (a, b) in S, add breed(a, b).
    Same-species pairs add nothing new (expected).
    """
    s: set[str] = {c for c in owned if c in engine.by_codename}
    return _closure_core(engine, s, list(s))


def closure_extend(
    engine: BreedingEngine, base_closed: set[str], extra: set[str]
) -> set[str]:
    """Closure of `base_closed ∪ extra`, reusing an already-closed base set.

    `base_closed` must already be closed under breeding (e.g. the output of
    `closure`). Since base×base yields nothing new, only the freshly-added
    species need to be paired against the set — a big speedup for what-to-catch,
    which extends the same base with one candidate at a time.
    """
    s = set(base_closed)
    frontier: list[str] = []
    for c in extra:
        if c in engine.by_codename and c not in s:
            s.add(c)
            frontier.append(c)
    return _closure_core(engine, s, frontier)


@dataclass
class MinGen:
    """Result of the min-generation BFS."""

    level: dict[str, int]                       # codename -> generation (owned = 0)
    parents: dict[str, tuple[str, str]]         # codename -> producing pair (backptr)


def min_generations(engine: BreedingEngine, owned: set[str]) -> MinGen:
    """BFS by generation.

    owned species = level 0. A species reaches level k+1 the first time it is
    producible by a pair whose *both* parents are already at level <= k. Records
    the producing pair as a backpointer for chain reconstruction.

    Frontier-optimized: at each generation only the newly-reached species (the
    current frontier) are paired against everything available so far. Pairs whose
    both parents were reached in earlier generations were already examined, so
    they're never re-checked — this makes the whole BFS ~O(n^2) instead of
    O(generations * n^2).
    """
    level: dict[str, int] = {}
    parents: dict[str, tuple[str, str]] = {}
    breed = engine.breed

    frontier: list[str] = []
    for c in owned:
        if c in engine.by_codename and c not in level:
            level[c] = 0
            frontier.append(c)

    gen = 0
    while frontier:
        available = list(level)  # everything at level <= gen
        next_frontier: list[str] = []
        for a in frontier:
            # Pairing frontier(level==gen) x available(level<=gen) covers every
            # pair that first becomes fully-available at this generation.
            for b in available:
                child = breed(a, b)
                if child is None or child in level:
                    continue
                level[child] = gen + 1
                parents[child] = (a, b)
                next_frontier.append(child)
        gen += 1
        frontier = next_frontier

    return MinGen(level=level, parents=parents)
