"""Long jobs aren't cut off, loops still end, Stop works, and broken replies are asked for again. All with a fake server."""
import os,sys,time,tempfile,json,threading,http.server,pathlib
H=pathlib.Path(tempfile.mkdtemp(dir=sys.argv[1])); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
from desktop import engine,config,providers,local_server,chats
providers.context_window=lambda *a:0; config.update(introduction="done",permission_mode="auto"); (H/"f.txt").write_text("x")
MODE=["steps",120]; N=[0]; SECRET="private words"
class S(http.server.BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(s,*a): pass
    def out(s,code,b): s.send_response(code); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_GET(s): s.out(200,b'{"data":[{"id":"m"}]}') if s.path.endswith("models") else s.out(404,b"{}")
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"])); N[0]+=1; n=N[0]; mode,k=MODE
        if mode=="http500" and n<=k: return s.out(500,json.dumps({"error":{"code":500,"message":SECRET}}).encode())
        if mode=="http400": return s.out(400,json.dumps({"error":{"code":400,"message":"bad"}}).encode())
        s.send_response(200); s.send_header("Transfer-Encoding","chunked"); s.end_headers()
        def put(o): b=b"data: "+json.dumps(o).encode()+b"\n\n"; s.wfile.write(b"%x\r\n%s\r\n"%(len(b),b)); s.wfile.flush()
        d=lambda **x: put({"choices":[{"delta":x}]})
        if mode in("steps","forever") and (n<=k or mode=="forever"):
            f=str(H/"f.txt") if mode=="steps" else str(H/"f.txt"); d(tool_calls=[{"index":0,"id":f"c{n}","function":{"name":"Read","arguments":json.dumps({"file_path":f,"offset":n})}}])
        elif mode=="same" : d(tool_calls=[{"index":0,"id":f"c{n}","function":{"name":"Edit","arguments":json.dumps({"file_path":str(H/"none.txt"),"old_string":"a","new_string":"b"})}}]) if n<=6 and n!=4 else d(content="gave up")
        elif mode=="broken" and n<=k: d(content="half"); put({"error":{"code":500,"message":"unparsed output: "+SECRET,"type":"server_error"}}); s.wfile.write(b"0\r\n\r\n"); return
        elif mode=="drop" and n<=k: d(content="half"); s.wfile.flush(); s.close_connection=True; s.connection.close(); return
        else: d(content="all done")
        put({"choices":[{"delta":{},"finish_reason":"stop"}]}); s.wfile.write(b"0\r\n\r\n"); s.wfile.flush()
srv=http.server.ThreadingHTTPServer(("127.0.0.1",0),S); threading.Thread(target=srv.serve_forever,daemon=True).start()
p=config.add_provider("custom",f"http://127.0.0.1:{srv.server_port}/v1","","Swift",["m"])["id"]; config.edit_provider(p,launch="exit")
launched=[]; local_server.launch=lambda q:launched.append(1)
def ask(mode,k=0,effort="low",stop=0):
    MODE[:]=[mode,k]; N[0]=0; c=engine.new_chat(str(H),p,"m",effort,"code"); r=engine.start_run(c["id"],"hello"); t=time.time()
    while not r.done and time.time()-t<50:
        time.sleep(.02)
        if stop and N[0]>=stop: r.cancel.set()
    assert r.done,"never ended"; return r,chats.load_chat(c["id"]),[e["text"] for e in r.events if e["type"]=="server"],[e["message"] for e in r.events if e["type"]=="error"]
r,c,s,e=ask("steps",120); assert N[0]==121 and c["messages"][-1]["content"]=="all done" and not e and not chats.unanswered(c),(N,e); print("PASS Low effort: 120 steps in one go, then finishes")
r,c,s,e=ask("forever",stop=70); assert 70<=N[0]<=73; print("PASS Stop ends a long job at step",N[0])
r,c,s,e=ask("same"); assert c["messages"][-1]["content"]=="gave up" and N[0]<=8; print("PASS a repeated failing call still ends the loop, steps:",N[0])
r,c,s,e=ask("broken",2); assert c["messages"][-1]["content"]=="all done" and len(s)==2 and not e; print("PASS broken reply asked for again:",s[0])
r,c,s,e=ask("http500",1); assert c["messages"][-1]["content"]=="all done" and len(s)==1 and not e; print("PASS error 500 asked again")
r,c,s,e=ask("drop",2); assert c["messages"][-1]["content"]=="all done" and len(s)==2 and not e and not launched,(s,e); print("PASS dropped connection, server still up: asked again, not restarted")
r,c,s,e=ask("broken",99); assert e and N[0]==4; print("PASS gives up after",N[0],"broken replies in a row")
r,c,s,e=ask("http400"); assert e and N[0]==1; print("PASS a refused request is not repeated")
log=(H/"errors.log").read_text(); assert SECRET not in log and "error 500" in log; print("PASS log has no chat text; example:",log.splitlines()[0][20:])
os._exit(0)
