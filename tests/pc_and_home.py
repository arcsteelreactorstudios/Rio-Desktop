"""Check the PC, watch it, smart devices, pictures, 3D diagrams and asking another model. Everything outside is made up."""
import json
import os
import sys
import time
import types
from pathlib import Path

H = Path(sys.argv[1])
os.environ["RIO_HOME"] = str(H)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(H / "nohome")
sys.path.insert(0, ".")
st = {}
keyring = types.ModuleType("keyring")
keyring.errors = types.ModuleType("keyring.errors")
keyring.errors.PasswordDeleteError = keyring.errors.KeyringError = KeyError
keyring.set_password = lambda s, n, v: st.__setitem__((s, n), v)
keyring.get_password = lambda s, n: st.get((s, n))
keyring.delete_password = lambda s, n: st.pop((s, n))
sys.modules["keyring"], sys.modules["keyring.errors"] = keyring, keyring.errors

from fastapi.testclient import TestClient

from desktop import chats, config, notices, pc, pictures, providers, server, smart_home, tools

bad = 0


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else extra, flush=True)


config.update(introduction="done", permission_mode="auto", learn=False)
c = TestClient(server.app, base_url="http://127.0.0.1", headers={"x-rio-token": server.TOKEN})
cid = chats.new_chat(None, "downloads", "Small-4B", None, "code")["id"]
ctx = tools.ToolContext(cid, str(H), lambda e: None)
use = lambda name, **a: json.loads(tools.run(ctx, name, a)[0])
offered = lambda: [t["function"]["name"] for t in tools.schemas_for(cid, False, "code")]

# the PC: real numbers, a made-up log
log = [{"at": "2026-12-28 10:00", "source": "nvlddmkm", "id": 153, "text": "reset"}, {"at": "2026-12-28 09:00", "source": "nvlddmkm", "id": 153, "text": "old"}]
real, pc.events = pc.events, lambda s: log
r = use("check_pc")
ok("check_pc", r["problems"] == [{"what": "NVIDIA driver error", "times": 2, "last": "2026-12-28 10:00", "first": "2026-12-28 09:00", "latest_message": "reset"}] and r["biggest_programs"] and r["drives"], r)
pc._powershell = lambda script, s=60: '{"off":true,"threats":["C:\\\\bad.exe"]}'
at = notices.latest()
pc.look_at_log()
ok("the first look tells nothing old", [n["title"] for n in notices.since(at)] == ["Virus protection is off", "Windows Defender found a threat"], notices.since(at))
pc.SEEN.write_text(str(time.time() - 100), encoding="utf-8")
pc.look_at_log(); pc.look_at_log()
ok("then a problem is told once", [n["title"] for n in notices.since(at)][2:] == ["Windows noted: NVIDIA driver error"], notices.since(at))
pc.psutil = types.SimpleNamespace(virtual_memory=lambda: types.SimpleNamespace(percent=97), process_iter=lambda a: [])
pc._drives, pc._not_responding = lambda: [("D:\\", 2.0, 500.0), ("E:\\", 0.1, 8.0)], lambda: {7: "Paint (Not Responding)"}
at = notices.latest()
pc.look(); first = [n["title"] for n in notices.since(at)]; pc.look()
ok("memory, a full drive, and an app frozen at two looks", first == ["The PC's memory is almost full", "Drive D:\\ is almost full"] and [n["title"] for n in notices.since(at)][2:] == ["An app doesn't respond"], notices.since(at))
ok("watching is off until the user wants it", config.load()["watch_pc"] is False and c.patch("/api/settings", json={"watch_pc": True}).json()["watch_pc"] is True and c.patch("/api/settings", json={"watch_pc": "x"}).status_code == 400)

# smart devices
said = []


class R:
    def __init__(self, data, code=200): self.text, self.status_code, self._d = data if isinstance(data, str) else json.dumps(data), code, data
    def json(self): return json.loads(self.text)
    def raise_for_status(self):
        if self.status_code >= 400:
            raise smart_home.requests.HTTPError(str(self.status_code))


def get(url, **k):
    site = {"http://192.168.0.5/json/info": {"leds": {}, "name": "Shelf"}, "http://192.168.0.6/shelly": {"gen": 2, "name": "Lamp"}, "http://192.168.0.7/api/config": {"bridgeid": "x", "name": "Bridge"},
            "http://192.168.0.8:8060/query/device-info": "<device-info><user-device-name>Den</user-device-name></device-info>", "http://192.168.0.9:8123/manifest.json": {"name": "Home Assistant"},
            "http://192.168.0.9/shelly": "<html>", "http://192.168.0.9/json/info": ["odd"]}
    return R(site[url]) if url in site else R("", 404)


pressed = []


def request(method, url, **k):
    assert k["allow_redirects"] is False
    said.append((method, url, k.get("json")))
    if url.endswith("/api") and method == "POST":
        return R([{"success": {"username": "u1"}}] if pressed else [{"error": {}}])
    if url.endswith("/lights"):
        return R({"1": {"name": "Desk", "state": {"on": True}}, "2": {"name": "Door", "state": {"on": False}}})
    if ":8123" in url and k["headers"]["Authorization"] != "Bearer good":
        return R("", 401)
    if url.endswith("/query/apps"):
        return R('<apps><app id="12" type="appl">Netflix</app></apps>')
    return R({"on": True, "bri": 255, "output": True})


smart_home.requests.get, smart_home.requests.request = get, request
smart_home._answering = lambda: ({"192.168.0.5", "8.8.8.8"}, {"192.168.0.66"})
smart_home._nearby = lambda: {f"192.168.0.{n}" for n in (6, 7, 8, 9, 66)}
asked = []
who, smart_home._who = smart_home._who, lambda ip: asked.append(ip) or who(ip)
found = c.post("/api/smart/scan", json={}).json()
ok("found, but not used yet", sorted(d["kind"] for d in found["found"]) == ["homeassistant", "hue", "roku", "shelly", "wled"] and not found["connected"] and "smart_device" not in offered(), found)
ok("never asks a TV or an address outside", "192.168.0.66" not in asked and "8.8.8.8" not in asked, asked)
ok("only addresses at home", c.post("/api/smart/scan", json={"address": "8.8.8.8"}).status_code == 400 and c.post("/api/smart/scan", json={"address": "127.0.0.1"}).status_code == 400 and c.post("/api/smart/scan", json={"address": "x/y"}).status_code == 400)
ok("the bridge wants its button first", "button" in c.post("/api/smart/hue-192.168.0.7").json()["error"])
pressed.append(1)
ok("home assistant wants its token", c.post("/api/smart/homeassistant-192.168.0.9", json={"token": "bad"}).status_code == 400 and c.post("/api/smart/homeassistant-192.168.0.9", json={"token": "good"}).status_code == 200)
for d in ("wled-192.168.0.5", "shelly-192.168.0.6", "hue-192.168.0.7", "roku-192.168.0.8"):
    c.post(f"/api/smart/{d}")
ok("connected, the tool names them, and no key is in the file", "smart_device" in offered() and "good" not in smart_home.FILE.read_text() and "u1" not in smart_home.FILE.read_text() and len(smart_home.connected()) == 5)
said.clear()
answers = [use("smart_device", device="shelf", action="brightness", value="40%"), use("smart_device", device="Lamp", action="off"), use("smart_device", device="bridge", action="color", value="red", target="desk"),
           use("smart_device", device="den", action="launch", value="netflix"), use("smart_device", device="home", action="on", target="light.hall")]
ok("they do what they are told", [a.get("result", "").split(":")[0] for a in answers] == ["done"] * 5 and ("POST", "http://192.168.0.5/json/state", {"on": True, "bri": 102}) in said
   and ("GET", "http://192.168.0.6/rpc/Switch.Set?id=0&on=false", None) in said and ("PUT", "http://192.168.0.7/api/u1/lights/1/state", {"on": True, "hue": 0, "sat": 254}) in said
   and ("POST", "http://192.168.0.8:8060/launch/12", None) in said and ("POST", "http://192.168.0.9:8123/api/services/light/turn_on", {"entity_id": "light.hall"}) in said, (answers, said))
ok("mistakes come back in words", all(x in use("smart_device", **a)["error"] for x, a in (("can do", {"device": "Lamp", "action": "dance"}), ("Which device", {"device": "nope", "action": "on"}), ("entity id", {"device": "home", "action": "on", "target": "../x"}))))
ok("forgotten with its key", c.delete("/api/smart/hue-192.168.0.7").json() and not any("hue" in n for _, n in st))
ok("it asks unless Auto-approve is on", tools.needs_approval("smart_device") and tools.needs_approval("make_picture") and tools.needs_approval("ask_model") and not tools.needs_approval("check_pc"))

# pictures
png = b"\xff\xd8\xff" + b"p" * 40
got = []
ok("no key, no tool", "make_picture" not in offered())
c.post("/api/pictures/key", json={"key": "sk_x"})
pictures.requests.get = lambda url, **k: got.append((url, k)) or types.SimpleNamespace(status_code=200, headers={"content-type": "image/jpeg"}, content=png)
r = use("make_picture", description="a goat / on a hill?", width=5000, height=5000)
ok("a picture", "make_picture" in offered() and r["kind"] == "picture" and (config.IMAGES / r["artifact"]).read_bytes() == png and got[0][0].endswith("a%20goat%20%2F%20on%20a%20hill%3F") and got[0][1]["params"]["width"] <= 1536, (r, got))
ok("the page is told only that there is a key", c.get("/api/state").json()["pictures"] is True and "sk_x" not in c.get("/api/state").text)
c.post("/api/pictures/key", json={"key": ""})
ok("removed", "make_picture" not in offered() and not st.get((config.KEYRING_SERVICE, "pictures")))

# 3D
r = use("show_3d", title="Net", objects=[{"id": "a", "shape": "sphere", "position": [0, 0, 0], "repeat": 3}, {"id": "b", "shape": "box", "position": [3], "color": "red"}], links=[{"from": "a", "to": "b", "flow": True}], surface={"z": "sin(x)*y^2", "range": 3})
ok("a 3D diagram", r["kind"] == "3d" and json.loads(c.get(f"/api/artifacts/{r['artifact']}").json()["text"])["objects"][1]["position"] == [3, 0, 0], r)
for what, a in {"cube": {"objects": [{"id": "a", "shape": "cube", "position": [0, 0, 0]}]}, "'zz'": {"objects": [{"id": "a", "shape": "box", "position": [0, 0, 0]}], "links": [{"from": "a", "to": "zz"}]},
                "math": {"surface": {"z": "fetch(x)"}}, "nothing": {"objects": []}, "3 numbers": {"objects": [{"id": "a", "shape": "box", "position": ["q"]}]}}.items():
    e = use("show_3d", title="x", **a).get("error", "")
    ok(f"3D mistake: {what}", (what if what != "cube" else "shape must be") in e, e)

# another model
asked = []


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    asked.append((provider["id"], model, messages, tools_))
    yield "x"
    return {"role": "assistant", "content": "42"}


providers.stream_turn = fake
p = config.add_provider("custom", "https://example.invalid/v1", "k", "Online", ["big"])["id"]
ok("only an online model", c.patch("/api/settings", json={"expert_model": {"provider": "downloads", "model": "Small-4B"}}).status_code == 400 and "ask_model" not in offered())
c.patch("/api/settings", json={"expert_model": {"provider": p, "model": "big"}})
r = use("ask_model", question="What is 6 times 7?")
ok("it gets only the question", "ask_model" in offered() and r["answer"] == "42" and asked == [(p, "big", [{"role": "user", "content": "What is 6 times 7?"}], [])], (r, asked))
print(f"{bad} failed" if bad else "all good", flush=True)
os._exit(bool(bad))
