import os
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import create_app
from clients.siftemail import preview, status


class Rehearsal(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, SIFTEMAIL_ACCOUNT="demo", SIFTEMAIL_API_KEY="caller", SIFTEMAIL_REVIEW_KEY="tester"):
            self.client = TestClient(create_app(), headers={"Authorization": "Bearer caller"})
        self.review = {"Authorization": "Bearer tester"}
        self.uid = str(uuid4())
        self.url = "/api/jobs/" + self.uid
        self.plan = dict(account="demo", preset="ready", touch="first", sender="test", recipients=[
            dict(owner=i, record=i, contact="demo-" + i, message="Example", subject="Hello") for i in ["a", "b"]])

    def test_dashboard(self):
        c = self.client
        c.headers.pop("Authorization")
        login = ("operator", "dashboard")
        for path in ["/", "/settings", "/api/dashboard"]:
            self.assertEqual(c.get(path).status_code, 401)
        self.assertEqual(c.get("/api/dashboard", auth=login).status_code, 503)
        with patch.dict(os.environ, SIFTEMAIL_DASHBOARD_PASSWORD="dashboard"):
            if Path("dist/index.html").exists():
                for route in ("/", "/settings", "/assets/datasift-logo.svg"):
                    self.assertEqual(c.get(route, auth=login).status_code, 200)
            self.assertEqual(c.get("/api/dashboard", auth=("operator", "caller")).status_code, 401)
            self.assertEqual(c.post("/api/dashboard/example", auth=login).status_code, 403)
            kwargs = dict(auth=login, headers={"X-Sift-Preview": "1"})
            first = c.post("/api/dashboard/example", **kwargs).json()
            self.assertEqual(c.post("/api/dashboard/example", **kwargs).json(), first)
            path = "/api/dashboard/jobs/" + first["job_id"]
            self.assertEqual(c.get(path).status_code, 401)
            self.assertEqual(c.get(path, auth=login).json(), first)
            self.assertEqual(c.get("/api/dashboard", auth=login).json()["jobs"][0]["counts"], {"preview": 3})
            submit = "/api/jobs/" + first["job_id"] + "/submit?revision=" + first["revision"]
            self.assertEqual(c.post(submit, auth=login).status_code, 401)
            self.assertEqual(c.post(submit, headers=self.review).status_code, 200)
            self.assertEqual(c.get("/api/dashboard", auth=login).json()["jobs"][0]["counts"], {"submitted": 3})
            self.assertEqual(c.get(path, auth=login).headers["cache-control"], "no-store")

    def test_flow(self):
        c = self.client
        self.assertEqual(c.get("/docs").status_code, 200)
        self.assertIn("/api/jobs/{job_id}", c.get("/openapi.json").json()["paths"])
        draft = preview(c, self.uid, self.plan)
        self.assertEqual(draft, preview(c, self.uid, self.plan))
        self.assertEqual(c.put(self.url, json={**self.plan, "sender": "other"}).status_code, 409)
        post = self.url + "/submit?revision=" + draft["revision"]
        self.assertEqual(c.post(post).status_code, 401)
        self.assertEqual(c.post(self.url + "/submit?revision=" + str(uuid4()), headers=self.review).status_code, 409)
        event = dict(event_id=str(uuid4()), kind="suppress", contact="demo-b")
        c.post(self.url + "/events", headers=self.review, json=event).raise_for_status()
        sent = c.post(post, headers=self.review).json()
        self.assertEqual(sent["statuses"], {"demo-a": "submitted", "demo-b": "suppressed"})
        self.assertEqual(c.post(post, headers=self.review).json(), sent)
        for kind in ["delivered", "replied"]:
            event = dict(event_id=str(uuid4()), kind=kind, contact="demo-a")
            for _ in range(2):
                c.post(self.url + "/events", headers=self.review, json=event).raise_for_status()
            self.assertEqual(status(c, self.uid)["statuses"]["demo-a"], kind)
        other = preview(c, str(uuid4()), self.plan)
        duplicate = c.post("/api/jobs/" + other["job_id"] + "/submit?revision=" + other["revision"], headers=self.review)
        self.assertEqual(set(duplicate.json()["statuses"].values()), {"suppressed"})

    def test_rejections(self):
        c = self.client
        for changes, code in [({"account": "other"}, 403), ({"approved": True}, 422),
                              ({"recipients": self.plan["recipients"] * 2}, 422)]:
            self.assertEqual(c.put(self.url, json={**self.plan, **changes}).status_code, code)
        draft = preview(c, self.uid, self.plan)
        c.post(self.url + "/cancel").raise_for_status()
        self.assertEqual(c.post(self.url + "/submit?revision=" + draft["revision"], headers=self.review).status_code, 409)
