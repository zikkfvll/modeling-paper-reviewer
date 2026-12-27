"""HTTP contract, local privacy boundary and report lifecycle. No external network."""

import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from example import exercise
from pdf_report import available
from report import markdown
from server import IDLE_SECONDS, PAPER_MAX, Job, Server, filename


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = Server(0)
        cls.thread = threading.Thread(target=cls.service.serve_forever, daemon=True)
        cls.thread.start()
        cls.paper, cls.problem = exercise()

    @classmethod
    def tearDownClass(cls):
        cls.service.shutdown()
        cls.thread.join(3)
        root = Path(cls.service.temp.name)
        cls.service.server_close()
        assert not root.exists()

    def tearDown(self):
        for key in list(self.service.jobs):
            self.service.discard(key)

    def request(self, method, url, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.service.server_port, timeout=15)
        try:
            c.request(method, url, body=body, headers=headers or {})
            r = c.getresponse()
            value = r.read()
            if r.getheader("Content-Type", "").startswith("application/json"):
                value = json.loads(value)
            return r.status, value, dict(r.getheaders())
        finally:
            c.close()

    def post(self, kind="rules", paper=None, problem=None, **extra):
        paper = self.paper if paper is None else paper
        problem = self.problem if problem is None else problem
        headers = {
            "X-Review-Token": self.service.token,
            "X-Review-Mode": kind,
            "X-Paper-Bytes": str(len(paper)),
            "Content-Type": "application/octet-stream",
            "Origin": "http://" + self.service.host,
        }
        return self.request("POST", "/api/jobs", paper + problem, {**headers, **extra})[:2]

    def wait(self, endpoint):
        until = time.monotonic() + 25
        while time.monotonic() < until:
            code, val, _ = self.request("GET", endpoint)
            self.assertEqual(200, code)
            if val["state"] != "working":
                return val
            threading.Event().wait(0.04)
        self.fail("Local worker exceeded its test deadline")

    @unittest.skipUnless(os.name == "posix", "POSIX process groups")
    def test_exit_race_is_reaped_but_permission_failure_is_not_hidden(self):
        job = Job.__new__(Job)
        job.process = Mock(pid=99)
        job.process.poll.return_value = None
        with patch("server.os.killpg", side_effect=PermissionError("worker exiting")):
            job.process.wait.return_value = 0
            job._signal_worker()
            job.process.wait.assert_called_once()
            job.process.wait.side_effect = subprocess.TimeoutExpired("worker", 0.3)
            with self.assertRaises(PermissionError):
                job._signal_worker()

    def test_worker_known_to_have_exited_is_not_signalled(self):
        job = Job.__new__(Job)
        job.process = Mock()
        job.process.poll.return_value = None
        job.process.wait.return_value = 0
        with patch.object(job, "_signal_worker") as notify:
            job.stop()
            notify.assert_not_called()

    def test_server_only_listens_on_loopback(self):
        self.assertEqual(self.service.server_address[0], "127.0.0.1")
        code, doc, h = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("connect-src 'self'", h["Content-Security-Policy"])
        self.assertEqual("DENY", h["X-Frame-Options"])
        self.assertIn("no-store", h["Cache-Control"])
        self.assertNotIn("Access-Control-Allow-Origin", h)
        self.assertNotIn(b'<script src="http', doc)
        for file in ("/app.js", "/style.css", "/mark.svg", "/example/paper.pdf", "/example/problem.pdf"):
            self.assertEqual(self.request("GET", file)[0], 200)
        self.assertEqual(self.request("GET", "/api/status")[1]["token"], self.service.token)

    def test_reject_remote_origin_and_host(self):
        for headers in [
            {"Origin": "https://example.invalid"},
            {"Origin": "null"},
            {"Host": "example.invalid"},
            {"Sec-Fetch-Site": "cross-site"},
        ]:
            self.assertEqual(self.request("GET", "/api/status", headers=headers)[0], 403)
            self.assertEqual(self.post(**headers)[0], 403)
        self.assertFalse(self.service.jobs)

    def test_unknown_files(self):
        for path in (
            "/.git/config",
            "/../src/server.py",
            "/%2e%2e/.models",
            "/api/jobs",
            "/api/jobs/" + "a" * 48 + "/paper/../input.json",
            "/api/jobs/" + "b" * 48,
        ):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_missing_token_and_validation(self):
        self.assertEqual(self.request("POST", "/api/jobs", body=self.paper)[0], 403)
        self.assertEqual(self.post(**{"X-Review-Token": "other"})[0], 403)
        self.assertEqual(self.post(kind="remote")[0], 400)
        self.assertEqual(self.post(kind="sample")[0], 400)
        self.assertEqual(self.post(paper=b"no pdf")[0], 400)
        self.assertEqual(self.post(problem=self.paper)[0], 400)
        self.assertEqual(self.post(**{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(
            self.post(**{"Content-Length": str(PAPER_MAX * 2), "X-Paper-Bytes": str(PAPER_MAX * 2)})[0],
            413,
        )
        self.assertEqual(self.post(**{"X-Paper-Bytes": "-1"})[0], 400)
        with patch("server.readiness", return_value=(False, "unavailable")):
            self.assertEqual(self.post("deep")[0], 409)
        self.assertFalse(self.service.jobs)

    def test_filename_is_just_display_text(self):
        self.assertEqual(filename("..%2F..%2Ffile.pdf", "doc.pdf"), "file.pdf")
        self.assertEqual(filename("C:%5Cprivate%5Cpaper%0A.pdf", "doc.pdf"), "paper.pdf")
        self.assertEqual(filename("%E8%AE%BA%E6%96%87.pdf", "doc.pdf"), "论文.pdf")

    @unittest.skipUnless(shutil.which("pdftoppm") and shutil.which("pdfinfo"), "Poppler required")
    def test_review_and_purge(self):
        code, job = self.post(**{"X-Paper-Name": "..%2Fsample%20name.pdf"})
        self.assertEqual(code, 202)
        endpoint = "/api/jobs/" + job["id"]
        path = self.service.find(job["id"]).path
        self.assertFalse((path / "sample name.pdf").exists())
        self.assertEqual(self.wait(endpoint)["state"], "done")
        code, d, headers = self.request("GET", endpoint + "/result")
        self.assertEqual(code, 200)
        self.assertEqual(d["source"]["filename"], "sample name.pdf")
        self.assertEqual(d["source"]["sha256"], hashlib.sha256(self.paper).hexdigest())
        self.assertEqual(d["problem"]["physical_pages"], 1)
        self.assertEqual(d["deep"]["state"], "rules")
        self.assertNotIn(os.fspath(path), str(d))
        self.assertEqual(self.request("GET", endpoint + "/report.md")[1].decode(), markdown(d))
        self.assertEqual(self.request("GET", endpoint + "/report.json")[1], d)
        if available():
            self.assertTrue(d["pdf_available"])
            self.assertEqual(self.request("GET", endpoint + "/report.pdf")[1][:5], b"%PDF-")
        for suffix in ("paper/2", "problem/1"):
            code, image, _ = self.request("GET", endpoint + "/" + suffix)
            self.assertEqual(code, 200)
            self.assertTrue(image.startswith(b"\x89PNG"))
        self.assertIn(self.request("GET", endpoint + "/paper/0")[0], (404, 422))
        self.assertEqual(self.request("DELETE", endpoint)[0], 403)
        self.assertEqual(
            self.request("DELETE", endpoint, headers={"X-Review-Token": self.service.token})[0], 200
        )
        self.assertFalse(path.exists())
        self.assertEqual(self.request("GET", endpoint + "/result")[0], 404)

    def test_cancel_single_worker_and_cleanup(self):
        code, job = self.post()
        self.assertEqual(202, code)
        tracked = self.service.find(job["id"])
        if tracked.running():
            self.assertEqual(self.post()[0], 409)
        self.service.discard(job["id"])
        self.assertFalse(tracked.path.exists())
        self.assertIsNotNone(tracked.process.poll())
        self.assertEqual(self.request("GET", "/api/jobs/" + job["id"])[0], 404)

    @unittest.skipUnless(shutil.which("pdfinfo"), "Poppler required")
    def test_invalid_pdf_fails_cleanly(self):
        code, job = self.post(paper=b"%PDF-fake-data", problem=b"")
        self.assertEqual(202, code)
        error = self.wait("/api/jobs/" + job["id"])
        self.assertEqual(error["state"], "error")
        self.assertNotIn(self.service.temp.name, error["text"])

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"), "Poppler required")
    def test_sample_and_idle_expiration(self):
        code, job = self.post("sample", b"", b"")
        self.assertEqual(202, code)
        endpoint = "/api/jobs/" + job["id"]
        self.assertEqual(self.wait(endpoint)["state"], "done")
        d = self.request("GET", endpoint + "/result")[1]
        self.assertTrue(d["sample"])
        self.assertEqual(len(d["deep"]["panels"]), 4)
        obj = self.service.find(job["id"])
        obj.process.wait(6)
        old = time.monotonic() - IDLE_SECONDS - 5
        obj.touched = obj.finished = old
        self.service.last_sweep = old
        self.service.service_actions()
        self.assertFalse(obj.path.exists())
        self.assertNotIn(job["id"], self.service.jobs)
