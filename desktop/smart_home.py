"""Lights, plugs and other smart devices in the user's own network, driven directly: no account and no cloud.

RioFlow finds them (a broadcast question, then the devices this PC has talked to lately), the user connects the ones it may
use in Settings > Tools, and only those can be driven, by the tool smart_device. Works with WLED, Shelly, Tasmota, Philips
Hue, Roku and Home Assistant. They are in RIO_HOME/smart_home.json; what they need to let RioFlow in is in keyring.
"""
from __future__ import annotations

import colorsys
import ipaddress
import json
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import keyring
import requests

from desktop import config

FILE = config.HOME / "smart_home.json"
LABEL = {"wled": "WLED light", "shelly": "Shelly switch", "tasmota": "Tasmota device", "hue": "Philips Hue bridge", "roku": "Roku", "homeassistant": "Home Assistant"}
CAN = {"wled": "on, off, toggle, brightness, color, status", "shelly": "on, off, toggle, status (target: channel number)",
       "tasmota": "on, off, toggle, brightness, color, status", "hue": "on, off, toggle, brightness, color, status (target: light name; without it all)",
       "roku": "launch (value: app name), home, back, select, up, down, left, right, play, rewind, forward, volume_up, volume_down, mute, on, off",
       "homeassistant": "status (lists what is there), on, off, toggle, brightness, color or any service name (target: entity id)"}
COLORS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255), "white": (255, 255, 255), "warm white": (255, 197, 143), "yellow": (255, 210, 0),
          "orange": (255, 120, 0), "purple": (150, 0, 255), "pink": (255, 60, 160), "cyan": (0, 255, 255)}
ROKU = {"home": "Home", "play": "Play", "pause": "Play", "select": "Select", "back": "Back", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "volume_up": "VolumeUp",
        "volume_down": "VolumeDown", "mute": "VolumeMute", "off": "PowerOff", "on": "PowerOn", "rewind": "Rev", "forward": "Fwd"}
SHOWN = ("light", "switch", "climate", "media_player", "cover", "fan", "lock", "scene", "script")
PORTS = {"roku": ":8060", "homeassistant": ":8123"}
_lock = threading.Lock()
_found: dict[str, dict] = {}


def connected() -> list[dict]:
    try:
        return config.patiently(lambda: json.loads(FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _save(devices: list[dict]):
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(devices, ensure_ascii=False, indent=1), encoding="utf-8")
    config.patiently(lambda: tmp.replace(FILE))


def public() -> dict:
    mine = connected()
    have = {d["id"] for d in mine}
    return {"connected": [{**d, "label": LABEL[d["kind"]]} for d in mine], "found": [{**d, "label": LABEL[d["kind"]]} for i, d in list(_found.items()) if i not in have]}


def _call(method: str, url: str, **how) -> requests.Response:
    r = requests.request(method, url, timeout=(1.5, 6), allow_redirects=False, **how)
    r.raise_for_status()
    return r


# ===================================================================== finding them
def _who(ip: str) -> dict | None:
    """Ask one address what it is."""
    def device(kind, name, extra=None):
        return {"id": f"{kind}-{ip}", "kind": kind, "host": ip, "name": str(name or LABEL[kind])[:60], **(extra or {})}
    asks = (
        (f"http://{ip}/json/info", lambda j, _: "leds" in j and device("wled", j.get("name"))),
        (f"http://{ip}/shelly", lambda j, _: ("gen" in j or "type" in j) and device("shelly", j.get("name") or j.get("app") or j.get("type"), {"gen": int(j.get("gen", 1))})),
        (f"http://{ip}/cm?cmnd=Status", lambda j, _: "Status" in j and device("tasmota", j["Status"].get("DeviceName") or (j["Status"].get("FriendlyName") or [""])[0])),
        (f"http://{ip}/api/config", lambda j, _: "bridgeid" in j and device("hue", j.get("name"))),
        (f"http://{ip}:8123/manifest.json", lambda j, _: "Home Assistant" in str(j.get("name")) and device("homeassistant", "Home Assistant")),
        (f"http://{ip}:8060/query/device-info", lambda _, t: "<device-info>" in t and device("roku", (re.search(r"<user-device-name>([^<]+)", t) or [0, "Roku"])[1])))
    for url, known in asks:
        try:
            r = requests.get(url, timeout=(1, 2.5), allow_redirects=False)
            if r.status_code == 200 and (got := known({} if r.text.lstrip().startswith("<") else r.json(), r.text)):
                return got
        except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError):
            continue
    return None


def _answering() -> tuple[set[str], set[str]]:
    """(devices, TVs) that answer a broadcast question (SSDP). TVs answer it from standby without waking up."""
    ask = b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: ssdp:all\r\n\r\n'
    sure, tvs, others, end = set(), set(), set(), time.monotonic() + 3
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(ask, ("239.255.255.250", 1900))
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                data, (ip, _) = s.recvfrom(4096)
            except OSError:
                break
            text = data.decode(errors="ignore").lower()
            (sure if "roku" in text or "hue-bridgeid" in text or "ipbridge" in text else tvs if re.search(r"tv|dial|mediarenderer", text) else others).add(ip)
    return sure | others - tvs, tvs - sure


def _nearby() -> set[str]:
    out = subprocess.run(["arp", "-a"], capture_output=True, text=True, errors="replace", timeout=10, creationflags=0x08000000).stdout
    return {ip for ip in re.findall(r"^\s*(\d+\.\d+\.\d+\.\d+)\s+[0-9a-f-]{17}", out, re.M | re.I) if _private(ip) and not ip.endswith(".255")}


def _private(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return a.version == 4 and a.is_private and not (a.is_multicast or a.is_loopback or a.is_link_local or a.is_unspecified)


def scan() -> dict:
    """Only addresses this PC knows; never a TV, which a question could wake up."""
    ours, tvs = _answering()
    hosts = [ip for ip in sorted((ours | _nearby()) - tvs) if _private(ip)][:254]
    with ThreadPoolExecutor(24) as pool:
        for d in pool.map(_who, hosts):
            if d:
                _found[d["id"]] = d
    return public()


def look_at(ip: str) -> dict:
    try:
        ip = str(ipaddress.ip_address(str(ip).strip()))
    except ValueError:
        raise ValueError("Enter an address like 192.168.0.147") from None
    if not _private(ip):
        raise ValueError("Only devices in your own network can be added.")
    d = _who(ip)
    if not d:
        raise ValueError(f"Nothing that RioFlow knows answered at {ip}. Is it switched on?")
    _found[d["id"]] = d
    return public()


# ===================================================================== the user's yes
def connect(did: str, token: str = "") -> dict:
    d = _found.get(did)
    if not d:
        raise KeyError("that device")
    if d["kind"] == "hue":
        got = _call("POST", f"http://{d['host']}/api", json={"devicetype": "rioflow#windows"}).json()[0]
        if "error" in got:
            raise ValueError("Press the round button on the Hue bridge, then Connect again within 30 seconds.")
        token = got["success"]["username"]
    elif d["kind"] == "homeassistant":
        if not token.strip():
            raise ValueError("Home Assistant needs a long-lived access token. You make one in your profile there, under Security.")
        try:
            _call("GET", f"http://{d['host']}:8123/api/", headers={"Authorization": f"Bearer {token.strip()}"})
        except requests.HTTPError:
            raise ValueError("Home Assistant doesn't accept this token.") from None
    if token.strip():
        keyring.set_password(config.KEYRING_SERVICE, f"smart {did}", token.strip())
    with _lock:
        _save([*(x for x in connected() if x["id"] != did), d])
    return public()


def forget(did: str) -> dict:
    with _lock:
        _save([x for x in connected() if x["id"] != did])
    if keyring.get_password(config.KEYRING_SERVICE, f"smart {did}"):
        keyring.delete_password(config.KEYRING_SERVICE, f"smart {did}")
    return public()


# ===================================================================== driving them
def _rgb(value) -> tuple[int, int, int]:
    v = str(value).strip().lower()
    if v in COLORS:
        return COLORS[v]
    if re.fullmatch(r"#?[0-9a-f]{6}", v):
        return tuple(bytes.fromhex(v.lstrip("#")))
    raise ValueError(f"color must be {', '.join(COLORS)} or #rrggbb")


def _percent(value) -> float:
    try:
        return max(1.0, min(100.0, float(str(value).rstrip("% "))))
    except ValueError:
        raise ValueError("brightness needs a value from 1 to 100") from None


def drive(device: str, action: str, value="", target="") -> dict:
    mine, want = connected(), str(device).strip().lower()
    hits = [d for d in mine if want in (d["id"], d["name"].lower())] or [d for d in mine if want and (want in d["name"].lower() or want in LABEL[d["kind"]].lower())]
    if len(hits) != 1:
        raise ValueError("Which device? There are: " + ", ".join(d["name"] for d in mine))
    d, action = hits[0], str(action).strip().lower()
    try:
        done = DRIVE[d["kind"]](d, "http://" + d["host"] + PORTS.get(d["kind"], ""), action, value, str(target or "").strip())
    except requests.RequestException as exc:
        raise RuntimeError(f"{d['name']} didn't answer or refused ({type(exc).__name__}).") from None
    if done is None:
        raise ValueError(f"{d['name']} can do: {CAN[d['kind']]}")
    return {"device": d["name"], "result": done}


def _wled(d, base, a, v, t):
    if a == "status":
        s = _call("GET", base + "/json/state").json()
        return f"{'on' if s['on'] else 'off'}, brightness {round(s['bri'] / 2.55)}%"
    body = ({"on": {"on": True, "off": False, "toggle": "t"}[a]} if a in ("on", "off", "toggle") else {"on": True, "bri": round(_percent(v) * 2.55)} if a == "brightness"
            else {"on": True, "seg": [{"col": [list(_rgb(v))]}]} if a == "color" else None)
    return body and _call("POST", base + "/json/state", json=body) and "done"


def _shelly(d, base, a, v, t):
    channel, new = int(t or 0), d.get("gen", 1) >= 2
    if a == "status":
        s = _call("GET", base + (f"/rpc/Switch.GetStatus?id={channel}" if new else f"/relay/{channel}")).json()
        return "on" if s.get("output" if new else "ison") else "off"
    if a not in ("on", "off", "toggle"):
        return None
    _call("GET", base + (f"/relay/{channel}?turn={a}" if not new else f"/rpc/Switch.Toggle?id={channel}" if a == "toggle" else f"/rpc/Switch.Set?id={channel}&on={str(a == 'on').lower()}"))
    return "done"


def _tasmota(d, base, a, v, t):
    say = {"on": "Power On", "off": "Power Off", "toggle": "Power Toggle", "status": "Power"}.get(a) or (
        f"Dimmer {_percent(v):.0f}" if a == "brightness" else "Color %02X%02X%02X" % _rgb(v) if a == "color" else None)
    return say and _call("GET", base + "/cm", params={"cmnd": say}).text[:200]


def _hue(d, base, a, v, t):
    base += "/api/" + (keyring.get_password(config.KEYRING_SERVICE, f"smart {d['id']}") or "")
    lights = _call("GET", base + "/lights").json()
    if not isinstance(lights, dict):
        raise ValueError("The Hue bridge no longer knows RioFlow. Connect it again in Settings > Tools.")
    if a == "status":
        return "; ".join(f"{x['name']}: {'on' if x['state']['on'] else 'off'}" for x in lights.values())
    ids = [i for i, x in lights.items() if t.lower() in x["name"].lower()]
    if not ids:
        raise ValueError("No light has that name. There are: " + ", ".join(x["name"] for x in lights.values()))
    if a in ("on", "off", "toggle"):
        body = {"on": a == "on" or a == "toggle" and not lights[ids[0]]["state"]["on"]}
    elif a == "brightness":
        body = {"on": True, "bri": round(_percent(v) * 2.54)}
    elif a == "color":
        h, s, _ = colorsys.rgb_to_hsv(*(c / 255 for c in _rgb(v)))
        body = {"on": True, "hue": int(h * 65535), "sat": int(s * 254)}
    else:
        return None
    for i in ids:
        _call("PUT", f"{base}/lights/{i}/state", json=body)
    return "done: " + ", ".join(lights[i]["name"] for i in ids)


def _roku(d, base, a, v, t):
    if a == "launch":
        apps = re.findall(r'<app id="(\d+)"[^>]*>([^<]*)', _call("GET", base + "/query/apps").text)
        app = next((i for i, name in apps if str(v).strip().lower() in name.lower()), None)
        if not app or not str(v).strip():
            raise ValueError("No such app. There are: " + ", ".join(name for _, name in apps))
        _call("POST", f"{base}/launch/{app}")
        return "done"
    return ROKU.get(a) and _call("POST", f"{base}/keypress/{ROKU[a]}") and "done"


def _homeassistant(d, base, a, v, t):
    head = {"Authorization": f"Bearer {keyring.get_password(config.KEYRING_SERVICE, 'smart ' + d['id'])}"}
    if a == "status":
        states = [(s["entity_id"], s["attributes"].get("friendly_name", ""), s["state"]) for s in _call("GET", base + "/api/states", headers=head).json()]
        return "\n".join(f"{i} ({name}): {state}" for i, name, state in states if i.split(".")[0] in SHOWN and t.lower() in f"{i} {name}".lower())[:8000]
    if not re.fullmatch(r"[a-z_]+\.\w+", t) or not re.fullmatch(r"[a-z_]+", a):
        raise ValueError("Give the entity id as target, such as light.kitchen. The action status lists them.")
    body = {"entity_id": t, **({"brightness_pct": _percent(v)} if a == "brightness" else {"rgb_color": list(_rgb(v))} if a == "color" else {})}
    service = {"on": "turn_on", "off": "turn_off", "brightness": "turn_on", "color": "turn_on"}.get(a, a)
    _call("POST", f"{base}/api/services/{quote(t.split('.')[0])}/{service}", json=body, headers=head)
    return "done"


DRIVE = {"wled": _wled, "shelly": _shelly, "tasmota": _tasmota, "hue": _hue, "roku": _roku, "homeassistant": _homeassistant}
