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
status_data = hub_module.status_data
status_index = hub_module.status_index
PHASE_CLOSED = const_module.PHASE_CLOSED
PHASE_OPEN = const_module.PHASE_OPEN
PHASE_OPENING = const_module.PHASE_OPENING


def _zn7_status() -> dict:
    """Shape returned for a ZN7 board: the status entry comes first."""
    return {
        "Online": True,
        "States": [
            {"Data": [PHASE_CLOSED, 0], "OperationId": 3, "CommandId": 1},
            {"Data": [0], "OperationId": 3, "CommandId": 3},
            {"Data": [9, 9, 9, 9], "OperationId": 3, "CommandId": 18},
        ],
    }


def _untagged_status() -> dict:
    """Shape without CommandId tags: the status entry is the third one."""
    return {"States": [{}, {}, {"Data": [PHASE_OPEN, 100]}]}


class StatusLookupTests(unittest.TestCase):
    def test_status_is_found_by_command_id(self) -> None:
        self.assertEqual(status_index(_zn7_status()["States"]), 0)
        self.assertEqual(status_data(_zn7_status()), [PHASE_CLOSED, 0])

    def test_status_falls_back_to_third_entry_without_tags(self) -> None:
        self.assertEqual(status_index(_untagged_status()["States"]), 2)
        self.assertEqual(status_data(_untagged_status()), [PHASE_OPEN, 100])

    def test_status_is_empty_for_unusable_payloads(self) -> None:
        for payload in (None, {}, {"States": None}, {"States": [{}, {}]}, {"States": [{}, {}, "x"]}):
            self.assertEqual(status_data(payload), [])


class HubTests(unittest.TestCase):
    def test_seed_reads_tagged_entry(self) -> None:
        hub = CameEventHub("dummy-device-id")

        hub.seed_from_devicestatus(_zn7_status())

        self.assertEqual((hub._phase, hub._pos), (PHASE_CLOSED, 0))

    def test_event_updates_tagged_entry_and_keeps_the_others(self) -> None:
        hub = CameEventHub("dummy-device-id")
        hub.seed_from_devicestatus(_zn7_status())

        snapshot = hub.apply_event(PHASE_OPENING, 40)

        self.assertEqual(status_data(snapshot), [PHASE_OPENING, 40])
        self.assertEqual(snapshot["States"][0]["Data"], [PHASE_OPENING, 40])
        self.assertEqual(snapshot["States"][2]["Data"], [9, 9, 9, 9])

    def test_untagged_payload_keeps_using_third_entry(self) -> None:
        hub = CameEventHub("dummy-device-id")
        hub.seed_from_devicestatus(_untagged_status())
        self.assertEqual((hub._phase, hub._pos), (PHASE_OPEN, 100))

        snapshot = hub.apply_event(PHASE_CLOSED, None)

        self.assertEqual(snapshot["States"][2]["Data"], [PHASE_CLOSED, 0])

    def test_event_before_seed_creates_a_readable_snapshot(self) -> None:
        hub = CameEventHub("dummy-device-id")

        snapshot = hub.apply_event(PHASE_OPEN, None)

        self.assertEqual(status_data(snapshot), [PHASE_OPEN, 100])

    def test_empty_seed_falls_back_to_closed(self) -> None:
        hub = CameEventHub("dummy-device-id")

        hub.seed_from_devicestatus({})

        self.assertEqual((hub._phase, hub._pos), (PHASE_CLOSED, 0))
        self.assertEqual(status_data(hub._snapshot), [PHASE_CLOSED, 0])


if __name__ == "__main__":
    unittest.main()
