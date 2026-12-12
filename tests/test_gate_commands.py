from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
import unittest

from _support import ROOT, ensure_custom_component_packages, install_homeassistant_stubs, load_module

ensure_custom_component_packages()
install_homeassistant_stubs()

const_module = load_module(
    "custom_components.came_connect.const",
    ROOT / "custom_components" / "came_connect" / "const.py",
)
api_module = load_module(
    "custom_components.came_connect.api",
    ROOT / "custom_components" / "came_connect" / "api.py",
)
button_module = load_module(
    "custom_components.came_connect.button",
    ROOT / "custom_components" / "came_connect" / "button.py",
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError

DOMAIN = const_module.DOMAIN
resolve_command_id = api_module.resolve_command_id
CameGateCommandButton = button_module.CameGateCommandButton

DUMMY_DEVICE_ID = "dummy-device-id-1"

# Command list of a board without command id 2.
ZN7_COMMANDS = {
    "opentotal": 3,
    "openpartial": 4,
    "close": 5,
    "openclose": 8,
    "sequential": 9,
    "stop": 129,
}


def _client() -> api_module.CameConnectClient:
    return api_module.CameConnectClient(
        session=None,
        client_id="client",
        client_secret="secret",
        username="user",
        password="pass",
        redirect_uri="https://app.cameconnect.net/role",
    )


class ResolveCommandTests(unittest.TestCase):
    def test_default_is_kept_when_nothing_is_listed(self) -> None:
        self.assertEqual(resolve_command_id({}, 2, "opentotal"), 2)

    def test_default_is_kept_when_the_device_lists_it(self) -> None:
        commands = {"open": 2, "opentotal": 3, "close": 5}
        self.assertEqual(resolve_command_id(commands, 2, "opentotal"), 2)
        self.assertEqual(resolve_command_id(commands, 5, "close"), 5)

    def test_name_is_used_when_the_default_is_not_listed(self) -> None:
        self.assertEqual(resolve_command_id(ZN7_COMMANDS, 2, "opentotal"), 3)

    def test_default_is_kept_when_neither_id_nor_name_is_listed(self) -> None:
        self.assertEqual(resolve_command_id({"close": 5}, 2, "opentotal"), 2)


class CommandDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_commands_maps_names_to_ids(self) -> None:
        client = _client()
        client._request = AsyncMock(
            return_value=(
                200,
                {
                    "Success": True,
                    "Data": {
                        "Commands": [
                            {"Id": 3, "Name": "opentotal", "Description": "Full opening"},
                            {"Id": 129, "Name": " Stop "},
                            {"Id": "7", "Name": "ignored-non-integer-id"},
                            {"Name": "ignored-without-id"},
                            "ignored-not-a-dict",
                        ]
                    },
                },
            )
        )

        commands = await client.async_get_commands(DUMMY_DEVICE_ID)

        self.assertEqual(commands, {"opentotal": 3, "stop": 129})

    async def test_get_commands_tolerates_missing_list(self) -> None:
        client = _client()
        client._request = AsyncMock(return_value=(200, {"Success": True, "Data": {}}))

        self.assertEqual(await client.async_get_commands(DUMMY_DEVICE_ID), {})

    async def test_get_commands_raises_on_http_error(self) -> None:
        client = _client()
        client._request = AsyncMock(return_value=(403, {"error": "forbidden"}))

        with self.assertRaises(api_module.CameApiError):
            await client.async_get_commands(DUMMY_DEVICE_ID)


class GateCommandButtonTests(unittest.IsolatedAsyncioTestCase):
    async def _setup(self, commands: dict[str, int] | None) -> tuple[list, SimpleNamespace]:
        client = SimpleNamespace(send_command=AsyncMock())
        entry_data = {"client": client, "device_id": DUMMY_DEVICE_ID}
        if commands is not None:
            entry_data["commands"] = commands
        hass = SimpleNamespace(data={DOMAIN: {"entry-id": entry_data}})
        entry = ConfigEntry(options={}, entry_id="entry-id")
        added: list = []
        await button_module.async_setup_entry(hass, entry, added.extend)
        return added, client

    async def test_buttons_are_created_for_listed_commands_only(self) -> None:
        added, _ = await self._setup(ZN7_COMMANDS)
        self.assertEqual([button.name for button in added], ["Partial Opening", "Open/Close", "Sequential"])
        self.assertTrue(all(isinstance(button, CameGateCommandButton) for button in added))

        added, _ = await self._setup({"close": 5, "stop": 129, "openpartial": 4})
        self.assertEqual([button.name for button in added], ["Partial Opening"])

        for commands in ({}, None):
            added, _ = await self._setup(commands)
            self.assertEqual(added, [])

    async def test_only_partial_opening_is_enabled_by_default(self) -> None:
        added, _ = await self._setup(ZN7_COMMANDS)

        enabled = {button.name: button._attr_entity_registry_enabled_default for button in added}

        self.assertEqual(enabled, {"Partial Opening": True, "Open/Close": False, "Sequential": False})

    async def test_press_sends_the_listed_command_id(self) -> None:
        added, client = await self._setup(ZN7_COMMANDS)

        await added[0].async_press()

        client.send_command.assert_awaited_once_with(DUMMY_DEVICE_ID, 4)

    async def test_press_failure_is_reported(self) -> None:
        added, client = await self._setup(ZN7_COMMANDS)
        client.send_command.side_effect = RuntimeError("command 4 failed: 500")

        with self.assertRaises(HomeAssistantError):
            await added[0].async_press()


if __name__ == "__main__":
    unittest.main()
