import json
QS=[{"question":"Which database should I use?","header":"Database","options":[{"label":"SQLite","description":"One file, nothing to install"},{"label":"Postgres","description":"Better for many users"}]},
    {"question":"Which extras do you want?","header":"Extras","multiSelect":True,"options":["Dark mode","Export to CSV",{"label":"Search"}]},
    {"question":"What should the app be called?","header":"Name","options":[]}]
SEEN=[]
def call(i,n,a): return {"role":"assistant","content":"","tool_calls":[{"id":i,"type":"function","function":{"name":n,"arguments":json.dumps(a)}}],"used":10}
N=[0]
def fake(provider,model,system,messages,tools,cancel,effort="medium"):
    names=[t["function"]["name"] for t in tools]; last=messages[-1]; N[0]+=1; user=[m for m in messages if m["role"]=="user"][-1]["content"]; SEEN.append((names,last))
    if last["role"]=="user" and "ask" in user: return call(f"q{N[0]}","AskUserQuestion",{"questions":json.dumps(QS) if "text" in user else QS})
    if last["role"]=="user" and "finish" in user: return call(f"n{N[0]}","NextStep",{"recap":"The notes app is built and its 12 tests pass. It isn't installed yet.","question":"Install it now?","options":["Install it","Not yet"]})
    if last["role"]=="user" and "agent" in user: return call(f"a{N[0]}","Agent",{"description":"d","prompt":"sub"})
    yield "All done."; return {"role":"assistant","content":"All done.","used":10}
