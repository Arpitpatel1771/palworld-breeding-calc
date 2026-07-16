"""Load ./data/*.json into engine models. Source quirks isolated here.

The dataset shipped in ./data is already normalized to the internal schema
(codename join key, short lowercase work keys, combi_rank, order_index). Source:
tylercamp/palcalc db v26, verified 1.0 (299 breedable Pals, combos replay
44851/44851 pair rows exactly). If a future raw source differs, adapt the
normalization in `_normalize_pal` / `_normalize_combo` only; the rest of the app
sees the clean schema.
"""

from __future__ import annotations

import json
from pathlib import Path

from .engine.models import WORK_KEYS, PalSpecies, SpecialCombo

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _normalize_pal(raw: dict) -> PalSpecies:
    # Fill any missing work keys with 0 so every Pal exposes the full set.
    work = {k: int(raw.get("work", {}).get(k, 0)) for k in WORK_KEYS}
    return PalSpecies(
        codename=raw["codename"],
        display_name=raw["display_name"],
        combi_rank=int(raw["combi_rank"]),
        order_index=int(raw["order_index"]),
        work=work,
        breedable=bool(raw.get("breedable", True)),
        verified=raw.get("verified"),
    )


def _normalize_combo(raw: dict) -> SpecialCombo:
    return SpecialCombo(
        parent_a=raw["parent_a"],
        parent_b=raw["parent_b"],
        child=raw["child"],
        gender_a=raw.get("gender_a"),
        gender_b=raw.get("gender_b"),
    )


def load_pals(data_dir: Path | None = None) -> list[PalSpecies]:
    path = (data_dir or _DATA_DIR) / "pals.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = doc["pals"] if isinstance(doc, dict) else doc
    return [_normalize_pal(r) for r in rows]


def load_combos(data_dir: Path | None = None) -> list[SpecialCombo]:
    path = (data_dir or _DATA_DIR) / "combos.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = doc["combos"] if isinstance(doc, dict) else doc
    return [_normalize_combo(r) for r in rows]


def load_all(data_dir: Path | None = None) -> tuple[list[PalSpecies], list[SpecialCombo]]:
    return load_pals(data_dir), load_combos(data_dir)
