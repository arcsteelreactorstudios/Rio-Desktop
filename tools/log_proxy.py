"""Tiny local proxy: logs Anthropic-API requests (e.g. from Claude Code) and forwards them to llama-server.
Used once to capture the exact tool schemas Claude Code sends, so Rio can be trained on them.

Usage: python tools/log_proxy.py 8092 http://127.0.0.1:8091 data/claude_code_requests.jsonl
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

PORT, UPSTREAM, LOG = int(sys.argv[1]), sys.argv[2].rstrip("/"), sys.argv[3]


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"path": self.path, "body": json.loads(body or b"{}")}) + "\n")
        path = self.path.split("?")[0]
        r = requests.post(UPSTREAM + path, data=body, headers={"content-type": "application/json"}, stream=True,
                          timeout=900)
        self.send_response(r.status_code)
        self.send_header("content-type", r.headers.get("content-type", "application/json"))
        self.end_headers()
        for chunk in r.iter_content(None):
            self.wfile.write(chunk)
            self.wfile.flush()

    def do_GET(self):
        r = requests.get(UPSTREAM + self.path, timeout=30)
        self.send_response(r.status_code)
        self.end_headers()
        self.wfile.write(r.content)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
