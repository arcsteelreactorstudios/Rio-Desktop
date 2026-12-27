"""Two chats on a one-at-a-time server that freezes once: both finish, it counts as one stop, and RioFlow says what it waits for."""
import os,sys,time,tempfile,pathlib,socket,json
H=pathlib.Path(tempfile.mkdtemp(dir=sys.argv[1])); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
from desktop import engine,config,providers,local_server
import psutil
s=socket.socket(); s.bind(("127.0.0.1",0)); port=s.getsockname()[1]; s.close()
(H/"srv.py").write_text('''import http.server,json,os,time,pathlib,threading
H=pathlib.Path(__file__).parent; n=len(list(H.glob("start*")))+1; (H/f"start{n}").write_text(""); L=threading.Lock(); B=[False,0]
class S(http.server.BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(s,*a): pass
    def do_GET(s):
        b=json.dumps([{"id":0,"is_processing":B[0],"id_task":1,"n_prompt_tokens_processed":B[1],"next_token":[{"n_decoded":0}]}] if s.path=="/slots" else {"data":[{"id":"m"}]}).encode(); s.send_response(200); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_POST(s):
        q=json.loads(s.rfile.read(int(s.headers["Content-Length"]))); open(H/"asked","a").write(str(q.get("return_progress"))+"\\n")
        s.send_response(200); s.send_header("Transfer-Encoding","chunked"); s.end_headers()
        def put(o): b=b"data: "+json.dumps(o).encode()+b"\\n\\n"; s.wfile.write(b"%x\\r\\n%s\\r\\n"%(len(b),b)); s.wfile.flush()
        with L:
            B[0]=True
            for i in range(1,5):
                B[1]=i; time.sleep(.4); put({"choices":[{"delta":{"role":"assistant","content":None}}],"prompt_progress":{"total":61000,"cache":1000,"processed":1000+15000*i,"time_ms":1}})
            if n==1: time.sleep(90)
            put({"choices":[{"delta":{"content":"finished"}}]}); put({"choices":[{"delta":{},"finish_reason":"stop"}]}); s.wfile.write(b"0\\r\\n\\r\\n"); s.wfile.flush(); B[0]=False
http.server.ThreadingHTTPServer(("127.0.0.1",%d),S).serve_forever()'''.replace("%d",str(port)))
(H/"go.bat").write_text(f'@"{sys.executable}" "{H/"srv.py"}"\r\n')
config.update(introduction="done"); p=config.add_provider("custom",f"http://127.0.0.1:{port}/v1","","Swift",["m"])["id"]; config.edit_provider(p,launch=str(H/"go.bat"))
providers.RUNTIME.unload=lambda:None; providers.context_window=lambda *a:0
local_server.FROZEN,local_server.WATCH_EVERY=4,.5
real=lambda b: next((psutil.Process(c.pid) for c in psutil.net_connections("tcp") if c.status=="LISTEN" and c.laddr.port==port),None)
local_server._process=real
try:
    runs=[]
    for i in range(2): c=engine.new_chat(str(H),p,"m",None,"chat"); runs.append((c["id"],engine.start_run(c["id"],"hello"))); time.sleep(3)
    t=time.time()
    while not all(r.done for _,r in runs) and time.time()-t<70: time.sleep(.1)
    for cid,r in runs:
        print([e["text"] for e in r.events if e["type"]=="server"]); assert r.done and engine.load_chat(cid)["messages"][-1]["content"]=="finished",[e for e in r.events if e["type"]=="error"]
    print("PASS both chats finished after one freeze",round(time.time()-t),"s"); print("stops counted:",len(local_server._stops[p])); assert len(local_server._stops[p])==1
    print("PASS one freeze counts once"); texts=[e["text"] for _,r in runs for e in r.events if e["type"]=="server"]
    assert any("50%" in x for x in texts) and any("busy" in x for x in texts); print("PASS shows reading progress and waiting"); assert "None" not in (H/"asked").read_text()
    local_server._process=lambda b:None; (H/"asked").write_text(""); c=engine.new_chat(str(H),p,"m",None,"chat"); r=engine.start_run(c["id"],"x")
    while not r.done: time.sleep(.1)
    assert (H/"asked").read_text()=="None\n"; print("PASS other servers don't get the extra field")
finally: [q.kill() for q in psutil.process_iter(["cmdline"]) if str(H/"srv.py") in " ".join(q.info["cmdline"] or [])]
sys.stdout.flush(); os._exit(0)
