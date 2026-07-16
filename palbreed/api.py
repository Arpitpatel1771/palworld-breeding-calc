"""FastAPI app: thin API over the pure engine + persisted roster; serves the SPA.

Codenames are the join key internally; display names are attached only at the
response edge. State changes persist to ./state/roster.json immediately.
"""

from __future__ import annotations

import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .data_loader import load_all
from .engine.breeding import BreedingEngine
from .engine.models import WORK_KEYS, PalSpecies
from .engine.planner import build_tree, collect_cascade, what_to_catch
from .engine.reachability import min_generations
from .index_store import load_or_build_pair_table
from .store import RosterStore

_FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"


class AppState:
    engine: BreedingEngine
    pals: list[PalSpecies]
    by_codename: dict[str, PalSpecies]
    store: RosterStore


state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    pals, combos = load_all()
    # Load (or transparently rebuild) the fs-backed pair table for fast breed().
    pair_table = load_or_build_pair_table(pals, combos)
    engine = BreedingEngine.build(pals, combos, pair_table=pair_table)
    state.engine = engine
    state.pals = pals
    state.by_codename = {p.codename: p for p in pals}
    state.store = RosterStore()
    yield


app = FastAPI(title="Palworld Breeding Planner", lifespan=lifespan)


# ---------------------------------------------------------------------------- #
# Serialization helpers
# ---------------------------------------------------------------------------- #
def _pal_public(p: PalSpecies) -> dict:
    return {
        "codename": p.codename,
        "display_name": p.display_name,
        "combi_rank": p.combi_rank,
        "order_index": p.order_index,
        "work": p.work,
        "breedable": p.breedable,
        "verified": p.verified,
    }


def _name(codename: str) -> str:
    p = state.by_codename.get(codename)
    return p.display_name if p else codename


def _decorate_tree(node_dict: dict) -> dict:
    """Attach display names to a serialized tree recursively."""
    node_dict["display_name"] = _name(node_dict["codename"])
    for child in node_dict.get("parents", []):
        _decorate_tree(child)
    return node_dict


# ---------------------------------------------------------------------------- #
# Request models
# ---------------------------------------------------------------------------- #
class RosterBody(BaseModel):
    owned: list[str]


class CompleteBody(BaseModel):
    commit: bool = False
    selected: list[str] | None = None  # subset to add on commit


# ---------------------------------------------------------------------------- #
# Endpoints
# ---------------------------------------------------------------------------- #
@app.get("/api/pals")
def get_pals() -> dict:
    pals = sorted(state.pals, key=lambda p: (p.order_index, p.codename))
    return {"work_keys": list(WORK_KEYS), "pals": [_pal_public(p) for p in pals]}


@app.get("/api/roster")
def get_roster() -> dict:
    st = state.store.state
    return {"owned": sorted(st.owned), "completed": sorted(st.completed)}


@app.post("/api/roster")
def set_roster(body: RosterBody) -> dict:
    valid = {c for c in body.owned if c in state.by_codename}
    state.store.set_owned(valid)
    return {"owned": sorted(valid), "completed": sorted(state.store.state.completed)}


_WORK_FILTER_RE = re.compile(r"^\s*([a-z_]+)\s*(>=|<=|==|>|<|=)\s*(\d+)\s*$")


def _parse_work_filters(exprs: list[str]) -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    for e in exprs:
        m = _WORK_FILTER_RE.match(e)
        if not m:
            raise HTTPException(400, f"bad work filter: {e!r}")
        key, op, val = m.group(1), m.group(2), int(m.group(3))
        if key not in WORK_KEYS:
            raise HTTPException(400, f"unknown work key: {key!r}")
        out.append((key, "==" if op == "=" else op, val))
    return out


def _work_passes(work: dict[str, int], filters: list[tuple[str, str, int]]) -> bool:
    for key, op, val in filters:
        lvl = work.get(key, 0)
        if op == ">=" and not lvl >= val:
            return False
        if op == "<=" and not lvl <= val:
            return False
        if op == ">" and not lvl > val:
            return False
        if op == "<" and not lvl < val:
            return False
        if op == "==" and not lvl == val:
            return False
    return True


@app.get("/api/reachable")
def get_reachable(
    work: list[str] = Query(default=[]),
    sort: str | None = None,
    hide_owned: bool = False,
) -> dict:
    owned = set(state.store.state.owned)
    mg = min_generations(state.engine, owned)
    filters = _parse_work_filters(work)

    rows: list[dict] = []
    for codename, level in mg.level.items():
        p = state.by_codename.get(codename)
        if p is None:
            continue
        is_owned = codename in owned
        if hide_owned and is_owned:
            continue
        if not _work_passes(p.work, filters):
            continue
        rows.append(
            {
                **_pal_public(p),
                "level": level,
                "owned": is_owned,
            }
        )

    if sort and sort in WORK_KEYS:
        rows.sort(key=lambda r: (-r["work"].get(sort, 0), r["order_index"]))
    else:
        rows.sort(key=lambda r: (r["level"], r["order_index"]))

    return {"count": len(rows), "reachable": rows}


@app.get("/api/target/{codename}")
def get_target(codename: str) -> dict:
    if codename not in state.by_codename:
        raise HTTPException(404, f"unknown pal: {codename}")
    owned = set(state.store.state.owned)
    mg = min_generations(state.engine, owned)

    if codename in mg.level:
        tree = build_tree(state.engine, owned, codename, mg)
        return {
            "codename": codename,
            "display_name": _name(codename),
            "reachable": True,
            "tree": _decorate_tree(tree.to_dict()) if tree else None,
        }

    # Unreachable -> what to catch.
    suggestions = what_to_catch(state.engine, owned, codename, limit=5)
    return {
        "codename": codename,
        "display_name": _name(codename),
        "reachable": False,
        "to_catch": [
            {
                "catch": s.catch,
                "catch_display_name": _name(s.catch),
                "steps": s.steps,
                "combi_rank": s.combi_rank,
                "tree": _decorate_tree(s.tree.to_dict()),
            }
            for s in suggestions
        ],
    }


@app.post("/api/target/{codename}/complete")
def complete_target(codename: str, body: CompleteBody) -> dict:
    if codename not in state.by_codename:
        raise HTTPException(404, f"unknown pal: {codename}")
    owned = set(state.store.state.owned)
    mg = min_generations(state.engine, owned)
    if codename not in mg.level:
        raise HTTPException(400, f"{codename} is not reachable from current roster")

    tree = build_tree(state.engine, owned, codename, mg)
    if tree is None:
        raise HTTPException(400, "could not build tree")
    candidates = collect_cascade(tree, owned)

    if not body.commit:
        # Dry run: return the candidate cascade for the confirm dialog.
        return {
            "codename": codename,
            "committed": False,
            "candidates": [
                {"codename": c, "display_name": _name(c)} for c in candidates
            ],
        }

    # Commit: add the user-selected subset (default: all candidates).
    chosen = body.selected if body.selected is not None else candidates
    chosen_valid = {c for c in chosen if c in set(candidates)} | {codename}
    state.store.add_owned(chosen_valid)
    state.store.mark_completed(codename)

    new_owned = set(state.store.state.owned)
    new_mg = min_generations(state.engine, new_owned)
    return {
        "codename": codename,
        "committed": True,
        "added": sorted(chosen_valid),
        "reachable_count": len(new_mg.level),
    }


# ---------------------------------------------------------------------------- #
# Static frontend (mounted last so /api/* wins)
# ---------------------------------------------------------------------------- #
@app.get("/")
def index() -> FileResponse:
    return FileResponse(_FRONTEND_DIR / "index.html")


app.mount("/", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="static")
