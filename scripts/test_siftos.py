"""SiftOS dashboard: read-only, closed to the internet without a key. Run: python scripts/test_siftos.py"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch("dotenv.load_dotenv", return_value=False), patch.dict(os.environ, {"MEMORY_BUS": "1"}):
    from fastapi.testclient import TestClient

    from app import bus, config, main, siftos


class SiftOSTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_state_covers_the_team_without_secrets(self):
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "secret-value"}):
            state = siftos.state()
        self.assertEqual(state["os"]["platform_agent"], "Shihan")
        self.assertFalse(state["os"]["platform_agent_live"])
        roma = next(a for a in state["agents"] if a["name"] == "roma")
        comps = next(s for s in roma["skills"] if s["name"] == "real-estate-comping")
        self.assertEqual(comps["loads"], "on first use")
        self.assertIn("datasift/methodology-comps.md", [p["path"] for p in roma["lane"]])
        self.assertTrue(state["connections"]["datasift"])
        self.assertNotIn("secret-value", str(state))
        self.assertGreater(state["brain"]["shelf"], 100)

    def test_open_work_hides_children_and_masks_phones(self):
        parent = bus.enqueue("atlas", "operator_message", {"text": "Call 865-555-0134 back"}, "test")
        try:
            rows = [r for r in siftos.state()["work"] if r["id"] == str(parent["id"])]
            self.assertEqual(len(rows), 1)
            self.assertNotIn("865-555-0134", rows[0]["text"])
        finally:
            bus.complete(parent["id"], {"reply": "done"})

    def test_api_needs_a_key_off_this_computer(self):
        self.assertEqual(self.client.get("/os").status_code, 200)
        with patch.object(config, "SIFTOS_TOKEN", ""):
            self.assertEqual(self.client.get("/os/api/state").status_code, 403)
        with patch.object(config, "SIFTOS_TOKEN", "letmein"):
            self.assertEqual(self.client.get("/os/api/state?key=wrong").status_code, 403)
            self.assertEqual(self.client.get("/os/api/state?key=letmein").status_code, 200)
            self.assertEqual(self.client.get("/os/api/state", headers={"x-siftos-key": "letmein"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
