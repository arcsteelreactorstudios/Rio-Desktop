"""Sky Wave and a program that hangs: it says so soon, goes on with others, and never presses anything late"""
import sys,os,time,subprocess,pathlib,ctypes,threading
H=pathlib.Path(sys.argv[1]).resolve(); os.environ["RIO_HOME"]=str(H); sys.path.insert(0,".")
ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(ctypes.windll.kernel32.CreateMutexW(None,0,"RioTestMouse")),90000)   # one test at a time has the mouse
def win(title,x,code): return subprocess.Popen([sys.executable,"-c",f"""
import tkinter as t,ctypes
r=t.Tk(); r.title({title!r}); r.geometry('400x300+{x}+100'); n=t.Label(r,text='0'); n.pack()
def go(e=None): n['text']=str(int(n['text'])+1); open({str(H/'n')!r},'w').write(n['text'])
b=t.Canvas(r,width=200,height=60,bg='white'); b.create_text(60,30,text='Press',font=('Segoe UI',12)); b.bind('<Button-1>',go); b.pack(pady=40)
hang=lambda s: ctypes.PyDLL('kernel32').Sleep(s*1000)
{code}
r.after(80000,r.destroy); r.mainloop()"""],creationflags=0x08000000)
bad=0
def ok(n,c,x=""):
    global bad; bad+=not c; print("ok  " if c else "FAIL",n,"" if c else str(x)[:600],flush=True)
from desktop.skywave import SKY
from desktop import skywave,words
SKY.PATIENCE=2; SKY.LIMIT=4; SKY.on("c")
a=win("Zqx Stuck 41",100,"r.after(7000,lambda:hang(16))"); b=win("Zqx Fine 42",560,"")
def run(f,*x,**k):
    t=time.time()
    try: r=SKY.do(f,*x,**k)
    except Exception as e: r=f"{type(e).__name__}: {e}"
    return r,time.time()-t
answers=lambda: skywave._answers(ctypes.windll.user32.FindWindowW(None,"Zqx Stuck 41"),.3)
try:
    for _ in range(50):
        if len([w for w in run(SKY.list_windows)[0] if "Zqx" in w])==2: break
        time.sleep(.1)
    r,_=run(SKY.look,"Zqx Stuck 41"); ok("before it hangs it is seen","data" in r,r)
    while answers(): time.sleep(.1)
    for n,f in (("look",SKY.look),("snapshot",SKY.snapshot)):
        r,t=run(f); ok(f"{n}: it says the program is frozen ({t:.1f}s)","frozen" in str(r) and "Zqx Stuck 41" in r and t<3.5,(r,t))
    r,t=run(SKY.snapshot,"Zqx Fine 42"); ok(f"another program still works ({t:.1f}s)","window" in r and r["window"]=="Zqx Fine 42",(r,t))
    r,t=run(SKY.snapshot,"Zqx Stuck 41"); ok("asked for by name it says so too","frozen" in str(r),r)
    # a job that hangs half way: it passed the check, then the program froze
    real,skywave._answers=skywave._answers,lambda *a:True; SKY.target,SKY.hwnd=None,0
    stuck=skywave.auto.ControlFromHandle; SKY.hwnd=ctypes.windll.user32.FindWindowW(None,"Zqx Stuck 41"); SKY._choose=lambda w:stuck(SKY.hwnd)
    r,t=run(SKY.click,name="Press"); ok(f"a job that hangs is given up ({t:.1f}s)","too long" in str(r) and t<6,(r,t))
    r,t=run(SKY.snapshot); ok("and until then the next one is told at once","still frozen" in str(r) and t<1,(r,t))
    skywave._answers=real; del SKY._choose
    e=time.time()+25
    while (not answers() or SKY.stuck) and time.time()<e: time.sleep(.2)
    time.sleep(1.5); ok("when it wakes up nothing is pressed late",not (H/"n").exists(),"pressed")
    r,t=run(SKY.click,name="Press"); ok("and it can be used again",(H/"n").exists() and "pressed" in r,r)
finally:
    for p in (a,b): subprocess.run(["taskkill","/PID",str(p.pid),"/T","/F"],capture_output=True)
    words.stop()
print("DONE",bad); sys.stdout.flush(); os._exit(bool(bad))
