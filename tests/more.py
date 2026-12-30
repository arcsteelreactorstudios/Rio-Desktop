"""The features of 1.0.40 behind the page: organising chats, library, comparing, study sets, code changes, moving chats, folder tasks."""
import json
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

H = sys.argv[1]
os.environ["RIO_HOME"] = H
HOME = Path(H, "nohome")
HOME.mkdir(exist_ok=True)
os.environ["USERPROFILE"] = os.environ["APPDATA"] = str(HOME)
sys.path.insert(0, ".")

from fastapi.testclient import TestClient

from desktop import chats, compare, config, engine, learn, library, people, prompts, providers, server, study, surveillance, tasks, transfer, voice

bad = 0
answers = {}


def ok(name, cond, extra=""):
    global bad
    bad += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else str(extra)[:700], flush=True)


def until(f, s=15):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(.05)
    return False


asked = []


def fake(provider, model, system, messages, tools_, cancel, effort="medium"):
    asked.append((provider["id"], model, system, messages, effort))
    if model == "broken":
        raise RuntimeError("no such model")
    text = next((v.pop(0) if isinstance(v, list) else v for k, v in answers.items() if k in str(messages[-1]["content"])), f"{model} says hi")
    yield text
    return {"role": "assistant", "content": text}


providers.stream_turn, providers.context_window = fake, lambda *a: 0
providers.RUNTIME.start = providers.RUNTIME.ensure = lambda *a, **k: None
learn.later = lambda *a: None
config.update(introduction="done", mode="chat", learn=False, permission_mode="auto", default_cwd=str(HOME))
near = config.add_provider("custom", "http://127.0.0.1:9/v1", "", "Near", ["seer", "other"])["id"]
far = config.add_provider("custom", "https://far.example/v1", "", "Far", ["cloud", "broken"])["id"]
config.update(default_model={"provider": near, "model": "seer"})
web = TestClient(server.app, base_url="http://127.0.0.1", headers={"X-Rio-Token": server.TOKEN})


def call(method, path, body=None, want=200, client=web, **more):
    r = client.request(method, "/api" + path, **({"json": body} if body is not None else {}), **more)
    if r.status_code != want:
        ok(f"{method} {path} gives {want}", False, f"{r.status_code} {r.text}")
    return r.json() if "json" in r.headers.get("content-type", "") else r


def talk(cid, text):
    engine.send(cid, text)
    until(lambda: not engine.is_active(cid))


# ------------------------------------------------------------------ organising
c = call("POST", "/chats", {})["id"]
talk(c, "first question"); talk(c, "second question")
before = chats.load_chat(c)
ok("a reply says which model wrote it", before["messages"][1]["by"] == f"{near}|seer")
call("PATCH", f"/chats/{c}", {"pinned": True, "folder": "  My   work "})
s = next(x for x in call("GET", "/state")["chats"] if x["id"] == c)
ok("pinned and in a folder", s["pinned"] and s["folder"] == "My work" and not s["archived"], s)
ok("putting it away doesn't move it to the top", chats.load_chat(c)["updated"] == before["updated"])
call("PATCH", f"/chats/{c}", {"pinned": False, "folder": "", "archived": True})
s = next(x for x in call("GET", "/state")["chats"] if x["id"] == c)
ok("and taken out again", not s["pinned"] and s["folder"] == "" and s["archived"], s)
pic = Path(config.IMAGES, c); pic.mkdir(parents=True); (pic / "a.jpg").write_bytes(b"x")
chat = chats.load_chat(c); chat["messages"][0]["images"] = [f"{c}/a.jpg"]; chats.save_chat(chat)
ts = [m["ts"] for m in chat["messages"] if m["role"] == "user"]
b = chats.load_chat(call("POST", f"/chats/{c}/branch", {"ts": ts[0]})["id"])
ok("a branch ends after that message's reply", len(b["messages"]) == 2 and b["id"] != c, b["messages"])
ok("and has its own copy of the picture", b["messages"][0]["images"] == [f"{b['id']}/a.jpg"] and Path(config.IMAGES, b["id"], "a.jpg").exists())
a = call("POST", f"/chats/{c}/branch", {"ts": ts[1], "again": True, "provider": far, "model": "cloud"})["id"]
until(lambda: not engine.is_active(a))
a = chats.load_chat(a)
ok("another model answers the same message in a copy", a["messages"][-1]["content"] == "cloud says hi" and a["messages"][-2]["content"] == "second question", a["messages"])
ok("the first chat is as it was", len(chats.load_chat(c)["messages"]) == 4)
call("POST", f"/chats/{c}/branch", {"ts": 1.5}, 404)
t = call("POST", "/chats", {"temporary": True})["id"]
from desktop import memory
memory.add("Zed likes plums")
ok("a temporary chat gets no memory", "plums" not in prompts.system_prompt(chats.load_chat(t)) and "plums" in prompts.system_prompt(chats.load_chat(c)))
chats.clear_temporary()
ok("and is gone after a restart, the others not", not Path(config.CHATS, f"{t}.json").exists() and Path(config.CHATS, f"{c}.json").exists())

# ------------------------------------------------------------------ library
p = call("POST", "/library/prompts", {"name": "Mail", "text": "Write to {{who}}"})
call("POST", "/library/prompts", {"name": "mail", "text": "x"}, 400)
call("POST", "/library/prompts", {"name": "Empty", "text": ""}, 400)
call("GET", "/library/secrets", None, 404)
g = call("POST", "/library/assistants", {"name": "Pirate", "instructions": "Talk like a pirate.", "provider": far, "model": "cloud"})
x = chats.load_chat(call("POST", "/chats", {"assistant": g["id"], "mode": "code"})["id"])
ok("a chat with an assistant has its model and instructions", x["model"] == "cloud" and "Talk like a pirate." in prompts.system_prompt(x) and x["mode"] == "code", x)
call("PUT", f"/library/assistants/{g['id']}", {"name": "Pirate", "instructions": "Talk like a king."})
ok("it keeps them when the assistant changes", "pirate" in prompts.system_prompt(chats.load_chat(x["id"])))
from desktop import tools
ctx = tools.ToolContext(c, str(HOME), emit=lambda ev: None)
ok("a chat writes a note", json.loads(tools.run(ctx, "write_note", {"name": "Shop", "text": "milk"})[0])["saved"] == "Shop")
tools.run(ctx, "write_note", {"name": "shop", "text": "eggs", "add": True})
ok("adds to it and reads it", json.loads(tools.run(ctx, "read_notes", {"name": "SHOP"})[0])["text"] == "milk\n\neggs")
ok("finds it by a word", json.loads(tools.run(ctx, "read_notes", {"search": "eggs"})[0])["notes"][0]["name"] == "Shop")
who = people.add("Kim", "a long password 1")["id"] if hasattr(people, "add") else ""
if who:
    ok("someone else has a library of their own", library.every("notes", who) == [] and library.public(who)["prompts"] == [])
    ok("and may use it, but nothing else that is new", people.may("POST", "/api/library/notes") and people.may("DELETE", "/api/library/notes/x") and people.may("POST", f"/api/chats/{c}/branch")
       and not any(people.may(*r) for r in (("GET", "/api/watch"), ("POST", "/api/watch/switch"), ("GET", "/api/messengers"), ("POST", "/api/backup"), ("POST", "/api/compare"), ("POST", "/api/changes"), ("GET", "/api/usage"), ("POST", "/api/study"), ("POST", "/api/import"))))

# ------------------------------------------------------------------ comparing
call("POST", "/compare", {"text": "hi", "models": [{"provider": near, "model": "seer"}, {"provider": near, "model": "other"}]}, 400)
call("POST", "/compare", {"text": "hi", "models": [{"provider": near, "model": "seer"}]}, 400)
j = call("POST", "/compare", {"text": "hi", "models": [{"provider": near, "model": "seer"}, {"provider": near, "model": "seer", "effort": "low"}, {"provider": far, "model": "cloud"}, {"provider": far, "model": "broken"}]})
until(lambda: not compare.get(j["id"])["busy"])
r = call("GET", f"/compare/{j['id']}")
ok("all answer, and one that fails doesn't stop the others", [a["state"] for a in r["answers"]] == ["ready", "ready", "ready", "failed"], r)
k = chats.load_chat(call("POST", f"/compare/{j['id']}/pick", {"which": 2})["id"])
ok("the picked answer is a chat", [m["content"] for m in k["messages"]] == ["hi", "cloud says hi"] and k["model"] == "cloud", k)
call("POST", f"/compare/{j['id']}/pick", {"which": 3}, 400)

# ------------------------------------------------------------------ study
TEXT = "The heart pumps blood through the body. It has four chambers. " * 3
def make(kind, answer, **more):
    answers.clear(); answers["heart"] = answer; answers["can't be used"] = answer
    sid = call("POST", "/study", {"kind": kind, "text": TEXT, **more})["id"]
    until(lambda: study.get(sid)["state"] in ("ready", "stopped"))
    return study.full(sid)
s = make("cards", "Sure!\n```json\n" + json.dumps({"cards": [{"front": "Chambers?", "back": "Four"}, {"front": "", "back": "x"}, {"front": "Pumps?", "back": "Blood"}]}) + "\n```")
ok("flashcards, the empty one left out", s["state"] == "ready" and [c["front"] for c in s["cards"]] == ["Chambers?", "Pumps?"] and s["due"] == 2, s)
r1 = call("POST", f"/study/{s['id']}/card", {"card": 0, "known": True}); r2 = call("POST", f"/study/{s['id']}/card", {"card": 1, "known": False})
ok("a known card waits a day, the other comes back at once", r1 == {"due": 1, "days": 1} and r2 == {"due": 1, "days": 0}, (r1, r2))
s = make("quiz", ["not json", json.dumps({"questions": [{"question": "How many?", "answers": ["2", "4"], "right": 1, "why": "Four."}, {"question": "Bad", "answers": ["1"], "right": 3}]})])
ok("a quiz, after asking again", s["state"] == "ready" and len(s["questions"]) == 1, s)
call("POST", f"/study/{s['id']}/score", {"right": 1, "of": 1}); call("POST", f"/study/{s['id']}/score", {"right": 5, "of": 1}, 400)
ok("the score is kept", next(x for x in call("GET", "/state")["study"] if x["id"] == s["id"])["score"] == [1, 1])
s = make("map", json.dumps({"name": "Heart", "branches": [{"name": "Chambers", "branches": [{"name": "Four"}]}]}))
ok("a mind map", s["tree"]["branches"][0]["branches"][0]["name"] == "Four", s)
s = make("cards", "I can't.")
ok("an answer that can't be used says so", s["state"] == "stopped" and "stronger model" in s["problem"], s)
import io, wave
def speak(text, v):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\1\0" * 800)
    return b.getvalue()
voice.ready, voice.speak = lambda: True, speak
s = make("talk", json.dumps({"turns": [{"who": "A", "says": "Hello. " * 120}, {"who": "B", "says": "Oh!"}]}))
snd = call("GET", f"/study/{s['id']}/sound")
with wave.open(io.BytesIO(snd.content)) as w:
    ok("a spoken conversation is one sound file", s["state"] == "ready" and w.getnframes() == 3 * 2800, w.getnframes())
ok("long turns are cut at sentences", all(len(p) <= 500 for p in study.pieces("Hello. " * 120)) and study.pieces("x" * 1200) == ["x" * 500, "x" * 500, "x" * 200])
call("DELETE", f"/study/{s['id']}"); call("GET", f"/study/{s['id']}/sound", None, 404)

# ------------------------------------------------------------------ files out and in
e = call("GET", f"/chats/{c}/export?kind=md")
ok("a chat as Markdown", "first question" in e["text"] and "## RioFlow" in e["text"], e)
chat = chats.load_chat(c); chat["title"] = "<b>x</b>"; chats.save_chat(chat)
ok("as a web page, with nothing in it that runs", "<b>x</b>" not in call("GET", f"/chats/{c}/export?kind=html")["text"])
n1, n2 = (call("POST", f"/chats/{c}/export", {"kind": "json"})["name"] for _ in range(2))
ok("saved in Downloads without replacing anything", n1 != n2 and (HOME / "Downloads" / n1).exists() and (HOME / "Downloads" / n2).exists(), (n1, n2))
node = lambda i, parent, role, text, kind="text": {"id": i, "parent": parent, "message": {"author": {"role": role}, "create_time": 1.7e9, "content": {"content_type": kind, "parts": [text]}}}
gpt = [{"id": "g1", "title": "From GPT", "create_time": 1.7e9, "update_time": 1.7e9 + 5, "current_node": "d", "mapping": {"r": {"id": "r", "parent": None, "message": None}, "a": node("a", "r", "system", "secret"),
       "b": node("b", "a", "user", "What is up?"), "old": node("old", "b", "assistant", "an older try"), "d": node("d", "b", "assistant", "The sky")}}]
claude = [{"uuid": "c1", "name": "From Claude", "created_at": "2026-01-02T03:04:05Z", "updated_at": "2026-01-02T03:04:09Z", "chat_messages": [{"sender": "human", "text": "Hey", "created_at": "2026-01-02T03:04:05Z"}, {"sender": "assistant", "text": "", "content": [{"type": "text", "text": "Hello"}]}]}, {"uuid": "c2", "name": "", "chat_messages": []}]
z = Path(H, "gpt.zip")
with zipfile.ZipFile(z, "w") as f:
    f.writestr("x/conversations.json", json.dumps(gpt)); f.writestr("user.json", "{}")
r = call("POST", "/import", content=z.read_bytes())
ok("chats from ChatGPT come in", r == {"added": 1, "known": 0, "from": ["ChatGPT"]}, r)
got = chats.load_chat(next(x["id"] for x in chats.list_saved() if x["title"] == "From GPT"))
ok("with the branch that was open, and their time", [m["content"] for m in got["messages"]] == ["What is up?", "The sky"] and abs(got["updated"] - 1.7e9) < 10 and got["folder"] == "From ChatGPT", got)
ok("a second time adds nothing", call("POST", "/import", content=z.read_bytes())["added"] == 0)
ok("and from Claude", call("POST", "/import", content=json.dumps(claude).encode())["added"] == 1)
call("POST", "/import", content=b"hello", want=400); call("POST", "/import", content=b'{"a": 1}', want=400)

# ------------------------------------------------------------------ backup
if who:
    kims = chats.new_chat(owner=who); kims["title"] = "KIMS SECRET"; chats.save_chat(kims)
tasks.put({"title": "Daily", "prompt": "x", "repeat": "daily", "time": "08:00"})
name = call("POST", "/backup")["name"]
file = HOME / "Downloads" / name
with zipfile.ZipFile(file) as f:
    names = f.namelist()
    text = b"".join(f.read(n) for n in names)
ok("a backup has the chats, the library and the memory", f"chats/{c}.json" in names and "library.json" in names and "identity/MEMORY.md" in names, names)
ok("no addresses of models, nobody else's chats, no people", b"far.example" not in text and b"KIMS SECRET" not in text and not any("people" in n for n in names))
chats.remove_chat(c); Path(H, "tasks.json").unlink(); library.put("notes", {"name": "New", "text": "stays"})
r = call("POST", "/restore", content=file.read_bytes())
ok("what is missing comes back", r["chats"] == 1 and chats.load_chat(c)["title"] == "<b>x</b>", r)
ok("what is there stays", any(n["name"] == "New" for n in library.every("notes")))
ok("and no task starts by itself", tasks.load()[0]["on"] is False)
evil = Path(H, "evil.zip")
with zipfile.ZipFile(evil, "w") as f:
    f.writestr("settings.json", "{}"); f.writestr("chats/../../evil.json", "{}")
call("POST", "/restore", content=evil.read_bytes(), want=400)
call("POST", "/restore", content=z.read_bytes(), want=400)
ok("nothing gets out of the folder", not Path(H).parent.joinpath("evil.json").exists() and not Path(H, "evil.json").exists())

# ------------------------------------------------------------------ usage
u = call("GET", "/usage?days=7")
ok("the numbers are counted, without the imported chats", u["total"]["messages"] >= 3 and len(u["days"]) == 7 and {"seer", "cloud"} <= {m["name"] for m in u["models"]}, u)

# ------------------------------------------------------------------ git
repo = Path(H, "proj"); repo.mkdir()
git = lambda *a: subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *a], cwd=repo, capture_output=True, text=True, check=True).stdout
call("POST", "/changes", {"cwd": str(repo)}, 400)
git("init", "-q"); git("config", "user.name", "T"); git("config", "user.email", "t@example.com")
(repo / "a b.txt").write_text("one\n"); (repo / "ü.txt").write_text("x\n")
r = call("POST", "/changes", {"cwd": str(repo)})
ok("a new project", {f["path"]: f["how"] for f in r["files"]} == {"a b.txt": "new", "ü.txt": "new"} and r["log"] == [], r)
ok("a new file's text", "+one" in call("POST", "/changes/diff", {"cwd": str(repo), "path": "a b.txt"})["diff"])
call("POST", "/changes/separate", {"cwd": str(repo), "name": "x"}, 400)
call("POST", "/changes/commit", {"cwd": str(repo), "message": "start", "paths": ["a b.txt"]})
r = call("POST", "/changes", {"cwd": str(repo)})
ok("only the ticked file is committed", [f["path"] for f in r["files"]] == ["ü.txt"] and r["log"][0]["text"] == "start", r)
(repo / "a b.txt").write_text("two\nthree\n")
r = call("POST", "/changes", {"cwd": str(repo)})
ok("lines are counted", next((f["added"], f["removed"]) for f in r["files"] if f["path"] == "a b.txt") == (2, 1), r)
call("POST", "/changes/diff", {"cwd": str(repo), "path": "../../secret"}, 404)
call("POST", "/changes/commit", {"cwd": str(repo), "message": "x", "paths": ["--all"]}, 400)
(repo / "a b.txt").unlink()
ok("a deleted file can be committed", call("POST", "/changes/commit", {"cwd": str(repo), "message": "gone", "paths": ["a b.txt"]})["id"])
w = call("POST", "/changes/separate", {"cwd": str(repo), "name": "New Idea!"})
ok("a copy on its own branch", w["branch"] == "rioflow/new-idea" and Path(w["cwd"]).name == "proj-new-idea" and w["left"] == 1, w)
call("POST", "/changes/separate", {"cwd": str(repo), "name": "New Idea!"}, 400)

# ------------------------------------------------------------------ a watched folder
box = Path(H, "inbox"); box.mkdir(); (box / "old.txt").write_text("old")
ran = []
tasks.run = lambda tid, files=None: ran.append(files)
f = tasks.put({"title": "Sort", "prompt": "Sort them", "repeat": "folder", "folder": str(box)})
ok("it says when", f["when"] == f"When there are new files in {box}" and f["on"])
look = lambda: tasks.look(time.time())
look(); ok("what is there already isn't new", ran == [])
(box / "a.txt").write_text("1"); (box / "b.crdownload").write_text("1"); look(); ok("a file may still be growing", ran == [])
(box / "a.txt").write_text("12"); look(); ok("and it is", ran == [])
look(); look(); ok("then it starts once, without half downloads", ran == [["a.txt"]], ran)
(box / "a.txt").write_text("changed"); look(); look(); ok("a changed file isn't new", len(ran) == 1, ran)
call("POST", "/tasks", {"title": "x", "prompt": "y", "repeat": "folder", "folder": str(box / "nope")}, 400)
print("\nALL OK" if not bad else f"\n{bad} FAILED")
sys.exit(bool(bad))
