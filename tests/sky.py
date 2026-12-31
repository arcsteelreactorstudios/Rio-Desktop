"""Sky Wave on windows this test makes itself: speed, diffs, pictures, dialogs, the replaced servers"""
import sys,os,time,json,subprocess,tempfile,pathlib
H=pathlib.Path(sys.argv[1]).resolve(); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
import ctypes; ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(ctypes.windll.kernel32.CreateMutexW(None,0,"RioTestMouse")),90000)   # one test at a time has the mouse
PS=r'''
Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$f=New-Object Windows.Forms.Form; $f.Text="Zqx Test Records 918"; $f.Size=New-Object Drawing.Size(620,480); $f.StartPosition="Manual"; $f.Location=New-Object Drawing.Point(80,80)
$l=New-Object Windows.Forms.Label; $l.Text="count 0"; $l.Location="20,20"; $f.Controls.Add($l)
$b=New-Object Windows.Forms.Button; $b.Text="Add one"; $b.Location="20,60"; $script:n=0; $b.Add_Click({$script:n++; $l.Text="count $($script:n)"}); $f.Controls.Add($b)
$d=New-Object Windows.Forms.Button; $d.Text="Open box"; $d.Location="120,60"; $d.Add_Click({$g=New-Object Windows.Forms.Form; $g.Text="Zqx Box 918"; $x=New-Object Windows.Forms.Button; $x.Text="Fine"; $x.Add_Click({$g.Close()}); $g.Controls.Add($x); $script:g=$g; $g.Show()}); $f.Controls.Add($d)
$t=New-Object Windows.Forms.TextBox; $t.Location="20,110"; $f.Controls.Add($t)
for($i=0;$i -lt 25;$i++){$c=New-Object Windows.Forms.CheckBox; $c.Text="Row $i"; $c.Location=New-Object Drawing.Point((20+140*($i%4)),(150+30*[math]::Floor($i/4))); $f.Controls.Add($c)}
$k=New-Object Windows.Forms.Timer; $k.Interval=90000; $k.Add_Tick({$f.Close()}); $k.Start()
[Windows.Forms.Application]::Run($f)
'''
(H/"w.ps1").write_text(PS,encoding="utf-8")
p=subprocess.Popen(["powershell","-NoProfile","-ExecutionPolicy","Bypass","-WindowStyle","Hidden","-File",str(H/"w.ps1")],creationflags=0x08000000)
bad=0
def ok(n,c,x=""):
    global bad; bad+=not c; print("ok  " if c else "FAIL",n,"" if c else str(x)[:700],flush=True)
from desktop.skywave import SKY
from desktop import skywave,screen
SKY.on("c"); W="Zqx Test Records 918"
for _ in range(60):
    try: SKY._find_window(W); break
    except Exception: time.sleep(.5)
def timed(f,*a,**k): t=time.time(); r=f(*a,**k); return r,time.time()-t
ref=lambda r,s:int(next(x for x in r["elements"] if s in x).split("]")[0][1:])
try:
    s,t=timed(SKY.snapshot,W); ok(f"reads the window ({t:.2f}s)",s["window"]==W and any("Add one" in x for x in s["elements"]),s)
    add,box=ref(s,"Add one"),ref(s,"Open box")
    u=SKY.snapshot(); ok("looking again at the same thing says so","unchanged" in u and "elements" not in u,u)
    ok("asked once more it gets the list","elements" in SKY.snapshot())
    r,t=timed(SKY.click,ref=add); ok(f"a click tells only what changed ({t:.2f}s)",any("count 1" in x for x in r.get("changed",[])) and len(r["changed"])<4 and "elements" not in r,r)
    r,t=timed(SKY.click,ref=add); ok("the numbers still count","count 2" in str(r.get("changed")),r)
    r,t=timed(SKY.click,ref=box); ok(f"a dialog becomes the target ({t:.2f}s)",r.get("window")=="Zqx Box 918" and "elements" in r,r)
    r=SKY.click(ref=ref(r,"Fine")); ok("and when it closes the app is back",r.get("window")==W,r)
    g,t=timed(SKY.look,W); import base64; d=base64.b64decode(g["data"]); (H/"w.jpg").write_bytes(d); ok(f"a picture of the window ({t:.2f}s)",d[:2]==b"\xff\xd8" and "px" in g["note"],g.keys())
    ok("the same picture isn't sent twice","unchanged" in SKY.look())
    (l,tp,w,h),_=SKY.looked; b=SKY._ctl(SKY.numbers and add).BoundingRectangle if add in SKY.refs else None
    if b is None: SKY.snapshot(W); SKY.snapshot(W); b=SKY.refs[add].BoundingRectangle
    called=[]; SKY.make_way=lambda x,y:called.append((x,y))
    r=SKY.click(px=((b.left+b.right)/2-l)*1000/w,py=((b.top+b.bottom)/2-tp)*1000/h); ok("a click on the picture lands","count 3" in str(r) and called,r)
    SKY.snapshot(W); s=SKY.snapshot(W); s=s if "elements" in s else SKY.snapshot(W)
    r=SKY.type_text("hello",ref=ref(s,"edit")); ok("typing shows in the result","hello" in str(r),r)
    f=SKY.frame(); ok("the live view",f[:2]==b"\xff\xd8")
    ok("screens",len(screen.screens())>=1 and screen.screen_of(SKY.hwnd) in screen.screens())
finally:
    subprocess.run(["taskkill","/PID",str(p.pid),"/T","/F"],capture_output=True)
SKY.off()
# --- servers that would do it on the wrong computer
from desktop import config,chats,tools
from desktop.mcp import HUB
config.update(introduction="done",use_claude_desktop_mcp=False)
class V:
    def __init__(s,n,t): s.name,s.tools=n,[{"name":x} for x in t]
config.MCP_FILE.write_text(json.dumps({"mcpServers":{"windows-mcp":{"command":"uvx","args":["windows-mcp"]},"pc":{"command":"npx","args":["@x/desktop-commander"]},"kali":{"command":"k"}}}))
HUB.servers={"windows-mcp":V("windows-mcp",["Click"]),"pc":V("pc",["start_process"]),"kali":V("kali",["scan"])}
a=chats.new_chat(provider="downloads",model="m"); names=lambda c:[t["function"]["name"] for t in tools.schemas_for(c["id"])]
n=names(a); ok("Windows-MCP is left out, others stay","windows-mcp__Click" not in n and "pc__start_process" in n and "kali__scan" in n,n)
SKY.on(a["id"]); ok("the tools are the same with Sky Wave on",names(a)==n and "desktop_look" in n); 
c=lambda comp:tools.ToolContext(a["id"],str(H),lambda e:None,computer=comp)
ok("a call to it is sent to Sky Wave","request_sky_wave" in tools.misplaced(c(""),"windows-mcp__Click",{}) and not tools.misplaced(c(""),"pc__start_process",{}) and not tools.misplaced(c("x"),"kali__scan",{}))
ok("on a laptop also the one for files","laptop" in tools.misplaced(c("x"),"pc__start_process",{}))
ok("looked up it says so too","request_sky_wave" in str(tools.t_server_tools(c(""),"windows-mcp")))
ok("no second question when it is on","on already" in tools.misplaced(c(""),"request_sky_wave",{})); SKY.off()
print("DONE",bad); sys.stdout.flush(); os._exit(bool(bad))
