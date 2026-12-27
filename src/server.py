#!/usr/bin/env python3
"""Single-user loopback web service. No remote endpoints or input paths."""

import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from deep import page_image
from example import exercise
from local_model import MODEL_NAME, ROOT, readiness
from worker import write

MIB = 1024 * 1024
PAPER_MAX, PROBLEM_MAX = 32 * MIB, 12 * MIB
IDLE_SECONDS, MAX_SECONDS = 1800, 5400
WEB = ROOT / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}
ROUTE = re.compile(
    r"/api/jobs/([a-f0-9]{48})(?:/(result|report\.md|report\.json|report\.pdf|(?:paper|problem)/\d{1,2}))?"
)


def filename(raw, default):
    name = re.split(r"[/\\]", unquote(raw))[-1]
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name)
    return name[:180] or default


class Problem(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


class Job:
    def __init__(self, root, meta, paper, problem):
        self.id = secrets.token_hex(24)
        self.path = root / self.id
        self.path.mkdir(mode=0o700)
        self.started = self.touched = time.monotonic()
        self.finished = None
        self.process = None
        self.lock = threading.RLock()
        try:
            write(self.path / "input.json", meta)
            (self.path / "paper.pdf").write_bytes(paper)
            if problem:
                (self.path / "problem.pdf").write_bytes(problem)
            # Never put manuscript text or original file names on the command line.
            env = {
                k: os.environ[k]
                for k in ["PATH", "HOME", "LANG", "LC_ALL", "SystemRoot"]
                if k in os.environ
            }
            env.update(
                TMPDIR=str(self.path),
                TEMP=str(self.path),
                TMP=str(self.path),
                HF_HUB_OFFLINE="1",
                DO_NOT_TRACK="1",
                PYTHONUTF8="1",
            )
            self.process = subprocess.Popen(
                [sys.executable, "-B", str(ROOT / "src" / "worker.py")],
                cwd=self.path,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=env,
            )
        except Exception:
            self.close()
            raise

    def running(self):
        if self.process is not None and self.process.poll() is None:
            return True
        if self.finished is None:
            self.finished = time.monotonic()
        return False

    def _signal_worker(self, force=False):
        process = self.process
        if process.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
            elif force:
                process.kill()
            else:
                process.terminate()
        except (ProcessLookupError, PermissionError) as exc:
            # On macOS killpg can return EPERM while the last group member is
            # exiting. Only accept that as success after reaping our own child.
            try:
                process.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                raise exc

    def stop(self):
        if not self.running():
            return
        # The worker writes its final status just before interpreter teardown.
        # Let a completed child exit without racing a signal against that step.
        try:
            self.process.wait(timeout=0.1)
            return
        except subprocess.TimeoutExpired:
            pass
        self._signal_worker()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self._signal_worker(force=True)
            self.process.wait(timeout=3)

    def close(self):
        with self.lock:
            self.stop()
            if self.path.exists():
                shutil.rmtree(self.path)

    def progress(self):
        alive = self.running()
        path = self.path / "progress.json"
        val = (
            json.loads(path.read_text(encoding="utf-8"))
            if path.exists()
            else {"state": "working", "percent": 1, "text": "准备本机审稿"}
        )
        if not alive and val["state"] == "working":
            val.update(state="error", text="本机任务意外中止，请检查内存。可重新选择规则核查。")
        val["early"] = (self.path / "early.json").is_file()
        return val


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.token = secrets.token_urlsafe(32)
        self.temp = tempfile.TemporaryDirectory(prefix="review-room-")
        self.jobs = {}
        self.guard = threading.RLock()
        self.last_sweep = 0
        self.render_slot = threading.BoundedSemaphore(2)
        self.closed = False

    def start(self, meta, paper, problem):
        with self.guard:
            if self.closed or any(job.running() for job in self.jobs.values()):
                raise Problem(409, "本机已有审稿任务运行中。请等待完成或在原页面取消。")
            if len(self.jobs) >= 8:
                raise Problem(409, "尚有多个报告窗口，请先清除不再使用的报告。")
            job = Job(Path(self.temp.name), meta, paper, problem)
            self.jobs[job.id] = job
            return job.id

    def find(self, jid):
        with self.guard:
            job = self.jobs.get(jid)
            if job is None:
                raise Problem(404, "这份审稿已清理或已过期，请重新选择文件。")
            job.touched = time.monotonic()
            return job

    def discard(self, jid):
        with self.guard:
            job = self.jobs.get(jid)
            if job:
                job.close()
                self.jobs.pop(jid, None)

    def service_actions(self):
        now = time.monotonic()
        if now - self.last_sweep < 10:
            return
        self.last_sweep = now
        with self.guard:
            for jid, job in list(self.jobs.items()):
                if job.running():
                    expired = now - job.started > MAX_SECONDS
                else:
                    expired = now - max(job.touched, job.finished) > IDLE_SECONDS
                if expired:
                    try:
                        self.discard(jid)
                    except (OSError, subprocess.TimeoutExpired):
                        # Never lose the handle to a live worker. Retry next sweep.
                        continue

    def server_close(self):
        with self.guard:
            self.closed = True
            for jid in list(self.jobs):
                self.discard(jid)
            self.temp.cleanup()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = "ReviewRoom"
    sys_version = ""
    timeout = 40

    def log_message(self, fmt, *args):
        pass  # No paper names, excerpts or job IDs in access logs.

    def respond(self, data, kind="application/json; charset=utf-8", status=200, attachment=None):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; "
            "style-src 'self'; img-src 'self' blob:; connect-src 'self'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        )
        if attachment:
            self.send_header("Content-Disposition", 'attachment; filename="' + attachment + '"')
        self.end_headers()
        self.wfile.write(data)

    def authorize(self, write_access):
        if self.headers.get_all("Host") != [self.server.host]:
            raise Problem(403, "仅接受本机地址。")
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + self.server.host:
            raise Problem(403, "禁止跨站请求。")
        if self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none"):
            raise Problem(403, "禁止跨站请求。")
        if write_access:
            token = self.headers.get("X-Review-Token", "")
            if not token.isascii() or not hmac.compare_digest(token, self.server.token):
                raise Problem(403, "网页会话已失效，请刷新后再试。")

    def upload(self):
        if self.path != "/api/jobs":
            raise Problem(404, "未找到入口。")
        mode = self.headers.get("X-Review-Mode", "")
        if mode not in ("sample", "deep", "rules"):
            raise Problem(400, "请选择有效的审稿方式。")
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            raise Problem(400, "请一次提交完整文件。")
        size = self.headers["Content-Length"]
        split = self.headers.get("X-Paper-Bytes", "0")
        if not all(re.fullmatch(r"[0-9]{1,10}", v) for v in (size, split)):
            raise Problem(400, "文档大小无效。")
        size, split = int(size), int(split)
        if mode == "sample":
            if size:
                raise Problem(400, "示例不接收自选文件。")
            paper, problem = exercise()
            meta = dict(mode=mode, paper="paper.pdf", problem="problem.pdf")
        else:
            if self.headers.get_content_type() != "application/octet-stream":
                raise Problem(415, "请选择 PDF 文件。")
            if split > PAPER_MAX or size - split > PROBLEM_MAX:
                raise Problem(413, "论文上限 32 MB，题面上限 12 MB。")
            if not 0 < split <= size:
                raise Problem(400, "未收到完整的论文。")
            if mode == "deep" and not readiness()[0]:
                raise Problem(409, readiness()[1])
            paper, problem = self.rfile.read(split), self.rfile.read(size - split)
            if len(paper) + len(problem) != size:
                raise Problem(400, "文件传输中断。")
            if any(b"%PDF-" not in data[:1024] for data in (paper, problem) if data):
                raise Problem(400, "文件头与 PDF 不符，请重新导出并选择。")
            if paper == problem:
                raise Problem(400, "论文和题面相同，请重新选择或清空题面。")
            meta = dict(
                mode=mode,
                paper=filename(self.headers.get("X-Paper-Name", ""), "paper.pdf"),
                problem=filename(self.headers.get("X-Problem-Name", ""), "problem.pdf")
                if problem
                else "",
                ocr=self.headers.get("X-Ocr") != "off",
            )
        self.respond({"id": self.server.start(meta, paper, problem)}, status=202)

    def serve_job(self, job, item):
        with job.lock:
            if not job.path.is_dir():
                raise Problem(404, "任务已清理。")
            if not item:
                return self.respond(job.progress())
            if "/" in item:
                doc, page = item.split("/")
                path = job.path / (doc + ".pdf")
                if not path.is_file() or not 1 <= int(page) <= (60 if doc == "paper" else 20):
                    raise Problem(404, "没有这一页。")
                with self.server.render_slot:
                    data = page_image(path, int(page), 1600)
                return self.respond(data, "image/png")
            if item == "result" and not (job.path / "result.json").exists():
                file = job.path / "early.json"
            else:
                file = job.path / (item if item in ("report.md", "report.pdf") else "result.json")
            if not file.is_file() or (item.startswith("report") and job.progress()["state"] != "done"):
                raise Problem(409, "审稿结果尚未生成。")
            kind = (
                "text/markdown; charset=utf-8"
                if item == "report.md"
                else "application/json; charset=utf-8"
            )
            if item == "report.pdf":
                kind = "application/pdf"
            return self.respond(
                file.read_bytes(), kind, attachment=item if item.startswith("report") else None
            )

    def dispatch(self):
        if self.command == "POST":
            return self.upload()
        match = ROUTE.fullmatch(self.path)
        if self.command == "DELETE":
            if not match or match[2]:
                raise Problem(404, "未找到任务。")
            self.server.discard(match[1])
            return self.respond({"removed": True})
        if self.path in STATIC:
            name, kind = STATIC[self.path]
            return self.respond((WEB / name).read_bytes(), kind)
        if self.path == "/api/status":
            ready, reason = readiness()
            missing = [tool for tool in ("pdfinfo", "pdftotext", "pdftoppm") if not shutil.which(tool)]
            return self.respond(
                dict(
                    ready=ready,
                    reason=reason,
                    model=MODEL_NAME,
                    token=self.server.token,
                    missing=missing,
                    sample=(ROOT / "examples" / "review.json").is_file(),
                )
            )
        if self.path in ("/example/paper.pdf", "/example/problem.pdf"):
            return self.respond(
                exercise()[int("problem" in self.path)],
                "application/pdf",
                attachment=self.path.split("/")[-1],
            )
        if match:
            return self.serve_job(self.server.find(match[1]), match[2])
        raise Problem(404, "未找到该页面。")

    def do_GET(self):
        try:
            self.authorize(self.command != "GET")
            self.dispatch()
        except Problem as exc:
            self.respond({"error": exc.message}, status=exc.code)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, ValueError, subprocess.SubprocessError):
            self.respond({"error": "本机读取失败，请检查文件或重新运行。"}, status=422)

    do_DELETE = do_POST = do_GET


def main():
    p = argparse.ArgumentParser(description="启动本机数学建模审稿室")
    p.add_argument("--port", type=int, default=8765, help="默认 8765。传入 0 自动选空闲端口。")
    args = p.parse_args()
    try:
        server = Server(args.port)
    except OSError:
        print("端口不可用，可使用 --port 0 自动选择空闲端口。", file=sys.stderr)
        return 1

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, stop)
    print("在本机打开 http://" + server.host + "/ ，按 Control+C 停止并清理临时稿。", flush=True)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
