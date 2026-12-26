"""Bridge security defaults: loopback bind, token required (fail closed),
and WSL host auto-detection instead of a hardcoded IP. Stdlib only."""
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config  # noqa: E402
from resolve import bridge_server  # noqa: E402


class _DummyHandler(bridge_server.BridgeHandler):
    def __init__(self, path, headers, body=b""):
        self.path = path
        self.headers = headers
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.responses = []

    def send_response(self, code, message=None):
        self.responses.append(code)

    def send_header(self, keyword, value):
        pass

    def end_headers(self):
        pass

    def address_string(self):
        return "127.0.0.1"


class TestBridgeDefaults(unittest.TestCase):
    def test_default_bind_is_loopback(self):
        # HOST is read from CLIPFORGE_BRIDGE_HOST at import; in the test env
        # it is unset, so the default must be loopback, never 0.0.0.0.
        if not os.environ.get("CLIPFORGE_BRIDGE_HOST"):
            self.assertEqual(bridge_server.HOST, "127.0.0.1")
        self.assertTrue(bridge_server._is_loopback("127.0.0.1"))
        self.assertFalse(bridge_server._is_loopback("0.0.0.0"))

    def test_token_is_mandatory_in_every_mode(self):
        for host in ("127.0.0.1", "0.0.0.0"):
            self.assertIsNotNone(bridge_server.validate_config(host, ""))
            self.assertIsNotNone(bridge_server.validate_config(host, None))
            self.assertIsNone(bridge_server.validate_config(host, "s3cret-test"))

    def test_main_refuses_to_start_without_token(self):
        with mock.patch.object(bridge_server, "BRIDGE_TOKEN", ""):
            with self.assertRaises(SystemExit):
                bridge_server.main()


class TestBridgeAuth(unittest.TestCase):
    def _health(self, configured, supplied=None):
        headers = {}
        if supplied is not None:
            headers["X-ClipForge-Token"] = supplied
        handler = _DummyHandler("/health", headers)
        with mock.patch.object(bridge_server, "BRIDGE_TOKEN", configured), \
                mock.patch.object(bridge_server, "get_resolve", return_value=None):
            handler.do_GET()
        return handler.responses, json.loads(handler.wfile.getvalue().decode())

    def test_no_token_configured_fails_closed(self):
        codes, payload = self._health("", supplied="anything")
        self.assertEqual(codes, [401])
        self.assertFalse(payload["ok"])

    def test_missing_or_wrong_token_rejected(self):
        self.assertEqual(self._health("right-token")[0], [401])
        self.assertEqual(self._health("right-token", supplied="wrong")[0], [401])

    def test_correct_token_accepted(self):
        codes, payload = self._health("right-token", supplied="right-token")
        self.assertEqual(codes, [200])
        self.assertEqual(payload, {"resolve": False})


class TestWinHostDetection(unittest.TestCase):
    ROUTE = ("Iface\tDestination\tGateway\tFlags\n"
             "eth0\t00000000\t01F01FAC\t0003\n")  # gateway 172.31.240.1

    def test_wsl_nat_uses_default_route_gateway(self):
        self.assertEqual(
            config._detect_win_host(self.ROUTE, "5.15.0-microsoft-standard-WSL2"),
            "172.31.240.1")

    def test_non_wsl_uses_loopback(self):
        self.assertEqual(
            config._detect_win_host(self.ROUTE, "6.8.0-generic"), "127.0.0.1")

    def test_wsl_without_default_route_uses_loopback(self):
        route = "Iface Destination Gateway\neth0 0000FEA9 00000000\n"
        self.assertEqual(
            config._detect_win_host(route, "microsoft WSL2"), "127.0.0.1")

    def test_no_hardcoded_host_ip_literal_in_config(self):
        with open(os.path.join(ROOT, "config.py"), encoding="utf-8") as f:
            self.assertNotIn("172.20.16.1", f.read())


if __name__ == "__main__":
    unittest.main()
