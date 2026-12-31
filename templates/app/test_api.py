import unittest

from fastapi.testclient import TestClient

from api import app


class Contract(unittest.TestCase):
    def test_health_contract(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/health").json(), {"ok": True})
            self.assertIn("/api/health", client.get("/openapi.json").json()["paths"])
            self.assertEqual(client.get("/docs").status_code, 200)
