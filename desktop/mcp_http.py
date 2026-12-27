"""MCP servers that are reached over the web (streamable HTTP), and signing in to them.

Signing in is the standard browser one (OAuth 2.1 with PKCE): RioFlow asks the service how to sign in, introduces itself,
opens the user's own browser on the service's page and waits on this PC for the answer. RioFlow never sees the password.
What it gets is kept in Windows Credential Manager.
"""
from __future__ import annotations

import base64
import hashlib
import html
import http.server
import json
import re
import secrets
import threading
import time
import webbrowser
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from desktop import config

PROTOCOL = "2025-06-18"
WAIT = 300                                     # seconds to finish signing in


class NeedsSignIn(RuntimeError):
    pass


def is_local(url: str) -> bool:
    return (urlparse(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


def check_url(url: str) -> str:
    p = urlparse(url or "")
    if not p.hostname or p.scheme not in ("https", "http") or (p.scheme == "http" and not is_local(url)):
        raise ValueError("The address must start with https:// (http:// only works for this PC).")
    return url


class HTTPServer:
    """The same shape as agent.mcp_client.MCPServer: tools, request, call, close."""

    def __init__(self, name: str, spec: dict, timeout: float = 60):
        self.name, self.url, self.timeout = name, check_url(spec["url"]), timeout
        self.extra = {str(k): str(v) for k, v in (spec.get("headers") or {}).items()}
        self.http, self.lock, self.next_id = requests.Session(), threading.Lock(), 0
        self.session = self.protocol = ""
        self._hello()
        self.tools, cursor = [], None
        while True:
            page = self.request("tools/list", {"cursor": cursor} if cursor else {})
            self.tools += page.get("tools", [])
            cursor = page.get("nextCursor")
            if not cursor or len(self.tools) > 2000:
                break

    def _hello(self):
        self.session = self.protocol = ""
        got = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": "rio", "version": config.VERSION}})
        self.protocol = got.get("protocolVersion", PROTOCOL)
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, msg: dict, timeout: float | None = None):
        for again in (False, True):
            token = access_token(self.name, self.url, renew=again)
            headers = {"Accept": "application/json, text/event-stream", "User-Agent": "RioFlow", **self.extra}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            if self.session:
                headers["Mcp-Session-Id"] = self.session
            if self.protocol:
                headers["MCP-Protocol-Version"] = self.protocol
            r = self.http.post(self.url, json=msg, headers=headers, timeout=(10, timeout or self.timeout), stream=True)
            if r.status_code != 401:
                return r
            r.close()
            if not token:
                break
        raise NeedsSignIn(f"{self.name} needs you to sign in. Open Settings > Accounts.")

    def request(self, method: str, params: dict, timeout: float | None = None) -> dict:
        with self.lock:
            self.next_id += 1
            rid = self.next_id
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        r = self._post(msg, timeout)
        if r.status_code == 404 and self.session and method != "initialize":       # the server forgot us: start over
            r.close()
            self._hello()
            r = self._post(msg, timeout)
        with r:
            if not r.ok:
                raise RuntimeError(f"{self.name} answered {r.status_code}: {r.text[:300]}")
            self.session = r.headers.get("Mcp-Session-Id") or self.session
            answer = self._answer(r, rid)
        if "error" in answer:
            raise RuntimeError(answer["error"].get("message", str(answer["error"])))
        return answer.get("result") or {}

    def _answer(self, r, rid: int) -> dict:
        if "text/event-stream" not in r.headers.get("Content-Type", ""):
            return r.json()
        data = []
        for raw in r.iter_lines(chunk_size=1):
            line = raw.decode("utf-8", "replace")
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif not line and data:
                try:
                    msg = json.loads("\n".join(data))
                except ValueError:
                    msg = {}
                data = []
                if isinstance(msg, dict) and msg.get("id") == rid and ("result" in msg or "error" in msg):
                    return msg
        raise RuntimeError(f"{self.name} closed the connection before it answered")

    def call(self, tool: str, arguments: dict) -> str:
        from agent.mcp_client import result_text
        return result_text(self.request("tools/call", {"name": tool, "arguments": arguments or {}}, timeout=300))

    def close(self):
        self.http.close()


# ===================================================================== what a sign-in leaves behind
_renew = threading.Lock()


def _key(name: str) -> str:
    return f"mcp:{name}"


def access_token(name: str, url: str, renew: bool = False) -> str:
    """The saved token of this server, renewed when it ran out. Only ever sent to the address it was given for."""
    with _renew:
        try:
            t = json.loads(config.secret(_key(name)) or "{}")
        except ValueError:
            t = {}
        if not t.get("access_token") or t.get("url") != url:
            return ""
        if not renew and (not t.get("expires") or time.time() < t["expires"] - 60):
            return t["access_token"]
        if not t.get("refresh_token"):
            return "" if renew else t["access_token"]
        r = requests.post(t["token_endpoint"], headers={"Accept": "application/json"}, timeout=20, allow_redirects=False,
                          data={"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "resource": t["resource"],
                                "client_id": t["client_id"], **({"client_secret": t["client_secret"]} if t.get("client_secret") else {})})
        if r.status_code in (400, 401, 403):
            sign_out(name)                                        # the service ended it: the user signs in again
            return ""
        r.raise_for_status()
        return _keep(name, t, r.json())["access_token"]


def _keep(name: str, base: dict, got: dict) -> dict:
    if not got.get("access_token"):
        raise RuntimeError("the service gave no access")
    t = {**base, "access_token": got["access_token"], "refresh_token": got.get("refresh_token") or base.get("refresh_token", ""),
         "expires": time.time() + float(got["expires_in"]) if got.get("expires_in") else 0}
    config.keep_secret(_key(name), json.dumps(t))
    return t


def sign_out(name: str):
    config.keep_secret(_key(name), "")


def signed_in(name: str) -> bool:
    return bool(config.secret(_key(name)))


# ===================================================================== signing in
def _get(url: str) -> dict:
    try:
        r = requests.get(url, headers={"Accept": "application/json"}, timeout=10)
        got = r.json() if r.ok else {}
        return got if isinstance(got, dict) else {}
    except (requests.RequestException, ValueError):
        return {}


def _discover(url: str) -> tuple[dict, str, str]:
    """(the sign-in service's own description, what to ask access for, which rights)."""
    r = requests.post(url, headers={"Accept": "application/json, text/event-stream", "User-Agent": "RioFlow"}, timeout=15, json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "rio", "version": config.VERSION}}})
    says = r.headers.get("WWW-Authenticate", "")
    p = urlparse(url)
    site, path = f"{p.scheme}://{p.netloc}", p.path.rstrip("/")
    named = re.search(r'resource_metadata="?([^",\s]+)', says)
    about = {}
    for u in ([named[1]] if named else []) + [f"{site}/.well-known/oauth-protected-resource{path}", f"{site}/.well-known/oauth-protected-resource"]:
        if about := _get(u):
            break
    issuer = (about.get("authorization_servers") or [site])[0]
    q = urlparse(issuer)
    base, sub = f"{q.scheme}://{q.netloc}", q.path.rstrip("/")
    for u in (f"{base}/.well-known/oauth-authorization-server{sub}", f"{base}/.well-known/openid-configuration{sub}",
              f"{base}{sub}/.well-known/openid-configuration"):
        service = _get(u)
        if service.get("authorization_endpoint") and service.get("token_endpoint"):
            break
    else:
        raise RuntimeError("This service doesn't offer a sign-in that RioFlow can use.")
    for k in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
        if service.get(k):
            check_url(service[k])
    if "S256" not in (service.get("code_challenge_methods_supported") or ["S256"]):
        raise RuntimeError("This service's sign-in is too old to be safe.")
    asked = re.search(r'scope="([^"]+)"', says)
    return service, about.get("resource") or url, asked[1] if asked else " ".join(about.get("scopes_supported") or [])


def _register(service: dict, back: str) -> dict:
    if not service.get("registration_endpoint"):
        raise RuntimeError("This service only lets apps in that it has approved itself, and RioFlow isn't one of them.")
    ways = service.get("token_endpoint_auth_methods_supported") or ["none"]
    r = requests.post(service["registration_endpoint"], timeout=20, headers={"Accept": "application/json"}, json={
        "client_name": "RioFlow", "redirect_uris": [back], "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none" if "none" in ways else "client_secret_post"})
    got = r.json() if r.ok else {}
    if not got.get("client_id"):
        raise RuntimeError(f"This service didn't accept RioFlow as an app ({r.status_code}).")
    return got


def sign_in(name: str, url: str, cancel: threading.Event, open_page=None):
    """Runs until the user finished in their browser. Raises RuntimeError with the reason when it doesn't work."""
    check_url(url)
    answer: dict = {}
    state, done = secrets.token_urlsafe(24), threading.Event()

    class Back(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            ours = urlparse(self.path).path == "/callback" and secrets.compare_digest(q.get("state", "").encode(), state.encode())
            if ours and not done.is_set():
                answer.update(q)
            good = ours and "code" in q
            text = f"{name} is connected. You can close this page and go back to RioFlow." if good else "This sign-in didn't work. Go back to RioFlow and try again."
            page = f"<!doctype html><meta charset=utf-8><title>RioFlow</title><body style='font:18px system-ui;padding:60px;text-align:center'>{html.escape(text)}".encode()
            self.send_response(200 if good else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            if ours:
                done.set()

    listener = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Back)
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    try:
        service, resource, scope = _discover(url)
        back = f"http://localhost:{listener.server_port}/callback"
        app = _register(service, back)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        ask = {"response_type": "code", "client_id": app["client_id"], "redirect_uri": back, "state": state,
               "code_challenge": challenge, "code_challenge_method": "S256", "resource": resource}
        if scope:
            ask["scope"] = scope
        page = service["authorization_endpoint"]
        (open_page or webbrowser.open)(page + ("&" if "?" in page else "?") + urlencode(ask))
        end = time.time() + WAIT
        while not done.wait(0.3):
            if cancel.is_set():
                raise RuntimeError("Sign-in cancelled.")
            if time.time() > end:
                raise RuntimeError("Nobody finished the sign-in page. Try again.")
        if answer.get("iss") and service.get("issuer") and answer["iss"] != service["issuer"]:
            raise RuntimeError("The answer came from another service, so RioFlow ignored it.")
        if "code" not in answer:
            raise RuntimeError(f"The service said no: {answer.get('error_description') or answer.get('error') or 'no reason given'}"[:200])
        base = {"url": url, "resource": resource, "token_endpoint": service["token_endpoint"], "client_id": app["client_id"],
                "client_secret": app.get("client_secret", "")}
        r = requests.post(service["token_endpoint"], timeout=20, headers={"Accept": "application/json"}, allow_redirects=False, data={
            "grant_type": "authorization_code", "code": answer["code"], "redirect_uri": back, "code_verifier": verifier,
            "resource": resource, "client_id": app["client_id"], **({"client_secret": app["client_secret"]} if app.get("client_secret") else {})})
        if not r.ok:
            raise RuntimeError(f"The service didn't finish the sign-in ({r.status_code}).")
        _keep(name, base, r.json())
    except requests.RequestException as exc:
        raise RuntimeError(f"Couldn't reach the service ({type(exc).__name__}).") from exc
    finally:
        listener.shutdown()
        listener.server_close()
