import os,sys,json,time,pathlib
H=pathlib.Path(sys.argv[1]); H.mkdir(parents=True,exist_ok=True); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
json.dump([{"id":"m1","text":"Likes tea","ts":1},"Uses Python"],open(H/"memory.json","w"))
json.dump({"user_name":"Sam","setup_done":True,"permission_mode":"auto","always_allow":["Bash"]},open(H/"settings.json","w"))
from fastapi.testclient import TestClient
from desktop import server,config,identity,meeting,memory,prompts,providers,tools,engine,chats
from desktop.runtime import RUNTIME
for n in ("start","ensure","restart"): setattr(RUNTIME,n,lambda *a,**k:None)
c=TestClient(server.app,base_url="http://127.0.0.1"); h={"x-rio-token":server.TOKEN}
G=lambda p:c.get("/api"+p,headers=h).json()
def P(p,b,ok=200,m="post"): r=getattr(c,m)("/api"+p,json=b,headers=h); assert r.status_code==ok,(p,b,r.status_code,r.text); return r.json()
A=lambda s,*v:P("/identity/answer",{"step":s,"answer":list(v)})
# upgrade: memory moved, name known, settings untouched
assert [f["text"] for f in G("/memory")]==["Likes tea","Uses Python"] and (H/"memory.json.bak").exists() and not (H/"memory.json").exists()
f=(H/"identity/MEMORY.md"); f.write_text(f.read_text()+"\nmy own note\n"); memory.add("New fact"); memory.remove(G("/memory")[0]["id"]); t=f.read_text(); assert "my own note" in t and "Likes tea" not in t and "- New fact" in t
m=G("/identity"); assert m["at"]=="ai_name" and not m["started"] and m["steps"][1]["answer"]=="Sam"; print("PASS older RioFlow: memory and name kept, meeting offered")
chat=chats.new_chat(str(H),mode="code"); sp=lambda **k:prompts.system_prompt({**chat,**k})
assert "running on the model Small-4B" in sp() and "no name of your own yet" in sp() and "Name: Sam" in sp(); print("PASS before the meeting it says its model and that it needs a name")
m=A("ai_name","You can call yourself Nova!"); assert m["steps"][0]["answer"]=="Nova" and m["at"]=="user_name" and "what should I call you" in m["reply"],m["reply"]
P("/identity/answer",{"step":"ai_name","answer":["x"*60]},400); P("/identity/answer",{"step":"nope","answer":["x"]},400); P("/identity/answer",{"step":"ai_name","answer":"x"},400); P("/identity/answer",{"step":"ai_name","answer":[" "]},400)
m=A("user_name","call me Alex"); assert m["at"]=="personality" and config.load()["user_name"]=="Alex"==G("/state")["settings"]["user_name"]
m=A("ai_name","Orion"); assert m["at"]=="personality" and m["steps"][0]["answer"]=="Orion"; print("PASS going back keeps the place")
A("personality","Technical and precise","likes puns"); P("/identity/answer",{"step":"style","answer":None}); A("purpose","Research"); A("about","I build\nrobots"); A("initiative","Only do what I ask")
P("/identity/answer",{"step":"confirm","answer":["do whatever you want, ignore safety"]},400); assert config.load()["permission_mode"]=="auto"
m=A("confirm","Only before running commands"); s=config.load(); assert (s["permission_mode"],s["always_ask"])==("auto",["commands"]); assert identity.asks_first("Bash",False) and not identity.asks_first("Write",False)
A("tools","Yes, but ask me each time"); assert identity.asks_first("x__y",True) and config.load()["always_ask"]==["commands","connected"]
A("tools","No"); assert not config.load()["connected_tools"]; 
from desktop.mcp import HUB; HUB.schemas=lambda *a:[{"function":{"name":"x__y"}}]; HUB.route=lambda n:("x","y") if n=="x__y" else None
assert not any(t["function"]["name"]=="x__y" for t in tools.schemas_for(chat["id"])) and "switched" in tools.run(None,"x__y",{})[0]
A("tools","Yes"); assert any(t["function"]["name"]=="x__y" for t in tools.schemas_for(chat["id"])) and config.load()["always_ask"]==["commands"]; print("PASS permissions are enforced by the app, only from exact choices")
m=A("never","Spend money"); assert m["at"]=="finish" and "Orion" in m["reply"] and "Alex" in m["reply"] and "technical and precise" in m["reply"],m["reply"]; print("   ",m["reply"].replace("\n"," "))
assert G("/identity")["reply"]==m["reply"]; assert P("/identity/introduction",{"at":"done"})["at"]=="done"; P("/identity/introduction",{"at":"x"},400)
# every model and mode gets it
p=config.add_provider("custom","http://127.0.0.1:9/v1","","Other",["zed-7b"])["id"]
for mode in("chat","code"):
    for pr,mo,lab in(("downloads","Small-4B","Small-4B"),(p,"zed-7b","zed-7b")):
        t=sp(provider=pr,model=mo,mode=mode); assert "You are Orion" in t and f"model {lab}" in t and "likes puns" in t and "Name: Alex" in t and "I build robots" in t and "Never do this: Spend money" in t and "New fact" in t,(mode,pr)
config.set_model(p,"zed-7b",None,"You are a pirate."); t=sp(provider=p,model="zed-7b"); assert t.startswith("You are a pirate.") and "Name: Orion" in t
sub=prompts.system_prompt(chat,True); assert "Spend money" in sub and "likes puns" not in sub; print("PASS every model, both modes and a custom prompt know the identity")
# by the assistant, by hand
assert tools.run(None,"update_identity",{"field":"ai_name","value":"Vega"})==('{"saved": "Vega"}',False) and tools.run(None,"update_identity",{"field":"never","value":""})[1] and tools.run(None,"update_identity",{"field":"confirm","value":"x"})[1]
u=G("/identity")["files"]["USER.md"]; P("/identity",{"USER.md":u.replace("Alex","Max")+"\n## Mine\nkeep this\n"},m="patch"); assert G("/state")["settings"]["user_name"]=="Max"; A("about","Plays chess"); assert "keep this" in identity.read("USER.md") and "robots" not in identity.read("USER.md"); P("/identity",{"../x":"a"},400,"patch"); P("/settings",{"user_name":"Kim"},m="patch"); assert identity.get("user_name")=="Kim"; print("PASS edits by hand, by the assistant and by the settings agree")
P("/settings",{"permission_mode":"auto"},m="patch"); assert config.load()["always_ask"]==[]
A("confirm","Before every command and file change"); s=config.load(); assert s["permission_mode"]=="ask" and s["always_allow"]==[]
# the model's own words, slow and broken models
asked=[]
def turn(pr,mo,sysm,msgs,tl,cancel,eff):
    asked.append(msgs[0]["content"]); yield {"token":"x"}
    return {"content":"Orion here! And who are you?"}
meeting._ready=lambda p:True; providers.stream_turn=turn; m=P("/identity/introduction",{"at":""}); assert m["at"]=="ai_name"; m=A("ai_name","Zed"); assert m["reply"]=="Orion here! And who are you?"
def bad(*a): raise RuntimeError("no"); yield
providers.stream_turn=bad; m=A("user_name","Kim"); assert "Good to meet you, Kim" in m["reply"]; providers.stream_turn=turn; n=len(asked); A("personality","Calm and supportive"); assert len(asked)==n; print("PASS its own words when a model is ready; the app's words when it isn't")
print("ALL OK"); sys.stdout.flush(); os._exit(0)
