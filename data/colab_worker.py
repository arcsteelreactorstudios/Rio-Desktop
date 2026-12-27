"""Tiny job + file endpoint for a Colab runtime, reached through a Cloudflare quick tunnel.

Every request needs `Authorization: Bearer <RIO_SERVER_KEY>`. Files live under /content/rio.
    PUT  /f/<path>          upload a file
    GET  /f/<path>          download a file (supports Range, so big downloads can resume)
    POST /run/<name>        body = bash script; runs it in the background, output in <name>.log
    GET  /jobs              status of every job (running / exit code)
    GET  /log/<name>?n=40   last n lines of a job's log
Standard library only.  Usage:  RIO_SERVER_KEY=... python3 colab_worker.py
"""
import hmac
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

KEY = os.environ["RIO_SERVER_KEY"]
ROOT = Path(os.environ.get("RIO_WORKER_ROOT", "/content/rio")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
JOBS: dict[str, subprocess.Popen] = {}


def safe(rel: str) -> Path:
    p = (ROOT / rel).resolve()
    if p != ROOT and ROOT not in p.parents:
        raise PermissionError(rel)
    return p


class H(BaseHTTPRequestHandler):
    def _auth(self) -> bool:
        if hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {KEY}"):
            return True
        self._send(401, b"unauthorized")
        return False

    def _send(self, code: int, body: bytes, ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        try:
            if u.path == "/jobs":
                st = {n: ("running" if p.poll() is None else p.returncode) for n, p in JOBS.items()}
                return self._send(200, json.dumps(st).encode(), "application/json")
            if u.path.startswith("/log/"):
                n = int(parse_qs(u.query).get("n", ["40"])[0])
                f = safe(u.path[5:] + ".log")
                lines = f.read_text(errors="replace").splitlines()[-n:] if f.exists() else []
                return self._send(200, "\n".join(lines).encode())
            if u.path.startswith("/f/"):
                f = safe(u.path[3:])
                if not f.is_file():
                    return self._send(404, b"no such file")
                size = f.stat().st_size
                start = 0
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):
                    start = int(rng[6:].split("-")[0] or 0)
                self.send_response(206 if start else 200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size - start))
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
                self.end_headers()
                with open(f, "rb") as fh:
                    fh.seek(start)
                    while chunk := fh.read(1 << 20):
                        self.wfile.write(chunk)
                return
            self._send(404, b"not found")
        except PermissionError:
            self._send(403, b"outside /content/rio")

    def do_PUT(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        if not u.path.startswith("/f/"):
            return self._send(404, b"not found")
        f = safe(u.path[3:])
        f.parent.mkdir(parents=True, exist_ok=True)
        left = int(self.headers["Content-Length"])
        tmp = f.with_name(f.name + ".part")
        with open(tmp, "wb") as fh:
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                fh.write(chunk)
                left -= len(chunk)
        if left:
            return self._send(400, b"incomplete upload")
        tmp.replace(f)
        self._send(200, b"ok")

    def do_POST(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        if not u.path.startswith("/run/"):
            return self._send(404, b"not found")
        name = u.path[5:]
        if not name.isidentifier():
            return self._send(400, b"bad job name")
        if name in JOBS and JOBS[name].poll() is None:
            return self._send(409, b"job already running")
        script = safe(name + ".sh")
        script.write_bytes(self.rfile.read(int(self.headers["Content-Length"])))
        log = open(safe(name + ".log"), "wb")
        JOBS[name] = subprocess.Popen(["bash", str(script)], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                      start_new_session=True)
        self._send(200, json.dumps({"started": name, "pid": JOBS[name].pid}).encode(), "application/json")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8092
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
