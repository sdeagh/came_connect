from __future__ import annotations

import unittest

from _support import ROOT, ensure_custom_component_packages, install_homeassistant_stubs, load_module

ensure_custom_component_packages()
install_homeassistant_stubs()

const_module = load_module(
    "custom_components.came_connect.const",
    ROOT / "custom_components" / "came_connect" / "const.py",
)
hub_module = load_module(
    "custom_components.came_connect.hub",
    ROOT / "custom_components" / "came_connect" / "hub.py",
)

CameEventHub = hub_module.CameEventHub
PHASE_CLOSED = const_module.PHASE_CLOSED
PHASE_CLOSING = const_module.PHASE_CLOSING
PHASE_OPENING = const_module.PHASE_OPENING
PHASE_PARTIAL_OPEN = const_module.PHASE_PARTIAL_OPEN


class PartialOpenPhaseTests(unittest.TestCase):
    """Event sequence of a partial opening: 32/5, 32/24, 18/-1, 33/23, ..., 17/0."""

    def _hub(self) -> CameEventHub:
        hub = CameEventHub("dummy-device-id")
        hub.seed_from_devicestatus({"States": [{}, {}, {"Data": [PHASE_CLOSED, 0]}]})
        return hub

    def test_partial_open_is_applied_and_keeps_the_last_position(self) -> None:
        hub = self._hub()
        hub.apply_event(PHASE_OPENING, 5)
        hub.apply_event(PHASE_OPENING, 24)

        snapshot = hub.apply_event(PHASE_PARTIAL_OPEN, -1)

        self.assertIsNotNone(snapshot)
        self.assertEqual((hub._phase, hub._pos), (PHASE_PARTIAL_OPEN, 24))

    def test_closing_after_partial_open_continues_normally(self) -> None:
        hub = self._hub()
        hub.apply_event(PHASE_OPENING, 24)
        hub.apply_event(PHASE_PARTIAL_OPEN, -1)

        hub.apply_event(PHASE_CLOSING, 23)
        self.assertEqual((hub._phase, hub._pos), (PHASE_CLOSING, 23))

        hub.apply_event(PHASE_CLOSED, 0)
        self.assertEqual((hub._phase, hub._pos), (PHASE_CLOSED, 0))

    def test_negative_percent_never_becomes_zero(self) -> None:
        hub = self._hub()
        hub.apply_event(PHASE_OPENING, 60)

        hub.apply_event(PHASE_OPENING, -1)

        self.assertEqual(hub._pos, 60)

    def test_unknown_phase_is_still_ignored(self) -> None:
        self.assertIsNone(self._hub().apply_event(99, 10))


if __name__ == "__main__":
    unittest.main()
