"""Filesystem-backed breeding index (performance accelerator).

The breeding rules are static per game patch, so the full unordered
pair -> child table (~45k entries) is roster-independent and can be precomputed
once and reused across runs. Loading it turns breed() into an O(1) dict lookup,
which is what makes closure / reachability / what-to-catch fast.

The index is fingerprinted against the raw data files (pals.json + combos.json).
If either changes, the fingerprint mismatches and the index is transparently
rebuilt. This module never writes into ./data — the cache lives in ./index.

File format (./index/breeding_index.json):
    {
      "version": 1,
      "fingerprint": "<sha256 of pals.json + combos.json>",
      "pals_count": 299,
      "pairs": {"CodeA|CodeB": "ChildCode", ...}   # keys sorted "a|b"
    }
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .engine.breeding import BreedingEngine
from .engine.models import PalSpecies, SpecialCombo

_INDEX_VERSION = 1
_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DATA_DIR = _ROOT / "data"
_DEFAULT_INDEX_DIR = _ROOT / "index"
_INDEX_FILENAME = "breeding_index.json"

_KEY_SEP = "|"


def data_fingerprint(data_dir: Path | None = None) -> str:
    """SHA-256 over the raw pals.json + combos.json bytes."""
    d = data_dir or _DEFAULT_DATA_DIR
    h = hashlib.sha256()
    for name in ("pals.json", "combos.json"):
        h.update((d / name).read_bytes())
    return h.hexdigest()


def _table_to_json(table: dict[tuple[str, str], str]) -> dict[str, str]:
    return {f"{a}{_KEY_SEP}{b}": child for (a, b), child in table.items()}


def _table_from_json(obj: dict[str, str]) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for key, child in obj.items():
        a, b = key.split(_KEY_SEP, 1)
        out[(a, b)] = child
    return out


def _build_table(
    pals: list[PalSpecies], combos: list[SpecialCombo]
) -> dict[tuple[str, str], str]:
    engine = BreedingEngine.build(pals, combos)  # no table -> uses the rules
    return engine.compute_pair_table()


def load_or_build_pair_table(
    pals: list[PalSpecies],
    combos: list[SpecialCombo],
    data_dir: Path | None = None,
    index_dir: Path | None = None,
    rebuild: bool = False,
) -> dict[tuple[str, str], str]:
    """Return the pair table, loading the fs cache when valid, else rebuilding.

    Writes the cache to ./index/breeding_index.json on (re)build.
    """
    idx_dir = index_dir or _DEFAULT_INDEX_DIR
    idx_path = idx_dir / _INDEX_FILENAME
    fp = data_fingerprint(data_dir)

    if not rebuild and idx_path.exists():
        try:
            doc = json.loads(idx_path.read_text(encoding="utf-8"))
            if (
                doc.get("version") == _INDEX_VERSION
                and doc.get("fingerprint") == fp
                and isinstance(doc.get("pairs"), dict)
            ):
                return _table_from_json(doc["pairs"])
        except (json.JSONDecodeError, OSError, KeyError):
            pass  # fall through to rebuild

    table = _build_table(pals, combos)
    idx_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "version": _INDEX_VERSION,
        "fingerprint": fp,
        "pals_count": len(pals),
        "pairs": _table_to_json(table),
    }
    tmp = idx_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    tmp.replace(idx_path)  # atomic swap
    return table
