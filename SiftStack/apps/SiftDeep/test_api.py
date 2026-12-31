import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import create_app
from clients.siftdeep import result, submit
from src.worker import run_one


class QueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, DATA_DIR=tmp.name, SUPABASE_URL="", SUPABASE_SERVICE_ROLE_KEY="",
                         SIFTDEEP_DASHBOARD_PASSWORD="test", SIFTDEEP_WORKER_KEY="worker")
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app())
        self.auth = ("operator", "test")
        self.admin = {"X-SiftDeep-Dashboard": "1"}

    def key(self):
        return self.client.post("/api/agent-key", auth=self.auth, headers=self.admin).json()["key"]

    def test_login(self):
        c = self.client
        for route in ["/", "/settings", "/api/jobs", "/api/agent-key"]:
            self.assertEqual(c.get(route).status_code, 401)
        self.assertEqual(c.post("/api/agent-key", auth=self.auth).status_code, 403)
        self.assertEqual(c.post("/api/jobs/claim").status_code, 401)
        self.assertEqual(c.get("/docs").status_code, 200)
        self.assertIn("/api/agent/jobs", c.get("/openapi.json").json()["paths"])
        self.assertEqual(c.get("/api/health").status_code, 200)
        if Path("dist/index.html").exists():
            self.assertEqual(c.get("/", auth=self.auth).status_code, 200)
            self.assertEqual(c.get("/assets/icon-records-nav.svg").status_code, 200)

    def test_queue(self):
        c = self.client
        token = "Bearer " + self.key()
        c.headers["Authorization"] = token
        record = str(uuid4())
        jobs = submit(c, [{"address": addr, "record": record} for addr in ["A", "B"]])
        self.assertEqual(c.post("/api/jobs/claim").status_code, 401)
        c.headers["Authorization"] = "Bearer worker"
        blocked = run_one(c)
        self.assertEqual((blocked["address"], blocked["status"], blocked["note"]), ("A", "failed", ""))
        second = c.post("/api/jobs/claim").json()["job"]
        self.assertEqual(second["id"], jobs[1]["id"])
        self.assertEqual(c.post("/api/jobs/claim").status_code, 409)
        finish = "/api/jobs/" + second["id"] + "/finish"
        body = dict(stage="verified", status="done", detail="Review")
        self.assertEqual(c.post(finish, json=body).status_code, 422)
        body["note"] = "Synthetic finding"
        self.assertEqual(c.post(finish, json={**body, "record": str(uuid4())}).status_code, 422)
        self.assertEqual(c.post(finish, json=body).status_code, 200)
        self.assertEqual(c.post(finish, json=body).status_code, 409)
        again = TestClient(create_app(), headers={"Authorization": token})
        self.assertEqual(result(again, second["id"])["record"], record)
        self.key()
        self.assertEqual(again.get("/api/agent/jobs/" + second["id"]).status_code, 401)

    def test_storage_error(self):
        Path(os.environ["DATA_DIR"], "jobs.json").write_text("broken")
        self.assertEqual(self.client.get("/api/health").status_code, 503)
        self.assertEqual(self.client.post("/api/jobs", headers=self.admin, auth=self.auth,
                                          json={"address": "A"}).status_code, 503)
