import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from api import create_app
from record_filters import DEMO_ID

NAME = create_app().title.split()[0].upper()
ID = str(DEMO_ID)
HEADERS = {"X-Sift-Preview": "1"}
SEARCH = "/api/sift/properties/search"


class Records(unittest.TestCase):
    def client(self, mode):
        with patch.dict(os.environ, {NAME + "_PRESET_MODE": mode, "DATASIFT_API_KEY": "fixture"}):
            return TestClient(create_app())

    def setUp(self):
        env = patch.dict(os.environ, {NAME + "_DASHBOARD_PASSWORD": "dashboard", "SUPABASE_URL": "",
                                     "SUPABASE_SERVICE_ROLE_KEY": ""})
        env.start()
        self.addCleanup(env.stop)
        self.login = ("operator", "dashboard")

    def test_demo_is_offline(self):
        with patch("record_filters.httpx.request", side_effect=AssertionError):
            c = self.client("demo")
            self.assertEqual(c.get("/api/sift/presets").status_code, 401)
            self.assertEqual(c.get("/api/sift/presets", auth=self.login).status_code, 403)
            selected = c.get("/api/sift/presets", auth=self.login, headers=HEADERS).json()["presets"][0]
            response = c.post(SEARCH, json={"presetUuid": selected["uuid"]}, auth=self.login, headers=HEADERS)
            self.assertEqual(response.json()["count"], 3)

    def test_pagination_and_backoff(self):
        c = self.client("datasift")
        c.auth = self.login
        c.headers.update(HEADERS)
        limited = httpx.Response(429, headers={"Retry-After": "15"})
        page = httpx.Response(200, request=httpx.Request("GET", "https://example.invalid"),
                              json={"results": [{"uuid": ID, "title": "Last"}], "count": 26})
        with patch("record_filters._retry_at", 0), patch("record_filters.httpx.request", side_effect=[page, limited]) as http:
            data = c.get("/api/sift/presets?offset=25").json()
            self.assertFalse(data["more"])
            self.assertEqual(http.call_args.kwargs["params"]["offset"], 25)
            for _ in range(2):
                res = c.get("/api/sift/presets")
                self.assertEqual(res.status_code, 429)
                self.assertIn("retry-after", res.headers)
            self.assertEqual(http.call_count, 2)

    def test_reads_only(self):
        c = self.client("datasift")
        c.auth = self.login
        c.headers.update(HEADERS)
        payloads = iter([
            {"results": [{"folder": {"title": "Folder", "uuid": ID}, "uuid": ID, "title": "Filter"}]},
            {"uuid": ID, "filters": {"must": {"tags": ["Ready"]}}},
            {"query": {"must": {"tags": ["Ready"]}}},
            {"count": 26, "results": [{"uuid": ID, "address": {"street": "1 Example"}, "owner": "private"}]},
        ])

        def fake(method, url, **kwargs):
            self.assertEqual(kwargs["headers"]["Authorization"], "Api-Key fixture")
            if url.endswith("/property/"):
                self.assertEqual(kwargs["headers"]["X-HTTP-Method-Override"], "GET")
                self.assertEqual(kwargs["json"], {"limit": 25, "offset": 25, "query": {"must": {"tags": ["Ready"]}}})
            return httpx.Response(200, request=httpx.Request(method, url), json=next(payloads))

        with patch("record_filters.httpx.request", side_effect=fake) as http:
            self.assertEqual(c.get("/api/sift/presets").json()["presets"][0]["folderTitle"], "Folder")
            result = c.post(SEARCH, json={"presetUuid": ID, "offset": 25}).json()
            self.assertEqual(result["results"], [{"uuid": ID, "address": "1 Example"}])
            self.assertNotIn("fixture", json.dumps(result))
            self.assertEqual(http.call_count, 4)

    def test_unknown_filter_never_becomes_unfiltered_search(self):
        c = self.client("datasift")
        with patch("record_filters._read", return_value={"uuid": ID, "filters": {"must": {}}}) as read:
            result = c.post(SEARCH, json={"presetUuid": ID}, auth=self.login, headers=HEADERS)
            self.assertEqual(result.status_code, 502)
            self.assertEqual(read.call_count, 1)
