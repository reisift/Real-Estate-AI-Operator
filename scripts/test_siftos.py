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

    def test_needs_you_lists_open_asks_until_the_operator_replies(self):
        scope = "test-needs-you"
        asked = bus.enqueue("roma", "operator_message",
                            {"text": "Comp it, call 865-555-0134", "objective": {"awaiting": "address"}},
                            "test", conversation_id=scope)
        bus.complete(asked["id"], {"reply": "Which address?"})
        broke = bus.enqueue("atlas", "operator_message", {"text": "Map Duval"}, "test", conversation_id="test-failed")
        bus.fail(broke["id"], "DataSift did not return a usable response.")
        rows = {r["id"]: r for r in siftos.state()["needs_you"]}
        self.assertEqual(rows[str(asked["id"])]["kind"], "input")
        self.assertEqual(rows[str(asked["id"])]["awaiting"], "address")
        self.assertNotIn("865-555-0134", rows[str(asked["id"])]["text"])
        self.assertEqual(rows[str(broke["id"])]["kind"], "failed")

        answer = bus.enqueue("roma", "operator_message", {"text": "12 Oak St"}, "test", conversation_id=scope)
        bus.complete(answer["id"], {"reply": "Comped."})
        ids = {r["id"] for r in bus.needs_you()}
        self.assertNotIn(str(asked["id"]), ids)
        self.assertNotIn(str(answer["id"]), ids)

    def test_api_needs_a_key_off_this_computer(self):
        self.assertEqual(self.client.get("/os").status_code, 200)
        self.assertEqual(self.client.get("/os/static/siftos.js").headers["cache-control"], "no-cache")
        with patch.object(config, "SIFTOS_TOKEN", ""):
            self.assertEqual(self.client.get("/os/api/state").status_code, 403)
        with patch.object(config, "SIFTOS_TOKEN", "letmein"):
            self.assertEqual(self.client.get("/os/api/state?key=wrong").status_code, 403)
            self.assertEqual(self.client.get("/os/api/state?key=letmein").status_code, 200)
            self.assertEqual(self.client.get("/os/api/state", headers={"x-siftos-key": "letmein"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
