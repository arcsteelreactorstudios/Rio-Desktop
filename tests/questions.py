import os,sys,time,tempfile,json
os.environ["RIO_HOME"]=tempfile.mkdtemp(dir=sys.argv[1]); sys.path[:0]=[".",os.path.dirname(__file__)]
import askfake
from desktop import engine,config,providers,chats,tools,guard
providers.stream_turn=askfake.fake; providers.context_window=lambda *a:0; config.update(introduction="done",permission_mode="auto")
p=config.add_provider("custom","http://127.0.0.1:9/v1","","Swift",["m"])["id"]
new=lambda mode="code":engine.new_chat(sys.argv[1],p,"m",None,mode)["id"]
def until(f,t=8):
    e=time.time()+t
    while not f():
        assert time.time()<e,"timeout"; time.sleep(.02)
def ask(text="ask me",mode="code"):
    c=new(mode); r=engine.start_run(c,text); until(lambda:r.approvals or r.done); assert r.approvals,[e for e in r.events if e["type"] in("error","tool_result")]; return c,r,next(iter(r.approvals))
res=lambda r:json.loads([e for e in r.events if e["type"]=="tool_result"][-1]["result"])
c,r,a=ask(); q=[e for e in r.events if e["type"]=="question"][0]["questions"]; assert [o["label"] for o in q[1]["options"]]==["Dark mode","Export to CSV","Search"] and q[1]["multiSelect"]; assert next(x for x in engine.list_chats() if x["id"]==c)["waiting"]
r.resolve(a,"answer",[["SQLite"],["Dark mode","Search"],["Notes "]]); until(lambda:r.done); assert [x["answer"] for x in res(r)["answers"]]==["SQLite","Dark mode, Search","Notes"]; print("PASS answers reach the model, also in Auto-approve")
c,r,a=ask("ask as text"); r.resolve(a,"allow"); until(lambda:r.done); assert "skipped" in res(r)["note"]; print("PASS questions sent as text work; anything but answers is a skip")
c,r,a=ask(mode="chat"); engine.send(c,"never mind, hello"); until(lambda:r.done); assert "wrote a message" in res(r)["note"] and chats.load_chat(c)["messages"][-2]["content"]=="never mind, hello"; print("PASS writing a message ends the wait; works in Chat mode")
c,r,a=ask(); t=time.time(); r.stop(); until(lambda:r.done); assert time.time()-t<2; print("PASS Stop while waiting")
c,r,a=ask(); r.resolve(a,"answer",None); until(lambda:r.done); assert all(x["answer"]=="(no answer)" for x in res(r)["answers"]); print("PASS missing answers don't break it")
c=new(); r=engine.start_run(c,"finish"); until(lambda:r.done); n=chats.load_chat(c)["next"]; assert n["options"]==["Install it","Not yet"]; engine.start_run(c,"Install it"); until(lambda:not engine.is_active(c)); assert not chats.load_chat(c).get("next"); print("PASS next-step box is saved, and gone after the next message")
askfake.SEEN.clear(); r=engine.start_run(new(),"agent"); until(lambda:r.done); subs=[s[0] for s in askfake.SEEN if s[1].get("content")=="sub"]; assert subs and not {"AskUserQuestion","NextStep"}&set(subs[0]) and "Read" in subs[0]; print("PASS sub-agents don't ask")
for bad in (None,[],"",[{}],5,{"question":""}): assert "error" in tools.t_ask_user(type("C",(),{"ask_user":None})(),bad),bad
assert not guard.gated("AskUserQuestion") and "NextStep" not in tools.CHAT_TOOLS; print("PASS bad input is refused politely"); sys.stdout.flush(); os._exit(0)
