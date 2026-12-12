from __future__ import annotations

from typing import Any, Dict, Optional, List
import logging
from homeassistant.util import dt as dt_util
from .const import (
    PHASE_OPEN, PHASE_CLOSED, PHASE_OPENING, PHASE_CLOSING, PHASE_STOPPED,
)

_LOGGER = logging.getLogger(__name__)

_VALID_PHASES = {PHASE_OPEN, PHASE_CLOSED, PHASE_OPENING, PHASE_CLOSING, PHASE_STOPPED}

# /devicestatus returns one entry per state in "States". The entry tagged with
# this CommandId carries [phase, percent]. Its position differs between
# boards (third on ZLX24SA, first on ZN7), so it is looked up by tag.
STATUS_COMMAND_ID = 1
# Position used when no entry carries the tag.
_FALLBACK_STATUS_INDEX = 2


def status_index(states: Any) -> Optional[int]:
    """Return the index of the States entry holding [phase, percent]."""
    if not isinstance(states, list):
        return None
    for index, state in enumerate(states):
        if isinstance(state, dict) and state.get("CommandId") == STATUS_COMMAND_ID:
            return index
    if len(states) > _FALLBACK_STATUS_INDEX:
        return _FALLBACK_STATUS_INDEX
    return None


def status_data(snapshot: Any) -> list:
    """Return [phase, percent] from a /devicestatus-like snapshot, or []."""
    states = snapshot.get("States") if isinstance(snapshot, dict) else None
    index = status_index(states)
    if index is None or not isinstance(states[index], dict):
        return []
    data = states[index].get("Data")
    return data if isinstance(data, list) else []


class CameEventHub:
    """Keeps a /devicestatus-like snapshot and applies WS updates to it."""

    def __init__(self, device_id: str) -> None:
        self._device_id = str(device_id)
        # Seed with a sane default shape (Closed / 0%)
        self._snapshot: Dict[str, Any] = {"States": [{}, {}, {"Data": [PHASE_CLOSED, 0]}]}
        self._phase: Optional[int] = PHASE_CLOSED
        self._pos: Optional[int] = 0

    # --- helpers -------------------------------------------------------------

    def _status_entry(self) -> Dict[str, Any]:
        """Return the States entry holding [phase, percent], creating it if needed."""
        states = self._snapshot.get("States")
        index = status_index(states)
        if index is None:
            states = [{}, {}, {}]
            index = _FALLBACK_STATUS_INDEX
        if not isinstance(states[index], dict):
            states[index] = {}
        entry = states[index]
        if not isinstance(entry.get("Data"), list) or len(entry["Data"]) < 2:
            entry["Data"] = [PHASE_CLOSED, 0]
        self._snapshot["States"] = states
        return entry

    # --- public API ----------------------------------------------------------

    def seed_from_devicestatus(self, js: Dict[str, Any]) -> None:
        """Initialize snapshot and internal phase/pos from initial REST payload."""
        self._snapshot = dict(js or {})
        entry = self._status_entry()
        try:
            data: List[int] = entry.get("Data") or []
            self._phase = int(data[0]) if len(data) > 0 else PHASE_CLOSED
            self._pos   = int(data[1]) if len(data) > 1 else 0
        except Exception:
            _LOGGER.debug("Hub seed: bad payload, falling back to defaults", exc_info=True)
            self._phase, self._pos = PHASE_CLOSED, 0
            entry["Data"] = [self._phase, self._pos]

    def apply_event(self, phase: Optional[int], percent: Optional[int]) -> Optional[Dict[str, Any]]:
        """
        Apply a VarcoStatusUpdate (phase, percent) into the snapshot.
        Return updated snapshot or None if event not applicable.
        """
        if phase is None or phase not in _VALID_PHASES:
            return None

        # If the event doesn't include a percent, derive it for steady states.
        if percent is None:
            if phase == PHASE_OPEN:
                percent = 100
            elif phase == PHASE_CLOSED:
                percent = 0

        self._phase = int(phase)

        if percent is not None:
            try:
                # clamp 0..100 just in case
                self._pos = max(0, min(100, int(percent)))
            except Exception:
                pass


        self._status_entry()["Data"] = [self._phase, (self._pos if self._pos is not None else 0)]

        try:
            self._snapshot["LastSeen"] = dt_util.utcnow().isoformat()
        except Exception:
            pass

        return self._snapshot
