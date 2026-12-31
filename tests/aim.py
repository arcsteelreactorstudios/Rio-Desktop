"""Sky Wave presses what the model names, on a window that draws its own buttons (this test makes it), and nothing else"""
import sys,os,time,subprocess,pathlib
H=pathlib.Path(sys.argv[1]).resolve(); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
import ctypes; ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(ctypes.windll.kernel32.CreateMutexW(None,0,"RioTestMouse")),90000)   # one test at a time has the mouse
PS=r'''
Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing
$f=New-Object Windows.Forms.Form; $f.Text="Zqx Drawn 731"; $f.Size=New-Object Drawing.Size(900,560); $f.StartPosition="Manual"; $f.Location=New-Object Drawing.Point(90,90); $f.TopMost=$true
$l=New-Object Windows.Forms.Label; $l.Text="pressed none"; $l.Location="650,480"; $l.AutoSize=$true; $f.Controls.Add($l)
$b=New-Object Windows.Forms.Button; $b.Text="&Archive"; $b.Location="650,440"; $b.Add_Click({$l.Text="pressed Archive"}); $f.Controls.Add($b)
$script:at=@(); $x=10; foreach($t in "Add","Edit","Copy","Paste","OK","Print"){$script:at+=,@($t,$x,10,58,22); $x+=60}
$y=60; foreach($t in "January","February","March","April","May","June","July","August","September","October","November","December"){$script:at+=,@($t,20,$y,90,18); $y+=18}
$y=60; foreach($t in "Alpha","Beta"){$script:at+=,@("Repeat $t",250,$y,120,20); $script:at+=,@("Issue",400,$y,60,20); $y+=80}
$script:at+=,@("",600,60,30,30)
$font=New-Object Drawing.Font("Segoe UI",9)
$f.Add_Paint({param($s,$e) foreach($a in $script:at){$e.Graphics.DrawRectangle([Drawing.Pens]::Gray,$a[1],$a[2],$a[3],$a[4]); $e.Graphics.DrawString($a[0],$font,[Drawing.Brushes]::Black,$a[1]+4,$a[2]+1)}})
$f.Add_MouseClick({param($s,$e) $l.Text="pressed background"; foreach($a in $script:at){if($e.X -ge $a[1] -and $e.X -lt $a[1]+$a[3] -and $e.Y -ge $a[2] -and $e.Y -lt $a[2]+$a[4]){$l.Text="pressed "+$(if($a[0]){$a[0]}else{"picture"})+" y"+$a[2]}}})
$k=New-Object Windows.Forms.Timer; $k.Interval=90000; $k.Add_Tick({$f.Close()}); $k.Start()
[Windows.Forms.Application]::Run($f)
'''
(H/"w.ps1").write_text(PS,encoding="utf-8")
p=subprocess.Popen(["powershell","-NoProfile","-ExecutionPolicy","Bypass","-WindowStyle","Hidden","-File",str(H/"w.ps1")],creationflags=0x08000000)
bad=0
def ok(n,c,x=""):
    global bad; bad+=not c; print("ok  " if c else "FAIL",n,"" if c else str(x)[:700],flush=True)
from desktop.skywave import SKY,_fits
from desktop import words
W="Zqx Drawn 731"; SKY.on("c")
for _ in range(60):
    try: SKY._find_window(W); break
    except Exception: time.sleep(.5)
def now():
    SKY.snapshot(W); import uiautomation as a
    return next(c.Name for c,_ in a.WalkControl(SKY.target,maxDepth=4) if (c.Name or "").startswith("pressed"))
def place(x,y):                                                    # a place in the window's inside -> px, py of the picture
    import ctypes; pt=(ctypes.c_long*2)(x,y); ctypes.windll.user32.ClientToScreen(ctypes.c_void_p(SKY.hwnd),pt); l,t,w,h=SKY.looked[0]
    return {"px":round((pt[0]-l)*1000/w),"py":round((pt[1]-t)*1000/h)}
try:
    ok("names are compared fairly",_fits("Copy button","&Copy...")==2 and _fits("Edit","Credit note")==0 and _fits("copy","Copy to all")==1)
    SKY.look(W)
    if not words.read(__import__("PIL.Image",fromlist=["x"]).new("RGB",(200,60),"white")) and words.READER_.failed: print("skip: Windows has no text reader here"); print("DONE",bad); os._exit(bool(bad))
    r=SKY.click(name="Copy",**place(100,20)); ok("aimed at Edit, named Copy: Copy is pressed","Copy" in now() and "Copy" in str(r.get("pressed")),(now(),r))
    r=SKY.click(name="November",**place(60,175)); ok("aimed at July, named November: November is pressed","November" in now(),(now(),r))
    r=SKY.click(name="December"); ok("by name alone","December" in now(),(now(),r))
    r=SKY.click(name="OK"); ok("OK is found","pressed OK" in now(),(now(),r))
    r=SKY.click(name="Archive"); ok("a real button by name, without its number","pressed Archive"==now() and "Archive" in r["pressed"],(now(),r))
    b=now(); r=SKY.click(name="Issue"); ok("two of them: it asks which",r["pressed"]=="nothing" and now()==b and len(next(v for k,v in r.items() if k.startswith("where")))==2,(now(),r,[w for l in SKY._written(SKY.target) for w in l if w[1]>300 and w[2]>170]))
    r=SKY.click(name="Issue",**place(425,148)); ok("and takes the one it is shown","Issue y140" in now(),(now(),r))
    b=now(); r=SKY.click(name="Cancel",**place(100,20)); ok("not there: nothing is pressed",r["pressed"]=="nothing" and now()==b and "Edit" in r["why"],(now(),r))
    r=SKY.click(**place(100,20)); ok("without a name it says what was pressed","Edit" in now() and "Edit" in r["pressed"],(now(),r))
    r=SKY.click(name="warning sign",**place(615,75)); ok("a picture without words can be pressed","picture" in now() and "without words" in r["pressed"],(now(),r))
    s=SKY.snapshot(W); s=s if "elements" in s else SKY.snapshot(W); n=int(next(x for x in s["elements"] if "Archive" in x).split("]")[0][1:])
    b=now(); r=SKY.click(ref=n,name="Copy"); ok("a wrong number is not pressed",r["pressed"]=="nothing" and now()==b,(now(),r))
    r=SKY.click(ref=n,name="Archive"); ok("the right one is","pressed Archive"==now(),(now(),r))
    r=SKY.click(**{k:v for k,v in place(60,139).items()}); ok("between two rows it names the one it pressed","May" in now() and "May" in r["pressed"],(now(),r))
    ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(SKY.hwnd),ctypes.c_void_p(-2),0,0,0,0,3)
    c=subprocess.Popen(["powershell","-NoProfile","-WindowStyle","Hidden","-Command","Add-Type -AssemblyName System.Windows.Forms;$g=New-Object Windows.Forms.Form;$g.Text='Zqx Cover 55';$g.TopMost=$true;$g.StartPosition='Manual';$g.Left=90;$g.Top=160;$g.Width=300;$g.Height=300;$k=New-Object Windows.Forms.Timer;$k.Interval=20000;$k.Add_Tick({$g.Close()});$k.Start();[Windows.Forms.Application]::Run($g)"],creationflags=0x08000000)
    for _ in range(40):
        if any("Zqx Cover" in w for w in SKY.list_windows()): break
        time.sleep(.3)
    time.sleep(.5); ctypes.windll.user32.SetForegroundWindow(SKY.hwnd); SKY.target=SKY._find_window(W); b=now(); r=SKY.click(x=150,y=260); subprocess.run(["taskkill","/PID",str(c.pid),"/T","/F"],capture_output=True)
    ok("a window lying over it is not pressed",r["pressed"]=="nothing" and "Zqx Cover" in r["why"] and now()==b,(now(),r))
finally:
    subprocess.run(["taskkill","/PID",str(p.pid),"/T","/F"],capture_output=True); words.stop()
SKY.off(); print("DONE",bad); sys.stdout.flush(); os._exit(bool(bad))
