"""Tools the agent can call: JSON schemas (what the model sees) + real implementations.

This module is the single source of truth: the synthetic training data, the
evaluation, and the live agent all read TOOL_SCHEMAS from here, so the model is
trained on exactly the tools it will use.
"""
from __future__ import annotations

import ast
import datetime as dt
import ipaddress
import json
import math
import operator
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"          # file tools and run_python are confined here
MEMORY_FILE = ROOT / "memory.json"
WORKSPACE.mkdir(exist_ok=True)
HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (local-agent)"}


def _fn(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOL_SCHEMAS = [
    _fn("calculator", "Evaluate an arithmetic expression exactly. Supports + - * / // % **, parentheses, "
        "and functions sqrt, log, log10, exp, sin, cos, tan, abs, round, floor, ceil, factorial, and constants pi, e.",
        {"expression": {"type": "string", "description": "e.g. '(17.5 * 3) / 4' or 'sqrt(2) * pi'"}}, ["expression"]),
    _fn("run_python", "Execute Python 3 code and return its stdout/stderr. Use for multi-step computation, "
        "data processing, simulations, or anything too complex for the calculator. Print the results you need.",
        {"code": {"type": "string", "description": "Complete Python program; use print() for output."}}, ["code"]),
    _fn("web_search", "Search the web for current or factual information. Returns titles, URLs and snippets.",
        {"query": {"type": "string", "description": "Search query"},
         "max_results": {"type": "integer", "description": "Number of results (1-10, default 5)"}}, ["query"]),
    _fn("fetch_url", "Download a web page and return its readable text (truncated). Use after web_search to read a source.",
        {"url": {"type": "string", "description": "Full http(s) URL"}}, ["url"]),
    _fn("get_current_datetime", "Get the current date, time and weekday, optionally in a given IANA timezone.",
        {"timezone": {"type": "string", "description": "IANA timezone such as 'Europe/London'. Omit for local time."}}, []),
    _fn("get_weather", "Get current weather and a 3-day forecast for a place.",
        {"location": {"type": "string", "description": "City name, e.g. 'Paris' or 'Austin, Texas'"}}, ["location"]),
    _fn("list_files", "List files in the agent's workspace folder (or a subfolder of it).",
        {"path": {"type": "string", "description": "Subfolder relative to the workspace; default '.'"}}, []),
    _fn("read_file", "Read a text file from the agent's workspace folder.",
        {"path": {"type": "string", "description": "File path relative to the workspace"}}, ["path"]),
    _fn("write_file", "Create or overwrite a text file in the agent's workspace folder.",
        {"path": {"type": "string", "description": "File path relative to the workspace"},
         "content": {"type": "string", "description": "Full text content to write"}}, ["path", "content"]),
    _fn("save_memory", "Store a fact about the user or the conversation in long-term memory so it can be recalled in future chats.",
        {"fact": {"type": "string", "description": "A short, self-contained fact, e.g. 'User's name is Sam'"}}, ["fact"]),
    _fn("recall_memory", "Search long-term memory for previously saved facts.",
        {"query": {"type": "string", "description": "What to look for, e.g. 'name' or 'favorite food'"}}, ["query"]),
]
TOOL_NAMES = {t["function"]["name"] for t in TOOL_SCHEMAS}

# Sub-agents: run by the agent loop (agent/agent.py), not here. A sub-agent gets TOOL_SCHEMAS (it cannot
# delegate again); the main agent gets AGENT_TOOL_SCHEMAS. Training data uses AGENT_TOOL_SCHEMAS.
DELEGATE_SCHEMA = _fn(
    "delegate_task", "Hand a self-contained task to a sub-agent that has the same tools (except this one) and "
    "returns its final report. Calls in the same turn run in parallel, so split independent research, "
    "computation or file work into several delegate_task calls and combine the reports. The sub-agent sees "
    "only `task` and `context`, so include every detail it needs.",
    {"task": {"type": "string", "description": "What the sub-agent must do and what to report back"},
     "context": {"type": "string", "description": "Optional background the sub-agent needs (facts, constraints)"}},
    ["task"])
AGENT_TOOL_SCHEMAS = TOOL_SCHEMAS + [DELEGATE_SCHEMA]


# ---------------------------------------------------------------- calculator
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt, "log": math.log, "log10": math.log10, "exp": math.exp, "sin": math.sin,
          "cos": math.cos, "tan": math.tan, "abs": abs, "round": round, "floor": math.floor,
          "ceil": math.ceil, "factorial": math.factorial}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 10000:
            raise ValueError("exponent too large")
        if isinstance(node.op, ast.Pow) and isinstance(left, int) and left.bit_length() * abs(right) > 1_000_000:
            raise ValueError("the result is too large")
        return _BIN[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
        return _UN[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS:
        if node.func.id == "factorial" and _eval(node.args[0]) > 5000:
            raise ValueError("the result is too large")
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    raise ValueError(f"unsupported expression element: {ast.dump(node)[:60]}")


def calculator(expression: str):
    expr = expression.replace("^", "**").replace("×", "*").replace("÷", "/")
    expr = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", expr)   # drop thousands separators only: 1,234 -> 1234
    value = _eval(ast.parse(expr, mode="eval"))
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    elif isinstance(value, float):
        value = round(value, 10)
    return {"expression": expression, "result": value}


# ---------------------------------------------------------------- python
def run_python(code: str):
    proc = subprocess.run([sys.executable, "-I", "-c", code], cwd=WORKSPACE, capture_output=True,
                          text=True, timeout=30)
    return {"stdout": proc.stdout[-4000:], "stderr": proc.stderr[-2000:], "exit_code": proc.returncode}


# ---------------------------------------------------------------- web
def web_search(query: str, max_results: int = 5):
    from ddgs import DDGS
    n = max(1, min(int(max_results or 5), 10))
    hits, last_err = [], None
    for backend in ("auto", "bing", "google", "wikipedia"):   # individual engines fail intermittently
        try:
            hits = DDGS().text(query, max_results=n, backend=backend)
            if hits:
                break
        except Exception as exc:
            last_err = exc
    if not hits:
        raise RuntimeError(f"no search results ({last_err})")
    return {"query": query, "results": [{"title": h.get("title"), "url": h.get("href"),
                                         "snippet": h.get("body")} for h in hits]}


class _PublicOnly(requests.adapters.HTTPAdapter):
    """Refuses to talk to this PC or its network, whatever a name or a redirect points to: checked on the open connection."""

    def init_poolmanager(self, *a, **kw):
        super().init_poolmanager(*a, **kw)
        pools = self.poolmanager.pool_classes_by_scheme

        def checked(pool):
            class Connection(pool.ConnectionCls):
                def _new_conn(self):
                    sock = super()._new_conn()
                    at = ipaddress.ip_address(sock.getpeername()[0].split("%")[0])
                    if not (getattr(at, "ipv4_mapped", None) or at).is_global:
                        sock.close()
                        raise PermissionError("addresses on this PC or its network can't be opened in this account")
                    return sock
            return type(pool.__name__, (pool,), {"ConnectionCls": Connection})
        self.poolmanager.pool_classes_by_scheme = {scheme: checked(pool) for scheme, pool in pools.items()}


def fetch_url(url: str, public_only: bool = False, limit: int = 5000, whole: bool = False):
    """whole: with the menus, headers and footers of the page, and its date."""
    from bs4 import BeautifulSoup
    if not url.startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    with requests.Session() as s:
        if public_only:
            s.trust_env = False                              # no proxy: it would make the connection in our place
            s.mount("http://", _PublicOnly())
            s.mount("https://", _PublicOnly())
        r = s.get(url, headers=HTTP_HEADERS, timeout=15)
    r.raise_for_status()
    kind = r.headers.get("content-type", "").lower()
    if whole and kind and not any(k in kind for k in ("html", "text", "xml", "json")):
        raise ValueError(f"not a web page but {kind.split(';')[0]}")
    if "charset" not in kind:
        r.encoding = r.apparent_encoding                     # otherwise it is read as Latin-1
    soup = BeautifulSoup(r.text, "html.parser")
    dated = soup.find("meta", {"property": "article:published_time"}) if whole else None
    for tag in soup(["script", "style", "noscript"] + ([] if whole else ["nav", "footer", "header", "aside"])):
        tag.decompose()
    text = " ".join(soup.get_text(" ").split())
    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    return {"url": url, "title": title, "text": text[:limit], "truncated": len(text) > limit,
            **({"date": str(dated.get("content"))[:10]} if dated else {})}


# ---------------------------------------------------------------- time & weather
def get_current_datetime(timezone: str | None = None):
    now = dt.datetime.now(ZoneInfo(timezone)) if timezone else dt.datetime.now().astimezone()
    return {"datetime": now.strftime("%Y-%m-%d %H:%M:%S"), "weekday": now.strftime("%A"),
            "timezone": timezone or str(now.tzinfo)}


_WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
        51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
        71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "rain showers",
        81: "heavy rain showers", 82: "violent rain showers", 85: "snow showers", 86: "heavy snow showers",
        95: "thunderstorm", 96: "thunderstorm with hail", 99: "severe thunderstorm with hail"}


def get_weather(location: str):
    name = location.split(",")[0].strip()
    geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": name, "count": 1}, timeout=10).json()
    if not geo.get("results"):
        raise ValueError(f"location not found: {location}")
    g = geo["results"][0]
    w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
        "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 3,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"}).json()
    c, d = w["current"], w["daily"]
    return {
        "location": f"{g['name']}, {g.get('admin1', '')}, {g.get('country', '')}".replace(", ,", ","),
        "current": {"temperature_c": c["temperature_2m"], "feels_like_c": c["apparent_temperature"],
                    "humidity_pct": c["relative_humidity_2m"], "wind_kmh": c["wind_speed_10m"],
                    "conditions": _WMO.get(c["weather_code"], "unknown")},
        "forecast": [{"date": d["time"][i], "high_c": d["temperature_2m_max"][i], "low_c": d["temperature_2m_min"][i],
                      "precip_chance_pct": d["precipitation_probability_max"][i],
                      "conditions": _WMO.get(d["weather_code"][i], "unknown")} for i in range(len(d["time"]))]}


# ---------------------------------------------------------------- files (confined to WORKSPACE)
def _safe(path: str) -> Path:
    p = (WORKSPACE / (path or ".")).resolve()
    if p != WORKSPACE.resolve() and WORKSPACE.resolve() not in p.parents:
        raise ValueError("path escapes the workspace folder")
    return p


def list_files(path: str = "."):
    p = _safe(path)
    return {"path": path or ".", "entries": [
        {"name": c.name + ("/" if c.is_dir() else ""), "bytes": c.stat().st_size if c.is_file() else None}
        for c in sorted(p.iterdir())]}


def read_file(path: str):
    text = _safe(path).read_text(encoding="utf-8", errors="replace")
    return {"path": path, "content": text[:8000], "truncated": len(text) > 8000}


def write_file(path: str, content: str):
    p = _safe(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return {"path": path, "bytes_written": len(content.encode("utf-8"))}


# ---------------------------------------------------------------- memory
def _load_memory() -> list[str]:
    return json.loads(MEMORY_FILE.read_text(encoding="utf-8")) if MEMORY_FILE.exists() else []


def save_memory(fact: str):
    facts = _load_memory()
    if fact not in facts:
        facts.append(fact)
        MEMORY_FILE.write_text(json.dumps(facts, indent=1), encoding="utf-8")
    return {"saved": fact, "total_facts": len(facts)}


def recall_memory(query: str):
    facts = _load_memory()
    words = {w for w in query.lower().split() if len(w) > 2}
    scored = sorted(((sum(w in f.lower() for w in words), f) for f in facts), reverse=True)
    matches = [f for s, f in scored if s > 0] or facts[-10:]   # fall back to most recent facts
    return {"query": query, "facts": matches[:10]}


IMPLEMENTATIONS = {f.__name__: f for f in [calculator, run_python, web_search, fetch_url, get_current_datetime,
                                           get_weather, list_files, read_file, write_file, save_memory,
                                           recall_memory]}
assert set(IMPLEMENTATIONS) == TOOL_NAMES


def execute(name: str, arguments: dict) -> str:
    """Run a tool and return a JSON string. Errors are returned to the model, never raised."""
    if name not in IMPLEMENTATIONS:
        return json.dumps({"error": f"unknown tool '{name}'. Available: {sorted(TOOL_NAMES)}"})
    try:
        return json.dumps(IMPLEMENTATIONS[name](**(arguments or {})), ensure_ascii=False, default=str)
    except subprocess.TimeoutExpired:
        return json.dumps({"error": "execution timed out after 30s"})
    except Exception as exc:  # the model sees the error and can recover
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"})
