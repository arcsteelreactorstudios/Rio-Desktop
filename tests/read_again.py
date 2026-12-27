"""The words shown while a local model reads, and why it read a chat from the start again: with made-up chats and a pretend server."""
import http.server,json,os,pathlib,sys,tempfile,threading
H=pathlib.Path(tempfile.mkdtemp(dir=sys.argv[1])); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
from desktop import config,providers,local_server
from desktop.mcp import MCPHub
NEXT=[0,0]                                                   # total, kept
class S(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"])); s.send_response(200); s.end_headers(); total,kept=NEXT
        for o in ({"choices":[{"delta":{"content":None}}],"prompt_progress":{"total":total,"cache":kept,"processed":kept+(total-kept)//2}},{"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}):
            s.wfile.write(b"data: "+json.dumps(o).encode()+b"\n\n")
srv=http.server.ThreadingHTTPServer(("127.0.0.1",0),S); threading.Thread(target=srv.serve_forever,daemon=True).start()
config.update(introduction="done"); p=config.get_provider(config.add_provider("custom",f"http://127.0.0.1:{srv.server_port}/v1","","Swift",["m"])["id"])
local_server.is_llama=lambda b:True; providers._takes_effort=lambda b:True
tool=lambda n,d="x":{"type":"function","function":{"name":n,"description":d,"parameters":{}}}
def ask(total,kept,msgs,system="rules",tools=(tool("Read"),tool("kali__scan")),effort="high"):
    NEXT[:]=[total,kept]; said=[]; gen=providers.stream_turn(p,"m",system,[{"role":"user","content":m} for m in msgs],list(tools),threading.Event(),effort)
    for x in gen:
        if isinstance(x,dict) and "server" in x: said.append(x["server"])
    log=H/"errors.log"; return (said or [""])[0],(log.read_text(encoding="utf-8").splitlines() if log.exists() else [])
def again(want,*a,**k):
    n=len(ask(30100,30000,FIRST)[1]); said,log=ask(*a,**k); assert "reading the whole chat again" in said,said
    assert len(log)==n+1 and want in log[-1],log[-1:]; print("PASS",want)
FIRST=["SECRETWORD one","two"]
said,log=ask(30000,0,FIRST); assert said=="Swift is reading the chat… 50%" and not log,(said,log); print("PASS a first read is just reading")
said,log=ask(38000,30000,[*FIRST,"three"]); assert said=="Swift is reading what's new… 50%" and not log,(said,log); print("PASS a big result is new text")
said,log=ask(38100,38000,[*FIRST,"three","four"]); assert said=="" and not log; print("PASS a small step shows nothing")
again("the tools changed (kali)",31000,0,FIRST,tools=[tool("Read")])
again("another order",31000,0,FIRST,tools=[tool("kali__scan"),tool("Read")])
again("the effort changed",31000,0,FIRST,effort="low")
again("the instructions changed",31000,0,FIRST,system="other rules")
again("message 2 of 2 changed",31000,0,[FIRST[0],"edited"])
ask(30100,30000,FIRST); ask(9000,0,["another chat"]); said,log=ask(31000,0,[*FIRST,"x"])
assert "nothing changed, the server had let go of it; 1 other requests" in log[-1] and "31000 tokens, 0 kept" in log[-1],log[-1]; print("PASS let go by the server")
said,log2=ask(9000,0,["one more chat"]); assert said.startswith("Swift is reading the chat") and len(log2)==len(log); print("PASS another chat is not a repeat")
text=(H/"errors.log").read_text(encoding="utf-8"); assert not any(w in text for w in ("SECRETWORD","edited","rules")); assert "SECRETWORD" not in str(providers._sent); print("PASS no chat text is kept")
for i in range(40): ask(100,0,[f"chat {i}"])
assert len(providers._sent)==20; print("PASS only the latest chats are remembered")
class V: tools=[{"name":"t"}]
hub=MCPHub(); hub._listed=lambda n:True; hub.servers={"b":V(),"a":V()}; one=hub.schemas(); hub.servers={"a":V(),"b":V()}; assert hub.schemas()==one; print("PASS a server that starts again keeps its place")
sys.stdout.flush(); os._exit(0)
