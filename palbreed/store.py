"""Persist RosterState to ./state/roster.json. No database — a JSON file.

Loaded on startup, written on every change. Sets are stored as sorted lists for
stable, human-readable diffs.
"""

from __future__ import annotations

import json
from pathlib import Path

from .engine.models import RosterState

_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_STATE_DIR = _ROOT / "state"
_STATE_FILENAME = "roster.json"


class RosterStore:
    def __init__(self, state_dir: Path | None = None) -> None:
        self._dir = state_dir or _DEFAULT_STATE_DIR
        self._path = self._dir / _STATE_FILENAME
        self.state: RosterState = self._load()

    def _load(self) -> RosterState:
        if not self._path.exists():
            return RosterState()
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
            return RosterState(
                owned=set(doc.get("owned", [])),
                completed=set(doc.get("completed", [])),
            )
        except (json.JSONDecodeError, OSError):
            return RosterState()

    def save(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        doc = {
            "owned": sorted(self.state.owned),
            "completed": sorted(self.state.completed),
        }
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        tmp.replace(self._path)  # atomic swap

    # -- mutations -------------------------------------------------------- #
    def set_owned(self, owned: set[str]) -> None:
        self.state.owned = set(owned)
        self.save()

    def add_owned(self, codenames: set[str]) -> None:
        self.state.owned |= set(codenames)
        self.save()

    def mark_completed(self, codename: str) -> None:
        self.state.completed.add(codename)
        self.save()
