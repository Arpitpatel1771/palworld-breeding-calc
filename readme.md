# Palworld Breeding Planner — Build Spec (v2: local web app)

You are Claude Code. Build a **locally-hosted web app** that helps a player plan
Palworld 1.0 breeding. The player picks which Pals they own from a list (no save file
needed), then explores what they can breed toward, filters by work suitability, views a
breeding tree for a target Pal, and marks breeds done — which folds the bred Pals back
into their roster. State persists to disk. Single user, localhost, no auth.

Follow the build order in §8, verifying each stage before moving on. Inspect the real
dataset in `./data/` before writing the loader.

---

## 0. What we're building

A FastAPI backend + light frontend providing:

1. **Roster picker** — a searchable, filterable checklist of all Pals; tick the ones you
   own. Persisted to disk; survives refresh/restart.
2. **Reachable view** — given your roster, the full set of species you can *eventually*
   breed toward (transitive closure), filterable/sortable by work suitability
   (e.g. "reachable Pals with Handiwork ≥ 3, sorted by Mining").
3. **Target view** — pick a target Pal (e.g. Anubis). If reachable, render its **breeding
   tree** (shortest chain down to leaves that are either owned or must be captured). If
   not reachable, show which single Pal to capture to unlock it.
4. **Mark-done cascade** — a "mark bred" action on a target's tree. It gathers every node
   in *that tree* you don't already own (both parents + intermediates), shows them in a
   confirm dialog where you tick all / some / none, and adds the confirmed set to your
   roster, then recomputes.

The interesting logic is the breeding engine (§4, §6). The rest is a thin API + UI over
static data plus a persisted owned-set.

---

## 1. Environment & constraints

- **Platform:** runs on the user's machine (Windows), Python **3.11+**, served on
  `localhost`.
- **Backend deps allowed:** `fastapi`, `uvicorn`, `pydantic`. Keep the **breeding engine
  itself pure-Python and dependency-free** so it stays unit-testable in isolation.
- **Frontend:** keep it light. A single-page app is fine — vanilla JS + fetch, or a
  minimal setup. For the tree, an SVG/`d3`-style render or a simple nested layout; your
  call, but don't pull in a heavy framework for this.
- **Persistence:** a JSON file on disk (`./state/roster.json`) holding the owned-set and
  completed-set. Load on startup, write on change. No database.
- Runs fully offline once the dataset is in place.

---

## 2. Data source (static game data — acquire once, do NOT datamine unless forced)

The app needs, per Pal: internal **codename**, display name, **CombiRank** (breeding
power), **work-suitability** levels (0–10), and a canonical **order index** for
tie-breaks; plus the **special-combo override table**. This is static per game patch.

**Sourcing (in priority order):**
1. **Use an existing 1.0 dataset.** The community datamined 1.0 within days of the
   July 10 2026 launch; multiple calculators run on a "299-breedable-Pal" dataset dated
   ~July 13 2026. Prefer a clean machine-readable JSON if one exists on GitHub. **Before
   trusting any repo, verify it is actually 1.0:** it must contain ~299 Pals (not 138 —
   that's the pre-1.0 signature) and have commits after July 10 2026. The older paldex
   JSON repos may still be pre-1.0; check, don't assume.
2. **If no clean 1.0 JSON exists,** scrape one 1.0 calculator's tables once into local
   JSON under `./data/`. Record the source and date in a comment/header.
3. **Datamining game files is a last resort** (only if 1 and 2 fail or you want
   guaranteed completeness). It's a manual FModel step, not automatable here.

**Caveat to preserve:** some 1.0 rows are still provisional. If the source tags rows as
`1.0-verified` / `pre-1.0-pending` / `unconfirmed`, keep that field and surface it in the
UI so the user doesn't commit resources to an unverified combo.

Put the final normalized data in `./data/pals.json` + `./data/combos.json` (your
schema, §3). Isolate all raw-source quirks in a one-time loader/normalizer so the rest
of the app only sees the clean schema.

---

## 3. Internal schemas

```python
class PalSpecies(BaseModel):
    codename: str            # internal id / join key, e.g. "BlackGriffon"
    display_name: str        # e.g. "Necromus"
    combi_rank: int          # breeding power
    order_index: int         # canonical order; used for tie-breaks
    work: dict[str, int]     # {"handiwork": 4, "mining": 3, ...}, levels 0-10
    breedable: bool = True
    verified: str | None = None  # "1.0-verified" | "pre-1.0-pending" | "unconfirmed"

class SpecialCombo(BaseModel):
    parent_a: str            # codename
    parent_b: str            # codename (unordered match unless gender-locked)
    child: str               # codename
    # gender fields optional; deferred in v1 (see §4)

# Persisted state (./state/roster.json)
class RosterState(BaseModel):
    owned: set[str]          # codenames the user has
    completed: set[str]      # codenames the user has marked bred
```

Normalize work keys to short lowercase names: `handiwork, mining, transporting,
kindling, watering, generating_electricity, planting, cooling, medicine, gathering,
lumbering, oil_extraction, farming`. Keep the raw→short mapping in one place.

The join key everywhere is the **codename**, never the display name. Only translate to
display name at the response/render edge.

---

## 4. Breeding rules (implement exactly)

Given two parent codenames A and B, the child is decided in this priority order:

1. **Same species:** A == B → child is A.
2. **Special combo:** if (A, B) is in the special table (unordered) → that row's child.
   Specials override the formula.
3. **Formula:** `target = floor((rank_A + rank_B + 1) / 2)`; child = the breedable
   species whose `combi_rank` is closest to `target`; **tie-break → lower `order_index`**.

**Gender: deferred in v1.** Assume any owned species can supply both sexes (true in
practice via re-breeding). Do not model M/F in the roster or reachability. Leave a clear
seam to add gender-locked special combos later. State this assumption in a comment.

**Out of scope entirely:** Mutation (the 1.0 random mutated-egg mechanic), passive-skill
inheritance, IVs. Species prediction only.

---

## 5. Architecture

```
palbreed/
  engine/                 # pure-python, no fastapi imports
    models.py             # PalSpecies, SpecialCombo (plain dataclasses ok here)
    breeding.py           # breed(a,b), reverse index
    reachability.py       # closure, min-generation levels, chain reconstruction
    planner.py            # target -> tree | what-to-catch; cascade helper
  data_loader.py          # ./data/*.json -> engine models (source quirks isolated here)
  store.py                # load/save RosterState to ./state/roster.json
  api.py                  # FastAPI app + endpoints, serves frontend
  frontend/               # static SPA (index.html, app.js, styles)
data/                     # pals.json, combos.json (the 1.0 dataset)
state/                    # roster.json (persisted owned/completed)
tests/
  test_breeding.py
```

`breeding.py` precomputes on load: `by_codename`, a breedable list sorted by
`(combi_rank, order_index)` for fast nearest-rank lookup, and a
`reverse_index: dict[child, list[(parentA, parentB)]]` built by iterating every unordered
breedable pair once (~299²/2 ≈ 45k, trivial) and merging in special combos.

**API endpoints:**
- `GET  /api/pals` — full pal DB for the picker (display name, work, verified status).
- `GET  /api/roster` — current owned + completed sets.
- `POST /api/roster` — set/replace owned set (from the picker). Persists.
- `GET  /api/reachable?work=handiwork>=3&sort=mining&hide_owned=true` — computed list.
- `GET  /api/target/{codename}` — returns either a breeding tree (nested) or, if
  unreachable, a `to_catch` suggestion list (each with the resulting tree).
- `POST /api/target/{codename}/complete` — mark bred: returns the candidate cascade list
  (tree nodes not yet owned). Body then re-POSTed with the user-selected subset to commit.
  Adds to owned + completed, persists, returns updated reachable summary.

---

## 6. Algorithms

**Reachability closure.** Seed set `S` with owned codenames. Repeat until stable: for every
pair (a,b) in S, add `breed(a,b)`. Return S. (Same-species adds nothing — expected.)

**Min-generation level (for shortest chains).** BFS by generation: owned species = level 0;
a species reaches level k+1 the first time it's producible by a pair whose *both* parents
are already ≤ level k. Store the producing pair as a backpointer.

**Breeding tree (target view).** From the target, follow backpointers recursively; each
parent is a leaf if owned, else expands via its own backpointer. Emit as a nested
structure the frontend can render. Prefer fewest total steps (min-gen backpointers bias
toward this).

**What-to-catch (target unreachable).** For each un-owned species C, test whether
`target ∈ closure(owned ∪ {C})`; collect all that work. Rank by fewest resulting steps,
then optionally by "easier to catch" (lower CombiRank / commonly wild). Return the top few,
each with the tree that C unlocks. If no single capture works, say so; bounded pair-search
is a stretch goal.

**Cascade on complete.** Given the tree the user marked done, collect every node codename
in it not already in `owned`. That's the candidate list. After the user confirms a subset,
union it into `owned`, add the target to `completed`, persist, recompute.

---

## 7. UI behavior

- **Picker:** searchable list of all Pals with work-suitability filters; checkbox = owned.
  Show verified-status badges. Changes POST to `/api/roster` and persist.
- **Reachable tab:** table of reachable species with work columns; client or server-side
  filter/sort; option to hide already-owned.
- **Target tab:** pick a Pal → render the breeding tree (owned leaves and to-catch leaves
  visually distinct). "Mark bred" opens the cascade confirm dialog (tick all/some/none).
- **Unreachable target:** show the to-catch suggestions, each expandable into its tree.
- Deterministic ordering everywhere; translate codenames → display names at render.

---

## 8. Build order (verify each before moving on)

1. **Data sourcing + loader.** Acquire/validate a 1.0 dataset (§2), normalize to
   `data/pals.json` + `data/combos.json`, write `data_loader.py`. Acceptance: ~299 Pals
   loaded; Anubis has sane rank/work/display name; special table non-empty.
2. **Breeding engine + tests.** `breed(a,b)` + reverse index (§4/§5) with known-answer
   tests (user-supplied verified combos). Acceptance: tests pass.
3. **Reachability + planner.** Closure, min-gen, tree, what-to-catch, cascade helper (§6).
   Acceptance: from a small hand-set roster, a reachable target yields a tree; an excluded
   one yields a capture suggestion.
4. **Store + roster API.** `store.py` persistence + `/api/roster` + `/api/pals`.
   Acceptance: set roster, restart server, roster survives.
5. **Reachable + target APIs.** Wire §5 endpoints. Acceptance: endpoints return correct
   trees/lists for the hand-set roster.
6. **Frontend.** Picker → reachable → target tabs, tree render, cascade dialog (§7).
   Acceptance: full loop works in the browser and persists across refresh.

---

## 9. Testing

`tests/test_breeding.py` with known-answer cases (user supplies a few verified 1.0 combos):
same-species returns itself; a known special combo returns its special child; a known
formula pair returns the expected child, including a tie-break case. A few correct anchors
beat broad tests.

---

## 10. Non-goals / do not do

- No save-file parsing — the roster is chosen manually.
- No datamining code — sourcing the dataset is a one-time manual/loader step (§2).
- No mutation / passive / IV prediction. Species only.
- No gender modeling in v1 (leave a seam for gender-locked specials).
- No database, no auth, no cloud — localhost + a JSON file.
- Don't hardcode Pal stats/combos in source — everything comes from `./data/`.
- Don't trust a dataset as 1.0 without checking Pal count (~299) and commit date.