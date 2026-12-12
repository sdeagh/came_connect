from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch
import unittest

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

BptDoorConfig = api_module.BptDoorConfig

DUMMY_KEYCODE = "EXAMPLEKEYCODE01"
DUMMY_SIP_USER = "dummy_sip_user_2"
DUMMY_PASSWORD = "dummy-password"
DUMMY_SRC_ADDR = "dummy-src-2"
DUMMY_TARGET_USER = "dummy-target-user"
DUMMY_PANEL_ADDR = "dummy-panel-addr"
DUMMY_SUBJECT_LABEL = "Demo Mobile Slot 2"
DUMMY_DEVICE_TOKEN = "dummy-device-token-1"


def _make_config() -> BptDoorConfig:
    return BptDoorConfig(
        keycode=DUMMY_KEYCODE,
        sip_user=DUMMY_SIP_USER,
        sip_password=DUMMY_PASSWORD,
        src_addr=DUMMY_SRC_ADDR,
        target_user=DUMMY_TARGET_USER,
        panel_addr=DUMMY_PANEL_ADDR,
        subject_label=DUMMY_SUBJECT_LABEL,
        device_token=DUMMY_DEVICE_TOKEN,
    )


class _FakeSocket:
    """Socket stand-in that returns queued chunks, then times out."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)
        self.sent: list[bytes] = []

    def settimeout(self, timeout: float) -> None:
        pass

    def getsockname(self) -> tuple[str, int]:
        return ("192.0.2.1", 5061)

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def recv(self, size: int) -> bytes:
        if not self._chunks:
            raise api_module.socket.timeout
        return self._chunks.pop(0)

    def close(self) -> None:
        pass


class BptTransportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.client = api_module.CameConnectClient(
            session=None,
            client_id="client",
            client_secret="secret",
            username="user",
            password="pass",
            redirect_uri="https://app.cameconnect.net/role",
        )

    async def test_async_open_bpt_door_keeps_xipregister_status_and_subject(self) -> None:
        config = _make_config()
        self.client._request = AsyncMock(return_value=(403, {"error": "forbidden"}))

        async def fake_to_thread(func, *args, **kwargs):
            return func(*args, **kwargs)

        with patch.object(api_module.asyncio, "to_thread", new=fake_to_thread):
            with patch.object(
                self.client,
                "_send_bpt_xml_command",
                return_value={
                    "register_status": "SIP/2.0 200 OK",
                    "message_status": "SIP/2.0 202 Accepted",
                },
            ) as send_mock:
                result = await self.client.async_open_bpt_door(config)

        send_mock.assert_called_once()
        sent_config, sent_body, sent_subject = send_mock.call_args.args
        self.assertIs(sent_config, config)
        self.assertIn("<type>OPEN_DOOR</type>", sent_body)
        self.assertEqual(
            sent_subject,
            api_module._build_subject(config.src_addr, config.panel_addr, config.subject_label),
        )
        self.assertEqual(result["xipregister_status"], 403)
        self.assertEqual(result["message_status"], "SIP/2.0 202 Accepted")

    async def test_async_open_bpt_aux_sends_aux_xml_without_subject(self) -> None:
        config = _make_config()
        self.client._request = AsyncMock(return_value=(200, {"ok": True}))

        async def fake_to_thread(func, *args, **kwargs):
            return func(*args, **kwargs)

        with patch.object(api_module.asyncio, "to_thread", new=fake_to_thread):
            with patch.object(
                self.client,
                "_send_bpt_xml_command",
                return_value={
                    "register_status": "SIP/2.0 200 OK",
                    "message_status": "SIP/2.0 202 Accepted",
                },
            ) as send_mock:
                result = await self.client.async_open_bpt_aux(config, 3)

        send_mock.assert_called_once()
        sent_config, sent_body, sent_subject = send_mock.call_args.args
        self.assertIs(sent_config, config)
        self.assertIn("<type>AUX_COMMAND</type>", sent_body)
        self.assertIn("<aux_code>3</aux_code>", sent_body)
        self.assertIsNone(sent_subject)
        self.assertEqual(result["aux_code"], 3)
        self.assertEqual(result["xipregister_status"], 200)

    def test_recv_skips_provisional_response_in_same_chunk(self) -> None:
        sock = _FakeSocket(
            [
                b"SIP/2.0 100 Trying\r\nContent-Length: 0\r\n\r\n"
                b"SIP/2.0 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n"
            ]
        )

        response = self.client._recv_sip_response(sock)

        self.assertTrue(response.startswith("SIP/2.0 407 "))

    def test_recv_skips_provisional_response_in_separate_chunks(self) -> None:
        sock = _FakeSocket(
            [
                b"SIP/2.0 100 Trying\r\nContent-Length: 0\r\n\r\n",
                b"SIP/2.0 202 Accepted\r\nContent-Le",
                b"ngth: 2\r\n\r\nok",
            ]
        )

        response = self.client._recv_sip_response(sock)

        self.assertEqual(response, "SIP/2.0 202 Accepted\r\nContent-Length: 2\r\n\r\nok")

    def test_recv_returns_provisional_response_when_nothing_follows(self) -> None:
        sock = _FakeSocket([b"SIP/2.0 100 Trying\r\nContent-Length: 0\r\n\r\n"])

        response = self.client._recv_sip_response(sock)

        self.assertTrue(response.startswith("SIP/2.0 100 Trying"))

    def test_send_command_authenticates_after_provisional_response(self) -> None:
        config = _make_config()
        sock = _FakeSocket(
            [
                b"SIP/2.0 200 OK\r\nContent-Length: 0\r\n\r\n",
                b"SIP/2.0 100 Trying\r\nContent-Length: 0\r\n\r\n",
                b"SIP/2.0 407 Proxy Authentication Required\r\n"
                b'Proxy-Authenticate: Digest realm="dummy-realm", nonce="dummy-nonce"\r\n'
                b"Content-Length: 0\r\n\r\n",
                b"SIP/2.0 202 Accepted\r\nContent-Length: 0\r\n\r\n",
            ]
        )

        with patch.object(self.client, "_tls_connect", return_value=sock):
            result = self.client._send_bpt_xml_command(config, "<xml/>", None)

        self.assertEqual(result["message_status"], "SIP/2.0 202 Accepted")
        self.assertEqual(len(sock.sent), 3)
        self.assertIn(b"Proxy-Authorization: Digest", sock.sent[2])

    def test_send_command_does_not_treat_200_in_reason_as_success(self) -> None:
        config = _make_config()
        sock = _FakeSocket([b"SIP/2.0 403 Forbidden after 200 attempts\r\nContent-Length: 0\r\n\r\n"])

        with patch.object(self.client, "_tls_connect", return_value=sock):
            with self.assertRaises(api_module.CameAuthError):
                self.client._send_bpt_xml_command(config, "<xml/>", None)

    def test_sip_status_code_parses_status_line(self) -> None:
        self.assertEqual(api_module._sip_status_code("SIP/2.0 200 OK"), 200)
        self.assertEqual(api_module._sip_status_code("SIP/2.0 407 Proxy Authentication Required"), 407)
        self.assertIsNone(api_module._sip_status_code("No response"))
        self.assertIsNone(api_module._sip_status_code("OPTIONS sip:user@host SIP/2.0"))

    def test_digest_prefers_ha1_override_over_password(self) -> None:
        with_override = api_module._digest_response(
            "user", "password", "realm", "nonce", "REGISTER", "sip:host",
            ha1_override="0123456789abcdef0123456789abcdef",
        )
        override_only = api_module._digest_response(
            "user", None, "realm", "nonce", "REGISTER", "sip:host",
            ha1_override="0123456789abcdef0123456789abcdef",
        )
        password_only = api_module._digest_response(
            "user", "password", "realm", "nonce", "REGISTER", "sip:host",
        )

        self.assertEqual(with_override, override_only)
        self.assertNotEqual(with_override, password_only)

    def test_subject_cannot_inject_a_header_line(self) -> None:
        subject = api_module._build_subject("src", "dst", "Door\r\nX-Injected: 1")

        self.assertNotIn("\r", subject)
        self.assertNotIn("\n", subject)

    def test_xml_payload_escapes_addresses(self) -> None:
        door_xml = api_module._build_open_door_xml("a<b", "c&d")
        aux_xml = api_module._build_aux_xml("a<b", "c&d", 2)

        for xml in (door_xml, aux_xml):
            self.assertIn("<src_addr>a&lt;b</src_addr>", xml)
            self.assertIn("<dst_addr>c&amp;d</dst_addr>", xml)

    def test_build_message_request_omits_subject_when_none(self) -> None:
        config = _make_config()
        request = self.client._build_message_request(
            config,
            local_ip="192.168.1.2",
            local_port=5061,
            call_id="call-id",
            tag="tag-id",
            branch="branch-id",
            cseq=1,
            subject=None,
            body="<xml/>",
        ).decode()

        self.assertIn(f"MESSAGE sip:{DUMMY_TARGET_USER}@{DUMMY_KEYCODE}.xip.cameconnect.net SIP/2.0", request)
        self.assertNotIn("Subject:", request)
        self.assertIn("Content-Type: text/xml", request)


if __name__ == "__main__":
    unittest.main()
