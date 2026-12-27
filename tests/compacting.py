import os,sys,time,tempfile
os.environ["RIO_HOME"]=tempfile.mkdtemp(dir=sys.argv[1]); sys.path.insert(0,".")
from desktop import engine,config,providers,chats,compaction
from desktop.runtime import RUNTIME
for n in ("start","ensure","restart"): setattr(RUNTIME,n,lambda *a,**k:None)
p=config.add_provider("custom","http://127.0.0.1:9/v1","","T",["m"])["id"]; seen=[]; toolong=[0]
def fake(provider,model,system,messages,tools,cancel,effort="medium"):
    seen.append(messages); yield "x"
    if toolong[0]>0: toolong[0]-=1; raise RuntimeError("the request exceeds the available context size")
    if "[RioFlow app: this chat" in str(messages[-1]["content"]): return {"role":"assistant","content":"SUMMARY blue=42"}
    return {"role":"assistant","content":"fine","used":900}
providers.stream_turn=fake; providers.context_window=lambda *a:20000
def wait(c):
    for _ in range(100):
        if not engine.is_active(c): return
        time.sleep(.05)
    raise SystemExit("stuck")
def chat(tokens):
    c=engine.new_chat(sys.argv[1],p,"m",None,"chat")
    for i in range(40): c["messages"]+=[{"role":"user","content":f"q{i} "+"word "*300},{"role":"assistant","content":f"a{i}"}]
    c["tokens"]=tokens; engine.save_chat(c); return c["id"]
c=chat(17500); engine.send(c,"go on",[]); wait(c); m=chats.load_chat(c)["messages"]; k=[x for x in m if x["role"]=="compact"]
assert len(k)==1 and "SUMMARY blue=42" in k[0]["content"] and len(m)>=83 and "SUMMARY" in str(seen[-1][0]) and "go on" in str(seen[-1][-1]["content"]); print("PASS compacts by itself at 80%, keeps every message on disk",k[0]["before"],"->",k[0]["after"])
c=chat(3000); engine.compact_chat(c); wait(c); m=chats.load_chat(c)["messages"]; assert m[-1]["role"]=="compact"; print("PASS compact when asked")
c=chat(3000); toolong[0]=1; engine.send(c,"hi",[]); wait(c); m=chats.load_chat(c)["messages"]; assert m[-1]["content"]=="fine",m[-1]; print("PASS recovers when the server says too long; compacted:",any(x["role"]=="compact" for x in m))
