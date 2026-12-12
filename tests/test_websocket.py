from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import unittest

import aiohttp

from _support import ROOT, ensure_custom_component_packages, load_module

ensure_custom_component_packages()

load_module(
    "custom_components.came_connect.const",
    ROOT / "custom_components" / "came_connect" / "const.py",
)
api_module = load_module(
    "custom_components.came_connect.api",
    ROOT / "custom_components" / "came_connect" / "api.py",
)

CameWebsocketClient = api_module.CameWebsocketClient


class _FakeWs:
    """Async context manager / iterator standing in for an aiohttp websocket."""

    def __init__(self, messages: list, error: Exception | None = None) -> None:
        self._messages = list(messages)
        self._error = error
        self.close_code = 1006 if error else 1000

    def exception(self) -> Exception | None:
        return self._error

    async def __aenter__(self) -> "_FakeWs":
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    def __aiter__(self) -> "_FakeWs":
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        return self._messages.pop(0)


def _handshake_error(status: int) -> aiohttp.ClientResponseError:
    return aiohttp.ClientResponseError(
        request_info=SimpleNamespace(real_url="wss://example.invalid"),
        history=(),
        status=status,
        message="rejected",
    )


class WebsocketClientTests(unittest.IsolatedAsyncioTestCase):
    def _make_client(self, connect_results: list, **kwargs) -> tuple[CameWebsocketClient, MagicMock]:
        """Build a client whose session yields `connect_results` in order, then stops."""
        session = MagicMock()
        session.closed = False
        client = CameWebsocketClient(
            session=session,
            ws_url="wss://example.invalid/events",
            token_getter=AsyncMock(return_value="dummy-token"),
            on_event=AsyncMock(),
            **kwargs,
        )
        results = list(connect_results)

        def _connect(*args, **kw):
            result = results.pop(0)
            if not results:
                client._stop.set()
            if isinstance(result, Exception):
                raise result
            return result

        session.ws_connect.side_effect = _connect
        return client, session

    async def _run(self, client: CameWebsocketClient) -> None:
        # Skip the reconnect backoff so the test does not sleep.
        original_wait_for = asyncio.wait_for

        async def _no_wait(awaitable, timeout=None):
            awaitable.close()
            raise asyncio.TimeoutError

        api_module.asyncio.wait_for = _no_wait
        try:
            await client._run()
        finally:
            api_module.asyncio.wait_for = original_wait_for

    async def test_connect_enables_heartbeat(self) -> None:
        client, session = self._make_client([_FakeWs([])])

        await self._run(client)

        self.assertEqual(
            session.ws_connect.call_args.kwargs["heartbeat"],
            api_module.WS_HEARTBEAT_SECONDS,
        )

    async def test_disconnect_log_names_the_missed_heartbeat(self) -> None:
        error = aiohttp.ServerTimeoutError("No PONG received after 15.0 seconds")
        message = SimpleNamespace(type=aiohttp.WSMsgType.ERROR, data=error)
        client, _ = self._make_client([_FakeWs([message], error=error)])

        with self.assertLogs(api_module.WS_LOGGER, level="WARNING") as logs:
            await self._run(client)

        self.assertIn("close code 1006", logs.output[0])
        self.assertIn("No PONG received", logs.output[0])

    async def test_closed_session_ends_the_loop_without_a_warning(self) -> None:
        error = ConnectionResetError("Cannot write to closing transport")
        message = SimpleNamespace(type=aiohttp.WSMsgType.ERROR, data=error)
        client, session = self._make_client([_FakeWs([message], error=error), _FakeWs([])])
        session.closed = True

        with self.assertNoLogs(api_module.WS_LOGGER, level="WARNING"):
            await self._run(client)

        self.assertEqual(session.ws_connect.call_count, 1)

    async def test_resync_runs_on_reconnect_but_not_on_first_connect(self) -> None:
        on_reconnect = AsyncMock()
        client, _ = self._make_client([_FakeWs([])], on_reconnect=on_reconnect)
        await self._run(client)
        on_reconnect.assert_not_awaited()

        on_reconnect = AsyncMock()
        client, _ = self._make_client([_FakeWs([]), _FakeWs([])], on_reconnect=on_reconnect)
        await self._run(client)
        on_reconnect.assert_awaited_once()

    async def test_failed_resync_does_not_stop_the_client(self) -> None:
        on_reconnect = AsyncMock(side_effect=RuntimeError("devicestatus failed"))
        client, session = self._make_client(
            [_FakeWs([]), _FakeWs([]), _FakeWs([])],
            on_reconnect=on_reconnect,
        )

        await self._run(client)

        self.assertEqual(session.ws_connect.call_count, 3)
        self.assertEqual(on_reconnect.await_count, 2)

    async def test_rejected_token_is_invalidated(self) -> None:
        for status in (401, 403):
            on_auth_rejected = MagicMock()
            client, _ = self._make_client(
                [_handshake_error(status)],
                on_auth_rejected=on_auth_rejected,
            )
            await self._run(client)
            on_auth_rejected.assert_called_once()

    async def test_other_http_errors_keep_the_token(self) -> None:
        on_auth_rejected = MagicMock()
        client, _ = self._make_client(
            [_handshake_error(502)],
            on_auth_rejected=on_auth_rejected,
        )

        await self._run(client)

        on_auth_rejected.assert_not_called()

    def test_invalidate_token_forces_new_login(self) -> None:
        client = api_module.CameConnectClient(
            session=None,
            client_id="client",
            client_secret="secret",
            username="user",
            password="pass",
            redirect_uri="https://app.cameconnect.net/role",
        )
        client._access_token = "dummy-token"
        client._expires_at = api_module.time.monotonic() + 3600
        self.assertTrue(client._token_valid())

        client.invalidate_token()

        self.assertFalse(client._token_valid())


if __name__ == "__main__":
    unittest.main()
