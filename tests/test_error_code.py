from __future__ import annotations

import unittest

from _support import ROOT, ensure_custom_component_packages, install_homeassistant_stubs, load_module

ensure_custom_component_packages()
install_homeassistant_stubs()

load_module(
    "custom_components.came_connect.const",
    ROOT / "custom_components" / "came_connect" / "const.py",
)
hub_module = load_module(
    "custom_components.came_connect.hub",
    ROOT / "custom_components" / "came_connect" / "hub.py",
)

last_error_code = hub_module.last_error_code


def _snapshot(*codes: tuple[int, int]) -> dict:
    return {"States": [{"Data": [0], "ErrorCode": e, "ResponseCode": r} for e, r in codes]}


class LastErrorCodeTests(unittest.TestCase):
    def test_zero_when_every_code_is_zero(self) -> None:
        self.assertEqual(last_error_code(_snapshot((0, 0), (0, 0), (0, 0))), 0)

    def test_last_non_zero_code_wins(self) -> None:
        self.assertEqual(last_error_code(_snapshot((0, 0), (7, 0), (0, 0))), 7)
        self.assertEqual(last_error_code(_snapshot((3, 0), (0, 12))), 12)

    def test_unknown_when_no_code_is_reported(self) -> None:
        for snapshot in (None, {}, {"States": None}, {"States": []}, {"States": [{}, {}, {"Data": [17, 0]}]}):
            self.assertIsNone(last_error_code(snapshot))

    def test_malformed_entries_are_skipped(self) -> None:
        snapshot = {"States": ["x", {"ErrorCode": "5"}, {"ErrorCode": True}, {"ErrorCode": 0}]}
        self.assertEqual(last_error_code(snapshot), 0)


if __name__ == "__main__":
    unittest.main()
