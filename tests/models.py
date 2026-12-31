import os,sys; os.environ["RIO_HOME"]=sys.argv[1]; sys.path.insert(0,".")
from desktop import engine,config,phone,server
from fastapi.testclient import TestClient
phone._key="P"*43; config.update(introduction="done"); c=TestClient(server.app,base_url="http://127.0.0.1",headers={"x-rio-token":server.TOKEN})
assert c.post("/api/chats",json={}).json()["provider"]=="downloads"; assert c.get("/api/state").json()["default_model"]=={"provider":"downloads","model":"Small-4B"}
p=config.add_provider("custom","http://127.0.0.1:9/v1","","Swift",["m1"])["id"]
M=lambda **b:c.patch("/api/models",json=b).status_code
assert M(provider=p,model="m1",name=" Swifty ",prompt="You are Swifty the pirate.",default=True)==200
for mode in("chat","code"):
    x=c.post("/api/chats",json={"mode":mode}).json(); assert (x["provider"],x["model"])==(p,"m1"); t=engine.system_prompt(x); assert t.startswith("You are Swifty the pirate.") and "made by Arcsteel" not in t and "memory" in t
    r=c.post("/api/chats",json={"mode":mode,"provider":"downloads","model":"Small-4B"}).json(); assert engine.system_prompt(r).startswith("You are the sharp, friendly AI assistant")
assert M(provider="nope",model="x")>=400 and M(provider=p,model="m1",name="x"*61)==400 and M(provider=p,model="",name="x")==400
assert M(provider=p,model="m1",name="")==200 and config.model_prefs(p,"m1")=={"prompt":"You are Swifty the pirate."}
assert M(provider=p,model="m1",prompt="")==200 and config.load()["models"]=={}
config.remove_provider(p); assert c.post("/api/chats",json={}).json()["provider"]=="downloads"; print("API PASS"); sys.stdout.flush(); os._exit(0)
