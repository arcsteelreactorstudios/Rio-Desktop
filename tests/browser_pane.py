import os,sys,time,threading,http.server,json
os.environ["RIO_HOME"]=sys.argv[1]; part=sys.argv[2]; sys.path.insert(0,".")
from desktop import engine,config,phone,server,providers,api_panes
from desktop.browser import BROWSER
import uvicorn
providers.RUNTIME.start=providers.RUNTIME.ensure=lambda *a,**k:None; phone._key="P"*43; config.update(introduction="done",mode="code")
opened=[]; api_panes.webbrowser.open=lambda u:opened.append(u)
PAGES={"/":"<title>Home</title><body style='margin:0;font:20px sans-serif'><h1>Home</h1><a id=l href=/two>two</a> <a id=n target=_blank href=/new>new tab</a> <input id=i> <select id=s onchange='document.title=this.value'><option>one<option>two<option>three</select><p id=p>some words to select</p><p id=h onmouseover='document.title=\"hovered\"'>hover me</p><div style='height:3000px;background:linear-gradient(#eef,#66a)'></div>",
"/two":"<title>Two</title><h1>Two</h1>","/new":"<title>New</title><h1>New</h1>","/own":"<title>Own</title><body oncontextmenu='event.preventDefault();document.title=\"ownmenu\"'><h1>Own menu"}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s):
        if s.path=="/slow": time.sleep(8)
        b=("<!doctype html><meta charset=utf-8>"+PAGES.get(s.path,"<title>slow</title>slow")).encode()
        try: s.send_response(200); s.send_header("Content-Type","text/html"); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
        except OSError: pass
h=http.server.ThreadingHTTPServer(("127.0.0.1",0),H); threading.Thread(target=h.serve_forever,daemon=True).start(); U=f"http://127.0.0.1:{h.server_port}"
srv=uvicorn.Server(uvicorn.Config(server.app,host="127.0.0.1",port=0,log_level="warning",log_config=None)); threading.Thread(target=srv.run,daemon=True).start()
while not srv.started: time.sleep(.05)
port=srv.servers[0].sockets[0].getsockname()[1]
bad=0
def ok(name,cond,extra=""):
    global bad; bad+=not cond; print(("ok   " if cond else "FAIL ")+name,extra if not cond else ""); sys.stdout.flush()
def until(f,s=6):
    t=time.time()
    while time.time()-t<s:
        try:
            if f(): return True
        except Exception: pass
        g.wait_for_timeout(100)
    return False
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge",headless=True); ph=part=="phone"
    c=b.new_context(viewport={"width":390,"height":800} if ph else {"width":1440,"height":900},has_touch=ph,is_mobile=ph,permissions=["clipboard-read","clipboard-write"])
    g=c.new_page(); errs=[]; g.on("pageerror",lambda e:errs.append(str(e))); g.goto(f"http://127.0.0.1:{port}/#t="+(phone._key if ph else server.TOKEN)); g.wait_for_timeout(1200); print("page errors",errs) if errs else None
    hidden=lambda:g.evaluate("$('#pane').classList.contains('hidden')"); addr=lambda:g.input_value("#addr"); I=lambda:BROWSER.info
    js=lambda s:BROWSER.evaluate(s)
    def at(sel):                         # where an element of the page is on the app's screen
        r=js(f"()=>{{const r=document.querySelector('{sel}').getBoundingClientRect();return [(r.left+Math.min(r.width/2,40))/innerWidth,(r.top+r.height/2)/innerHeight]}}"); q=g.locator("#browserImg").bounding_box(); return q["x"]+r[0]*q["width"],q["y"]+r[1]*q["height"]
    def go(u): g.fill("#addr",u); g.press("#addr","Enter")
    if ph:
        g.evaluate("setMode('code')") if g.evaluate("typeof setMode")=="function" else None
        for _ in range(3): g.evaluate("offerPane('browser')")
        ok("phone: RioFlow's browser steps don't open the pane",hidden()); ok("phone: a dot shows instead",g.locator("#phoneMenu .badge").count()==1); g.screenshot(path=sys.argv[3]+"/phone_dot.png")
        g.evaluate("openPane('env')"); q=g.locator("#pane").bounding_box(); ok("phone: Details fills the width",q["x"]==0 and q["width"]==390,q)
        g.evaluate("openPane('browser')"); ok("phone: dot gone",g.locator("#phoneMenu .badge").count()==0)
        go(U+"/"); ok("phone: page opens",until(lambda:I()["title"]=="Home")); until(lambda:BROWSER.view["width"]==480); g.wait_for_timeout(900); ok("phone: page sized for the phone",BROWSER.view["width"]==480,BROWSER.view); g.screenshot(path=sys.argv[3]+"/phone.png")
        g.touchscreen.tap(*at("#i")); g.wait_for_timeout(400); ok("phone: a tap on a field opens the keyboard",until(lambda:g.evaluate("document.activeElement.id")=="bKeys")); g.keyboard.type("hi phonx"); g.keyboard.press("Backspace"); g.keyboard.type("e"); ok("phone: typing goes straight into the page",until(lambda:js("()=>i.value")=="hi phone"),js("()=>i.value"))
        g.evaluate("(()=>{const k=$('#bKeys');k.value=k.value.replace('phone','there ');k.dispatchEvent(new InputEvent('input',{isComposing:true}))})()"); ok("phone: a word the keyboard corrects",until(lambda:js("()=>i.value")=="hi there "),js("()=>i.value"))
        [g.keyboard.press("Backspace") for _ in range(14)]; ok("phone: deleting everything, and more",until(lambda:js("()=>i.value")=="") and g.evaluate("document.activeElement.id")=="bKeys",js("()=>i.value")); g.keyboard.type("ok"); ok("phone: and typing on",until(lambda:js("()=>i.value")=="ok"))
        g.touchscreen.tap(*at("h1")); ok("phone: a tap elsewhere closes it",until(lambda:g.evaluate("document.activeElement.id")!="bKeys"))
        cd=c.new_cdp_session(g); q=g.locator("#browserImg").bounding_box(); x,y=q["x"]+200,q["y"]+400
        T=lambda k,yy:cd.send("Input.dispatchTouchEvent",{"type":k,"touchPoints":[] if k=="touchEnd" else [{"x":x,"y":yy}]})
        T("touchStart",y); [T("touchMove",y-d) for d in range(20,220,20)]; T("touchEnd",0); ok("phone: swipe scrolls",until(lambda:js("()=>scrollY")>100)); js("()=>scrollTo(0,0)"); g.wait_for_timeout(200)
        x,y0=at("#l"); T("touchStart",y0); g.wait_for_timeout(1300); T("touchEnd",0); ok("phone: hold opens the menu",g.locator("#menu .mi",has_text="Open link in new tab").count()==1); g.evaluate("hideMenu()")
        g.touchscreen.tap(*at("#l")); ok("phone: tap follows a link",until(lambda:I()["title"]=="Two"))
        g.click("#closePane"); [g.evaluate("offerPane('browser')") for _ in range(3)]; g.wait_for_timeout(500); ok("phone: stays closed after Hide",hidden())
    else:
        g.evaluate("closePane();offerPane('browser')"); ok("PC: pane opens when RioFlow browses",not hidden())
        go(U+"/"); ok("address opens",until(lambda:I()["title"]=="Home")); until(lambda:BROWSER.view!={"width":1280,"height":800}); g.wait_for_timeout(700)
        q=g.locator("#browserImg").bounding_box(); s=g.locator("#browserScreen").bounding_box(); ok("page fills the pane",abs(q["height"]-s["height"])<4,(q,s)); w0=s["width"]; g.screenshot(path=sys.argv[3]+"/pc.png")
        g.mouse.click(*at("#i")); g.keyboard.type("hello"); ok("typing",until(lambda:js("()=>i.value")=="hello"),js("()=>i.value"))
        g.keyboard.press("Control+a"); g.keyboard.press("Control+c"); g.wait_for_timeout(500); ok("Ctrl+C copies out",g.evaluate("navigator.clipboard.readText()")=="hello"); g.evaluate("navigator.clipboard.writeText('pasted')"); g.locator("#browserScreen").focus(); g.keyboard.press("Control+v"); ok("Ctrl+V pastes in",until(lambda:js("()=>i.value")=="pasted"),js("()=>i.value"))
        g.mouse.move(*at("#h")); ok("hover",until(lambda:I()["title"]=="hovered"))
        g.mouse.dblclick(*at("#p")); ok("double click selects a word",until(lambda:js("()=>String(getSelection()).trim()")in("some","words","to")),js("()=>String(getSelection())"))
        g.mouse.click(*at("#s")); g.wait_for_timeout(500); g.locator("#menu .mi",has_text="three").click(); ok("dropdown",until(lambda:js("()=>s.value")=="three"))
        g.mouse.move(*at("#p")); g.mouse.wheel(0,600); ok("scroll",until(lambda:js("()=>scrollY")>300)); js("()=>scrollTo(0,0)"); g.wait_for_timeout(300)
        g.mouse.click(*at("#l"),button="right"); g.wait_for_timeout(700); m=g.locator("#menu").inner_text(); ok("right-click menu","Open link in new tab" in m and "Copy link" in m and "own browser" in m,m); g.screenshot(path=sys.argv[3]+"/pc_menu.png"); g.keyboard.press("Escape"); g.evaluate("hideMenu()")
        g.mouse.click(*at("#l")); ok("link",until(lambda:I()["title"]=="Two")); g.wait_for_timeout(900); g.click("[data-nav=back]"); ok("Back",until(lambda:js("()=>document.title")=="Home")); g.wait_for_timeout(900); g.click("[data-nav=forward]"); ok("Forward",until(lambda:I()["title"]=="Two")); g.locator("#browserScreen").focus(); g.keyboard.press("Alt+ArrowLeft"); ok("Alt+Left",until(lambda:js("()=>document.title")=="Home")); g.wait_for_timeout(500)
        g.mouse.click(*at("#n")); ok("link that opens a new tab",until(lambda:len(I()["tabs"])==2 and I()["title"]=="New")); g.wait_for_timeout(900); ok("two tabs drawn",g.locator(".b-tab").count()==2); g.screenshot(path=sys.argv[3]+"/pc_tabs.png"); g.click("[data-nav=back]"); ok("Back from a new tab returns",until(lambda:len(I()["tabs"])==1 and js("()=>document.title")=="Home"))
        dead="http://127.0.0.1:45679/dead"; go(dead); ok("failed page keeps its real address",until(lambda:I()["url"]==dead) and until(lambda:addr()==dead),(I()["url"],addr())); g.wait_for_timeout(500); g.click("[data-nav=back]"); ok("Back from a failed page",until(lambda:js("()=>document.title")=="Home"))
        t=time.time(); go(U+"/slow"); g.wait_for_timeout(2600); st=g.evaluate("$('#addrForm [data-nav=stop]')!=null"); ok("Stop shows while loading",st); 
        if st: g.click("[data-nav=stop]"); g.wait_for_timeout(300)
        g.mouse.click(*at("#i")); ok("usable at once after Stop",time.time()-t<6 and js("()=>document.title")=="Home",time.time()-t)
        go(U+"/own"); until(lambda:I()["title"]=="Own"); g.wait_for_timeout(500); g.mouse.click(*at("h1"),button="right"); ok("a site's own menu wins",until(lambda:I()["title"]=="ownmenu") and g.locator("#menu:not(.hidden)").count()==0)
        BROWSER.user_input({"type":"size","width":480,"height":800}); g.wait_for_timeout(1300); g.mouse.click(*at("h1")); ok("refits after the phone used it",until(lambda:BROWSER.view["width"]==1024),BROWSER.view); g.wait_for_timeout(600)
        g.click("#widePane"); ok("bigger",until(lambda:g.locator("#browserScreen").bounding_box()["width"]>w0*1.5) and until(lambda:BROWSER.view["width"]>1100),BROWSER.view); g.wait_for_timeout(600); g.screenshot(path=sys.argv[3]+"/pc_wide.png"); g.click("#widePane"); ok("smaller again",until(lambda:g.locator(".center").is_visible()))
        g.click("#bOutside"); ok("own browser button",until(lambda:opened==[U+"/own"]),opened)
        r=BROWSER.navigate(U+"/"); ok("RioFlow's own tools: open",r["title"]=="Home" and any("two" in e for e in r["elements"])); n=[e for e in r["elements"] if '"two"' in e][0]; r=BROWSER.click(int(n[1:n.index("]")])); ok("RioFlow's own tools: click",r["title"]=="Two"); ok("RioFlow's own tools: back",BROWSER.navigate("back")["title"]=="Home"); r=BROWSER.type(int([e for e in BROWSER.snapshot()["elements"] if "text input" in e][0].split("]")[0][1:]),"abc"); ok("RioFlow's own tools: type",js("()=>i.value")=="abc")
        g.click("#closePane"); g.evaluate("offerPane('browser')"); ok("PC: stays closed after you close it",hidden())
    ok("no script errors",not errs,errs); print("FAILED" if bad else "PASS",part,bad); sys.stdout.flush(); os._exit(bad)
