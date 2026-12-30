"""Run from the app folder with python -m unittest discover -s tests."""
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

path = Path(__file__).resolve().parents[1] / "clients" / "example_app.py"
spec = importlib.util.spec_from_file_location("example_app", path)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.app = client.App("https://example.invalid", key="fake-key")
        self.transport = self.enterContext(patch("urllib.request.urlopen"))

    def test_health_only_accepts_explicit_true(self):
        for body in (b"", b"null", b"[]", b"{}", b'{"ok":false}', b'{"ok":"yes"}',
                     b'{"ok":1}', b'{"error":"PRIVATE_MARKER"}', b"<html>", b"\xff"):
            with self.subTest(body=body):
                self.transport.return_value = io.BytesIO(body)
                result = self.app.health()
                self.assertIs(result["ok"], False)
                self.assertNotIn("PRIVATE_MARKER", str(result))

    def test_success_only_shows_status(self):
        self.transport.return_value = io.BytesIO(b'{"ok":true,"detail":"PRIVATE_MARKER"}')
        self.assertEqual(self.app.health(), {"ok": True})
        self.assertFalse(self.transport.call_args.args[0].has_header("Authorization"))

    def test_failures_do_not_expose_details_or_retry(self):
        for error in (TimeoutError("PRIVATE_MARKER"), URLError("PRIVATE_MARKER"),
                      HTTPError(self.app.url, 503, "PRIVATE_MARKER", {}, io.BytesIO(b"PRIVATE_MARKER"))):
            with self.subTest(error=type(error).__name__):
                self.transport.reset_mock()
                self.transport.side_effect = error
                result = self.app.health()
                self.assertIs(result["ok"], False)
                self.assertNotIn("PRIVATE_MARKER", str(result))
                self.transport.assert_called_once()

    def test_cli_failure(self):
        self.transport.side_effect = TimeoutError("PRIVATE_MARKER")
        with patch.object(sys, "argv", ["example_app.py", "health"]), \
                patch.dict("os.environ", EXAMPLE_APP_URL=self.app.url), redirect_stdout(io.StringIO()) as output:
            self.assertNotEqual(client.main(), 0)
        self.assertIs(json.loads(output.getvalue())["ok"], False)
        self.assertNotIn("PRIVATE_MARKER", output.getvalue())
