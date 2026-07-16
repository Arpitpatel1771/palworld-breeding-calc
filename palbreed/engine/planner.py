"""Planner: breeding tree, what-to-catch suggestions, and the cascade helper.

Output structures are plain dicts/dataclasses that the API layer serializes and
the frontend renders. Codenames are the join key throughout; display-name
translation happens at the API/render edge.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .breeding import BreedingEngine
from .reachability import MinGen, closure, closure_extend, min_generations


@dataclass
class TreeNode:
    codename: str
    owned: bool
    # If produced by breeding, the two parent subtrees; empty for leaves.
    parents: list["TreeNode"] = field(default_factory=list)
    # True when this is a leaf the user must still capture (not owned, no chain).
    to_catch: bool = False

    def to_dict(self) -> dict:
        return {
            "codename": self.codename,
            "owned": self.owned,
            "to_catch": self.to_catch,
            "parents": [p.to_dict() for p in self.parents],
        }


def build_tree(
    engine: BreedingEngine,
    owned: set[str],
    target: str,
    mingen: MinGen | None = None,
) -> TreeNode | None:
    """Build the shortest breeding tree for `target` given `owned`.

    Follows min-generation backpointers recursively. A node is a leaf if owned;
    otherwise it expands via its backpointer. Returns None if target is not
    reachable from owned.
    """
    if target not in engine.by_codename:
        return None
    mg = mingen or min_generations(engine, owned)
    if target not in mg.level:
        return None  # unreachable

    def expand(codename: str, seen: frozenset[str]) -> TreeNode:
        if codename in owned:
            return TreeNode(codename=codename, owned=True)
        pair = mg.parents.get(codename)
        if pair is None:
            # Reachable but no backpointer => it's an owned level-0 node (handled
            # above) or must be caught.
            return TreeNode(codename=codename, owned=False, to_catch=True)
        a, b = pair
        # Guard against pathological cycles (shouldn't happen with min-gen).
        next_seen = seen | {codename}
        parents = []
        for p in (a, b):
            if p in next_seen:
                parents.append(TreeNode(codename=p, owned=p in owned))
            else:
                parents.append(expand(p, next_seen))
        return TreeNode(codename=codename, owned=False, parents=parents)

    return expand(target, frozenset())


@dataclass
class CatchSuggestion:
    catch: str                  # codename to capture
    steps: int                  # breeding steps unlocked path costs
    combi_rank: int             # proxy for "how common/easy to catch"
    tree: TreeNode              # the tree that this capture unlocks

    def to_dict(self) -> dict:
        return {
            "catch": self.catch,
            "steps": self.steps,
            "combi_rank": self.combi_rank,
            "tree": self.tree.to_dict(),
        }


def _tree_size(node: TreeNode) -> int:
    """Number of breeding steps (internal nodes) in a tree."""
    if not node.parents:
        return 0
    return 1 + sum(_tree_size(p) for p in node.parents)


def what_to_catch(
    engine: BreedingEngine,
    owned: set[str],
    target: str,
    limit: int = 5,
) -> list[CatchSuggestion]:
    """Find single captures that unlock `target`.

    For each un-owned species C, test whether target is in closure(owned | {C}).
    Rank by fewest resulting steps, then by lower CombiRank (easier to catch).
    Returns up to `limit` suggestions, each with the unlocked tree.
    """
    suggestions: list[CatchSuggestion] = []
    # Close the current roster once. Each candidate only *extends* this base
    # (base is already closed, so base×base yields nothing), making the
    # reachability gate very cheap. The expensive min-gen/tree work then only
    # runs for candidates that actually unlock the target.
    base = closure(engine, owned)
    for c, sp in engine.by_codename.items():
        if c in owned:
            continue
        if target not in closure_extend(engine, base, {c}):
            continue
        new_owned = owned | {c}
        mg = min_generations(engine, new_owned)
        if target not in mg.level:
            continue
        tree = build_tree(engine, new_owned, target, mg)
        if tree is None:
            continue
        suggestions.append(
            CatchSuggestion(
                catch=c,
                steps=_tree_size(tree),
                combi_rank=sp.combi_rank,
                tree=tree,
            )
        )

    suggestions.sort(key=lambda s: (s.steps, s.combi_rank, s.catch))
    return suggestions[:limit]


def collect_cascade(tree: TreeNode, owned: set[str]) -> list[str]:
    """Every node codename in `tree` not already owned (dedup, deterministic).

    These are the intermediates + parents the user would gain by breeding the
    target. Order: leaves-first (dependencies before dependents), then by codename.
    """
    result: list[str] = []
    seen: set[str] = set()

    def walk(node: TreeNode) -> None:
        for p in node.parents:
            walk(p)
        if node.codename not in owned and node.codename not in seen:
            seen.add(node.codename)
            result.append(node.codename)

    walk(tree)
    return result
