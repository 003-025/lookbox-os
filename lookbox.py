# LOOKBOX OS - v6.7
# Voice notes play for everyone + live sound phone fix
import os, html, urllib.parse, re, json, time, threading, shutil, base64
import sqlite3, secrets, hashlib, hmac, socket, struct
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PORT=8000; FILES_DIR="files"; POCKET_DIR="pocket_files"; CHAT_DIR="chat_files"
os.makedirs(FILES_DIR,exist_ok=True); os.makedirs(POCKET_DIR,exist_ok=True); os.makedirs(CHAT_DIR,exist_ok=True)
LECTURER_PIN,STUDENT_PIN="1111","2222"
CHAT_FILE="chat.json"; POCKET_FILE="pockets.json"; NOTICE_FILE="notice.txt"
LIVE_FRAME={"data":"","time":0,"live":False}; LIVE_AUDIO={"seq":0,"clips":[]}; LIVE_LOCK=threading.Lock()
ONLINE={}
VIDEO=(".mp4",".webm",".mov",".mkv"); IMAGE=(".jpg",".jpeg",".png",".gif",".webp")
AUDIO=(".mp3",".wav",".ogg",".m4a",".webm"); DOC=(".pdf",".txt",".docx",".pptx",".html")

def load_json(path,default):
    if not os.path.exists(path): return default
    try:
        with open(path,encoding="utf-8") as f: return json.load(f)
    except: return default
def save_json(path,data):
    with open(path,"w",encoding="utf-8") as f: json.dump(data,f)
def load_chat(): return load_json(CHAT_FILE,[])
def save_chat(m): save_json(CHAT_FILE,m[-200:])
def load_pockets(): return load_json(POCKET_FILE,{})
def save_pockets(p): save_json(POCKET_FILE,p)
def get_notice():
    return open(NOTICE_FILE,encoding="utf-8").read() if os.path.exists(NOTICE_FILE) else "Welcome to LOOKBOX OS"
def safe_key(key): return re.sub(r'[^a-z0-9_-]','_',key)
def pocket_copy(key,src_path,filename):
    folder=os.path.join(POCKET_DIR,safe_key(key));os.makedirs(folder,exist_ok=True)
    stored=f"{int(time.time()*1000)}_{os.path.basename(filename)}"
    shutil.copyfile(src_path,os.path.join(folder,stored));return stored
def pocket_write(key,filename,content):
    folder=os.path.join(POCKET_DIR,safe_key(key));os.makedirs(folder,exist_ok=True)
    stored=f"{int(time.time()*1000)}_{os.path.basename(filename)}"
    open(os.path.join(folder,stored),"w",encoding="utf-8").write(content);return stored
def pocket_path(key,stored):
    return os.path.join(POCKET_DIR,safe_key(key),os.path.basename(stored))

DB_FILE="lookbox.sqlite3"; DB_LOCK=threading.RLock()
def db():
    c=sqlite3.connect(DB_FILE,timeout=20);c.row_factory=sqlite3.Row;return c
def init_db():
    with DB_LOCK,db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT,
          username TEXT UNIQUE NOT NULL,display_name TEXT NOT NULL,
          password_hash TEXT NOT NULL,salt TEXT NOT NULL,
          role TEXT NOT NULL DEFAULT 'member',active INTEGER NOT NULL DEFAULT 1,created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,
          user_id INTEGER NOT NULL,expires REAL NOT NULL);
        """);c.commit()
def hash_pw(pw,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt,hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),240000).hex()
def admin_exists():
    with DB_LOCK,db() as c:
        return c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone() is not None
def create_user(username,display,password,role="member"):
    username=re.sub(r"[^a-z0-9_.-]","",username.lower())[:24]
    display=re.sub(r"[^A-Za-z0-9 _.-]","",display).strip()[:30]
    if len(username)<3 or len(display)<2 or len(password)<8:
        raise ValueError("Username 3+ letters, name 2+, password 8+ characters.")
    salt,ph=hash_pw(password)
    with DB_LOCK,db() as c:
        c.execute("INSERT INTO users(username,display_name,password_hash,salt,role,created) VALUES(?,?,?,?,?,?)",
                  (username,display,ph,salt,role,time.time()));c.commit()
    return username
def login_user(username,password):
    with DB_LOCK,db() as c:
        u=c.execute("SELECT * FROM users WHERE username=? AND active=1",(username.lower(),)).fetchone()
        if not u or not hmac.compare_digest(hash_pw(password,u["salt"])[1],u["password_hash"]): return None
        token=secrets.token_urlsafe(36)
        c.execute("INSERT INTO sessions VALUES(?,?,?)",
                  (hashlib.sha256(token.encode()).hexdigest(),u["id"],time.time()+24*3600));c.commit()
        return token
def session_user(handler):
    cookie=SimpleCookie()
    try: cookie.load(handler.headers.get("Cookie",""))
    except: return None
    m=cookie.get("lookbox_session")
    if not m: return None
    th=hashlib.sha256(m.value.encode()).hexdigest()
    with DB_LOCK,db() as c:
        u=c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>? AND u.active=1",
                    (th,time.time())).fetchone()
        return dict(u) if u else None
def local_addresses():
    found=[]
    try:
        for item in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET):
            ip=item[4][0]
            if not ip.startswith("127.") and ip not in found: found.append(ip)
    except: pass
    return found or ["127.0.0.1"]
def discovery_beacon():
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
    while True:
        try: s.sendto(json.dumps({"service":"LOOKBOX_OS","port":PORT,"host":socket.gethostname()}).encode(),("255.255.255.255",37020))
        except: pass
        time.sleep(5)
def mdns_responder():
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.bind(("",5353))
        s.setsockopt(socket.IPPROTO_IP,socket.IP_ADD_MEMBERSHIP,
                     socket.inet_aton("224.0.0.251")+socket.inet_aton("0.0.0.0"))
    except Exception as e:
        print("lookbox.local unavailable:",e);return
    while True:
        try:
            data,addr=s.recvfrom(2048)
            if len(data)<12: continue
            labels=[];i=12
            while i<len(data) and data[i]:
                labels.append(data[i+1:i+1+data[i]].decode(errors="ignore"));i+=1+data[i]
            qname=".".join(labels).lower()
            if qname not in ("lookbox.local",socket.gethostname().lower()+".local"): continue
            qtype=struct.unpack(">H",data[i+1:i+3])[0]
            if qtype not in (1,255): continue
            question=data[12:i+5]
            for ip in local_addresses():
                answer=b"\xc0\x0c"+struct.pack(">HHIH",1,1,120,4)+socket.inet_aton(ip)
                resp=data[:2]+b"\x84\x00"+struct.pack(">HHHH",0,1,0,0)+question+answer
                s.sendto(resp,("224.0.0.251",5353));s.sendto(resp,addr)
        except: pass

STYLE="""
*{box-sizing:border-box}body{font-family:Arial;background:black;color:green;margin:0;padding:12px}
.wrap{max-width:1100px;margin:auto;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:start}
.wrap>*{min-width:0}
.wrap>h1,.wrap>.sub,.wrap>p,.wrap>.pocket,.wrap>h2,.wrap>form{grid-column:1/-1}
.wrap>.box#mainbox{grid-column:1/-1}
@media(max-width:700px){.wrap{grid-template-columns:1fr}}
h1{color:#0F766E;font-size:24px;margin:0}h2{font-size:16px;margin:0 0 10px}
.sub{opacity:.75;font-size:13px}.badge{background:#0F766E;color:#fff;padding:4px 10px;border-radius:20px;font-size:12px;font-weight:bold}
.box{background:#fff;border:2px solid #99D5CC;border-radius:16px;padding:12px;margin-bottom:0;overflow:visible}
.live{border-color:#FB7185}.pocket{border-color:#F97316;background:#FFF7ED}
.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
@media(min-width:700px){.grid{grid-template-columns:repeat(4,1fr)}}
.card{position:relative;background:#ECFDF5;border:1px solid #A7F3D0;border-radius:12px;padding:10px;word-break:break-word;font-size:13px}
.thumb,.icon{width:100%;height:80px;object-fit:cover;border-radius:8px;background:#CCFBF1;display:flex;align-items:center;justify-content:center;font-size:14px;font-weight:bold;color:#0F766E}
input,button,select{width:50%;padding:11px;border-radius:10px;border:1px solid #99D5CC;margin-top:8px;font-size:15px}
button{background:#F97316;color:#fff;border:0;font-weight:bold;cursor:pointer}
.neat{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.neat input{flex:1;min-width:160px;width:auto}
.neat button{width:130px;flex:none}
.btn{display:inline-block;padding:7px 10px;border-radius:8px;font-size:12px;font-weight:bold;text-decoration:none;margin:0;background:#0F766E;color:#fff}
.btn.orange{background:#F97316}.btn.red{background:#E11D48}.btn.grey{background:#475569}
video,.live-img{width:100%;max-width:480px;aspect-ratio:16/9;max-height:300px;object-fit:cover;display:block;margin:8px auto;border-radius:12px;background:#000}
.view-img{width:100%;max-height:calc(100vh - 90px);object-fit:contain;display:block;margin:auto;border-radius:12px}
audio{width:100%;margin-top:6px}
.big-video{width:100%;height:calc(100vh - 90px);max-height:none;max-width:none;aspect-ratio:auto}
.big-read{width:100%;height:calc(100vh - 90px);border:0;background:#fff;border-radius:12px}
.big-audio{width:100%;max-width:900px;height:60px;margin:30px auto;display:block}
.msg{background:#FFF7E8;padding:8px;border-radius:10px;margin-bottom:8px;font-size:14px;display:flex;justify-content:space-between;gap:8px;word-break:break-word}
.msg b{color:#0F766E}.time{opacity:.5;font-size:11px}
.folders{display:grid;grid-template-columns:repeat(2,1fr);gap:16px;margin:16px 0}
@media(min-width:700px){.folders{grid-template-columns:repeat(4,1fr)}}
.folder-wrap{position:relative}
.folder{position:relative;background:linear-gradient(#FDE68A,#F59E0B);border-radius:4px 10px 10px 10px;padding:22px 10px 14px;font-weight:bold;color:#78350F;box-shadow:0 3px 8px rgba(0,0,0,.18);word-break:break-word;min-height:78px;text-decoration:none;display:block}
.folder:before{content:"";position:absolute;top:-10px;left:0;width:46%;height:12px;background:#FCD34D;border-radius:8px 12px 0 0}
.folder small{display:block;font-weight:normal;opacity:.75;margin-top:4px}
.notes summary::-webkit-details-marker{display:none}
.menu{position:absolute;top:6px;right:6px;z-index:20}
.menu summary{list-style:none;cursor:pointer;background:#fff;color:#173F35;width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:bold;box-shadow:0 2px 6px rgba(0,0,0,.25)}
.menu summary::-webkit-details-marker{display:none}
.menu-items{position:absolute;right:0;top:36px;background:#fff;border:1px solid #99D5CC;border-radius:12px;padding:8px;min-width:180px;box-shadow:0 8px 24px rgba(0,0,0,.25);display:flex;flex-direction:column;gap:8px}
.menu-items a{text-align:left}
.toolbar{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.toolbar button,.toolbar select,.toolbar input{width:auto;margin:0;padding:7px 10px;font-size:13px;background:#0F766E}
.toolbar input[type=color]{width:44px;padding:2px;height:34px}
#editor{min-height:220px;background:#fff;border:2px solid #99D5CC;border-radius:12px;padding:14px;color:#173F35;outline:none;line-height:1.5}
#editor:focus{border-color:#F97316}
"""

def page(body):
    scroll_script="""
    <script>
    if('scrollRestoration' in history) history.scrollRestoration='manual';
    let savedScroll=sessionStorage.getItem('lookbox_scroll');
    if(savedScroll!==null){
      sessionStorage.removeItem('lookbox_scroll');
      requestAnimationFrame(()=>window.scrollTo(0,parseInt(savedScroll)));
      setTimeout(()=>window.scrollTo(0,parseInt(savedScroll)),80);
    }
    function saveScroll(){sessionStorage.setItem('lookbox_scroll',window.scrollY)}
    document.addEventListener('click',e=>{
      let a=e.target.closest('a');
      if(!a) return;
      let href=a.getAttribute('href')||'';
      if(href.includes('#')||href.includes('cat=')||href.includes('folder=')) return;
      if(href.startsWith('/')) saveScroll();
    });
    document.addEventListener('submit',e=>{
      let action=e.target.getAttribute('action')||'';
      if(action.includes('/login')||action.includes('/register')||action.includes('/setup')) return;
      saveScroll();
    });
    </script>"""
    return f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LOOKBOX OS</title><style>{STYLE}</style></head><body><div class="wrap">{body}</div>{scroll_script}</body></html>'
def page_full(body):
    return f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LOOKBOX OS</title><style>{STYLE}body{{padding:0}}.full{{width:100vw;min-height:100vh;padding:10px}}.full h3{{color:#fff}}</style></head><body><div class="full">{body}</div></body></html>'

class H(SimpleHTTPRequestHandler):
    def log_message(self,*a):
        if any(x in str(a) for x in ("/chat_data","/live_frame","/push_frame","/live_audio","/push_audio")): return
        super().log_message(*a)
    def html_out(self,t,code=200):
        d=t.encode("utf-8");self.send_response(code);self.send_header("Content-type","text/html; charset=utf-8");self.send_header("Content-Length",str(len(d)));self.end_headers();self.wfile.write(d)
    def json_out(self,o):
        d=json.dumps(o).encode();self.send_response(200);self.send_header("Content-type","application/json");self.send_header("Content-Length",str(len(d)));self.end_headers();self.wfile.write(d)
    def redir(self,pin,name): self.send_response(303);self.send_header("Location","/");self.end_headers()
    def serve_file(self,fpath,download_name,attachment=False,mime=None):
        if not os.path.exists(fpath): return self.html_out("Not found",404)
        size=os.path.getsize(fpath);start=0;rng=self.headers.get("Range");low=download_name.lower()
        if rng and low.endswith(VIDEO+AUDIO):
            try: start=int(rng.replace("bytes=","").split("-")[0] or 0)
            except: start=0
            self.send_response(206);self.send_header("Content-Range",f"bytes {start}-{size-1}/{size}")
        else: self.send_response(200)
        types={".pdf":"application/pdf",".mp4":"video/mp4",".webm":"video/webm",".mp3":"audio/mpeg",".wav":"audio/wav",".ogg":"audio/ogg",".m4a":"audio/mp4",".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg",".gif":"image/gif",".webp":"image/webp",".html":"text/html; charset=utf-8",".txt":"text/plain; charset=utf-8"}
        self.send_header("Content-type",mime or types.get(os.path.splitext(low)[1],"application/octet-stream"))
        self.send_header("Accept-Ranges","bytes");self.send_header("Content-Length",str(size-start))
        self.send_header("Content-Disposition",f'{"attachment" if attachment else "inline"}; filename="{os.path.basename(download_name)}"')
        self.end_headers()
        with open(fpath,"rb") as fh: fh.seek(start);self.wfile.write(fh.read())

    def do_GET(self):
        u=urllib.parse.urlparse(self.path);qs=urllib.parse.parse_qs(u.query)
        search=qs.get("q",[""])[0].lower()
        if u.path=="/discover":
            links="".join(f'<p><a class="btn" href="http://{ip}:{PORT}">http://{ip}:{PORT}</a></p>' for ip in local_addresses())
            return self.html_out(page(f'<div class="box" style="grid-column:1/-1"><h2>CONNECT TO LOOKBOX</h2><p>Join the LOOKBOX hotspot / same Wi-Fi, then try:</p><p><a class="btn orange" href="http://lookbox.local:{PORT}">http://lookbox.local:{PORT}</a></p>{links}<p>Host laptop for camera/mic: http://127.0.0.1:{PORT}</p></div>'))
        if u.path=="/logout":
            self.send_response(303);self.send_header("Location","/")
            self.send_header("Set-Cookie","lookbox_session=; Path=/; Max-Age=0");self.end_headers();return
        user=session_user(self)
        if not user:
            if not admin_exists():
                return self.html_out(page('<div class="box" style="grid-column:1/-1"><h2>First-time setup: create Admin</h2><form method="POST" action="/setup"><input name="display" placeholder="Your name" required><input name="username" placeholder="Username e.g clement" required><input type="password" name="password" placeholder="Password, 8+ characters" required><button>Create Admin Account</button></form></div>'))
            return self.html_out(page('<div class="box"><h2>Sign in</h2><form method="POST" action="/login"><input name="username" placeholder="Username" required><input type="password" name="password" placeholder="Password" required><button>Sign in</button></form></div><div class="box"><h2>Join LOOKBOX</h2><form method="POST" action="/register"><input name="display" placeholder="Your name" required><input name="username" placeholder="Choose username" required><input type="password" name="password" placeholder="Password, 8+ characters" required><button>Register</button></form></div>'))
        name=user["display_name"];key=user["username"];is_admin=(user["role"]=="admin")
        pin=LECTURER_PIN if is_admin else STUDENT_PIN
        ONLINE[key]=("ADMIN" if is_admin else "MEMBER",time.time(),name)
        if u.path.startswith("/chat_data"):
            return self.json_out([{"name":html.escape(m.get("name","")),"text":html.escape(m.get("text","")),"time":html.escape(m.get("time","")),"audio":("/chat_file/"+urllib.parse.quote(m["audio"])) if m.get("audio") else ""} for m in load_chat()])
        if u.path.startswith("/chat_file/"):
            fname=urllib.parse.unquote(u.path[11:].split("?")[0])
            mime={".webm":"audio/webm",".m4a":"audio/mp4",".mp3":"audio/mpeg",".ogg":"audio/ogg",".wav":"audio/wav"}.get(os.path.splitext(fname.lower())[1],"audio/webm")
            return self.serve_file(os.path.join(CHAT_DIR,os.path.basename(fname)),fname,False,mime)
        if u.path.startswith("/live_audio"):
            try: since=int(qs.get("since",["0"])[0] or 0)
            except: since=0
            with LIVE_LOCK:
                clips=[c for c in LIVE_AUDIO["clips"] if c["seq"]>since]
                return self.json_out({"live":LIVE_FRAME["live"] and time.time()-LIVE_FRAME["time"]<10,"seq":LIVE_AUDIO["seq"],"clips":clips})
        if u.path.startswith("/live_frame"):
            with LIVE_LOCK:
                live=LIVE_FRAME["live"] and time.time()-LIVE_FRAME["time"]<10
                return self.json_out({"live":live,"image":LIVE_FRAME["data"] if live else ""})
        if u.path.startswith("/stop_live"):
            if is_admin:
                with LIVE_LOCK: LIVE_FRAME.update(live=False,data="");LIVE_AUDIO["clips"]=[]
            return self.redir(pin,name)
        if u.path.startswith("/delete_msg/"):
            try:
                i=int(u.path[12:].split("?")[0]);m=load_chat()
                if 0<=i<len(m) and (is_admin or m[i].get("name","").lower() in (key,name.lower())):
                    if m[i].get("audio"):
                        try: os.remove(os.path.join(CHAT_DIR,os.path.basename(m[i]["audio"])))
                        except: pass
                    m.pop(i);save_chat(m)
            except: pass
            return self.redir(pin,name)
        if u.path.startswith("/save_pocket/"):
            fname=urllib.parse.unquote(u.path[13:].split("?")[0]);src=os.path.join(FILES_DIR,os.path.basename(fname))
            p=load_pockets();mine=p.setdefault(key,{"folders":[],"items":[]})
            if os.path.exists(src) and not any(i["file"]==fname and i.get("folder","")=="" for i in mine["items"]):
                mine["items"].append({"file":fname,"folder":"","stored":pocket_copy(key,src,fname)});save_pockets(p)
            return self.redir(pin,name)
        if u.path.startswith("/copy_pocket/"):
            stored=urllib.parse.unquote(u.path[13:].split("?")[0]);folder=qs.get("folder",[""])[0]
            p=load_pockets();mine=p.get(key,{"folders":[],"items":[]})
            item=next((i for i in mine["items"] if i.get("stored")==stored),None)
            if item and not any(i["file"]==item["file"] and i.get("folder","")==folder for i in mine["items"]):
                src=pocket_path(key,stored)
                if os.path.exists(src):
                    mine["items"].append({"file":item["file"],"folder":folder,"stored":pocket_copy(key,src,item["file"])});p[key]=mine;save_pockets(p)
            return self.redir(pin,name)
        if u.path.startswith("/remove_pocket/"):
            stored=urllib.parse.unquote(u.path[15:].split("?")[0])
            p=load_pockets();mine=p.get(key,{"folders":[],"items":[]})
            mine["items"]=[i for i in mine["items"] if i.get("stored")!=stored];p[key]=mine;save_pockets(p)
            try: os.remove(pocket_path(key,stored))
            except: pass
            return self.redir(pin,name)
        if u.path.startswith("/delete_folder"):
            folder=qs.get("folder",[""])[0];p=load_pockets();mine=p.get(key,{"folders":[],"items":[]})
            mine["folders"]=[f for f in mine.get("folders",[]) if f!=folder]
            for i in mine["items"]:
                if i.get("folder")==folder: i["folder"]=""
            p[key]=mine;save_pockets(p);return self.redir(pin,name)
        if u.path.startswith("/delete/"):
            fname=urllib.parse.unquote(u.path[8:].split("?")[0])
            try: os.remove(os.path.join(FILES_DIR,os.path.basename(fname)))
            except: pass
            return self.redir(pin,name)
        if u.path.startswith(("/pocket_view/","/pocket_file/","/pocket_download/")):
            prefix="/pocket_view/" if u.path.startswith("/pocket_view/") else "/pocket_download/" if u.path.startswith("/pocket_download/") else "/pocket_file/"
            stored=urllib.parse.unquote(u.path[len(prefix):].split("?")[0]);orig=qs.get("orig",["file"])[0]
            safe=urllib.parse.quote(stored);low=orig.lower()
            if prefix=="/pocket_view/":
                src=f"/pocket_file/{safe}?orig={urllib.parse.quote(orig)}"
                if low.endswith(VIDEO): c=f'<video class="big-video" controls playsinline src="{src}"></video>'
                elif low.endswith(IMAGE): c=f'<img class="view-img" src="{src}">'
                elif low.endswith(AUDIO): c=f'<audio class="big-audio" controls src="{src}"></audio>'
                else: c=f'<iframe class="big-read" src="{src}"></iframe>'
                return self.html_out(page_full(f'<a class="btn" href="/">Back</a><h3>{html.escape(orig)}</h3>{c}'))
            return self.serve_file(pocket_path(key,stored),orig,prefix=="/pocket_download/")
        if u.path.startswith(("/view/","/download/","/files/")):
            prefix="/view/" if u.path.startswith("/view/") else "/download/" if u.path.startswith("/download/") else "/files/"
            fname=urllib.parse.unquote(u.path[len(prefix):].split("?")[0]);safe=urllib.parse.quote(fname);low=fname.lower()
            if prefix=="/view/":
                if low.endswith(VIDEO): c=f'<video class="big-video" controls playsinline src="/files/{safe}"></video>'
                elif low.endswith(IMAGE): c=f'<img class="view-img" src="/files/{safe}">'
                elif low.endswith(AUDIO): c=f'<audio class="big-audio" controls src="/files/{safe}"></audio>'
                else: c=f'<iframe class="big-read" src="/files/{safe}"></iframe>'
                return self.html_out(page_full(f'<a class="btn" href="/">Back</a><h3>{html.escape(fname)}</h3>{c}'))
            return self.serve_file(os.path.join(FILES_DIR,os.path.basename(fname)),fname,prefix=="/download/")
        if u.path in ("/",""):
            files=sorted(f for f in os.listdir(FILES_DIR) if search in f.lower())
            my_folders=load_pockets().get(key,{}).get("folders",[])
            def menu(links): return f'<details class="menu"><summary>&#8942;</summary><div class="menu-items">{links}</div></details>'
            def card(f,item=None):
                low=f.lower()
                if item:
                    stored=item.get("stored","");safe=urllib.parse.quote(stored);orig=urllib.parse.quote(f)
                    src=f"/pocket_file/{safe}?orig={orig}";view=f"/pocket_view/{safe}?orig={orig}";download=f"/pocket_download/{safe}?orig={orig}"
                else:
                    safe=urllib.parse.quote(f);src=f"/files/{safe}";view=f"/view/{safe}";download=f"/download/{safe}"
                if low.endswith(IMAGE): top=f'<img class="thumb" src="{src}">';label="VIEW"
                elif low.endswith(VIDEO): top='<div class="icon">VIDEO</div>';label="WATCH"
                elif low.endswith(AUDIO): top=f'<div class="icon">MUSIC</div><audio controls preload="metadata" src="{src}"></audio>';label="OPEN"
                else: top='<div class="icon">FILE</div>';label="READ"
                links=f'<a class="btn" href="{view}">{label}</a><a class="btn grey" href="{download}">Download</a>'
                if item:
                    links+=f'<a class="btn red" href="/remove_pocket/{safe}">DELETE</a>'
                    for fo in my_folders:
                        if fo!=item.get("folder",""): links+=f'<a class="btn orange" href="/copy_pocket/{safe}?folder={urllib.parse.quote(fo)}">Copy to {html.escape(fo)}</a>'
                    if item.get("folder",""): links+=f'<a class="btn orange" href="/copy_pocket/{safe}?folder=">Copy to Pocket</a>'
                else:
                    links+=f'<a class="btn orange" href="/save_pocket/{safe}">Save to Pocket</a>'
                    links+=f'<a class="btn red" href="/delete/{safe}">DELETE</a>'
                return f'<div class="card">{menu(links)}{top}<b>{html.escape(f)}</b></div>'
            cats=[("VIDEOS",[f for f in files if f.lower().endswith(VIDEO)]),("MUSIC",[f for f in files if f.lower().endswith(AUDIO)]),("PHOTOS",[f for f in files if f.lower().endswith(IMAGE)]),("DOCUMENTS",[f for f in files if f.lower().endswith(DOC)])]
            grouped=sum([c[1] for c in cats],[]);cats.append(("OTHER",[f for f in files if f not in grouped]))
            current_cat=qs.get("cat",[""])[0].upper()
            if search:
                main_html='<div class="grid">'+"".join(card(f) for f in files)+'</div>' if files else "<p>No file found.</p>"
            elif current_cat:
                chosen=next((items for title,items in cats if title==current_cat),[])
                main_html=f'<p><a class="btn grey" href="/#mainbox">Back to Main Box folders</a></p><h3>{html.escape(current_cat)} ({len(chosen)})</h3>'
                main_html+=('<div class="grid">'+"".join(card(f) for f in chosen)+'</div>') if chosen else "<p>This folder is empty. Upload a file and it will come here automatically.</p>"
            else:
                main_html='<div class="folders">'+"".join(f'<div class="folder-wrap">{menu(f"<a class=btn href=/?cat={t}#mainbox>Open folder</a>")}<a class="folder" href="/?cat={t}#mainbox">{t}<small>{len(items)} files - Tap to open</small></a></div>' for t,items in cats)+'</div>'
            pockets=load_pockets();mine=pockets.get(key,{"folders":[],"items":[]})
            changed=False
            for i in mine.get("items",[]):
                if not i.get("stored"):
                    src=os.path.join(FILES_DIR,os.path.basename(i["file"]))
                    if os.path.exists(src): i["stored"]=pocket_copy(key,src,i["file"]);changed=True
            if changed: pockets[key]=mine;save_pockets(pockets)
            all_pocket=[i for i in mine.get("items",[]) if i.get("stored") and os.path.exists(pocket_path(key,i["stored"]))]
            current_folder=qs.get("folder",[""])[0]
            if current_folder:
                folders_html=f'<p><a class="btn grey" href="/#pocket">Back to My Pocket</a></p><h3>Folder: {html.escape(current_folder)}</h3>'
                pocket_items=[i for i in all_pocket if i.get("folder","")==current_folder]
            else:
                def folder_tile(f):
                    links=f'<a class="btn" href="/?folder={urllib.parse.quote(f)}#pocket">Open folder</a><a class="btn red" href="/delete_folder?folder={urllib.parse.quote(f)}">Delete folder</a>'
                    return f'<div class="folder-wrap">{menu(links)}<a class="folder" href="/?folder={urllib.parse.quote(f)}#pocket">{html.escape(f)}<small>{sum(1 for i in all_pocket if i.get("folder","")==f)} files - Tap to open</small></a></div>'
                folders_html='<div class="folders">'+"".join(folder_tile(f) for f in mine.get("folders",[]))+'</div>' if mine.get("folders") else ""
                pocket_items=[i for i in all_pocket if i.get("folder","")==""]
            pocket_html=folders_html+('<div class="grid">'+"".join(card(i["file"],i) for i in pocket_items)+'</div>' if pocket_items else "<p>Nothing here yet. Tap Save to Pocket on any file.</p>")
            now=time.time();online=[v for v in ONLINE.values() if now-v[1]<15]
            online_html="".join(f'<div>Online: {html.escape(n)} <span class="badge">{r}</span></div>' for r,t,n in online) or "Only you"
            msgs=load_chat();start=max(0,len(msgs)-30)
            def msg_html(i,m):
                audio=f'<br><audio controls preload="metadata" src="/chat_file/{urllib.parse.quote(m["audio"])}"></audio>' if m.get("audio") else ''
                delete=f'<a href="/delete_msg/{start+i}">Delete</a>' if is_admin or m.get("name","").lower() in (key,name.lower()) else ''
                return f'<div class="msg"><div><b>{html.escape(m.get("name",""))}</b> <span class="time">{html.escape(m.get("time",""))}</span><br>{html.escape(m.get("text",""))}{audio}</div>{delete}</div>'
            chat_html="".join(msg_html(i,m) for i,m in enumerate(msgs[start:])) or "<p>No messages yet.</p>"
            folder_options='<option value="">My Pocket</option>'+"".join(f'<option value="{html.escape(f)}">{html.escape(f)}</option>' for f in my_folders)
            if is_admin:
                live='''<div class="box live" id="live"><h2>LIVE CAM - Host</h2>
                <video id="liveVideo" autoplay playsinline muted style="display:none"></video>
                <canvas id="liveCanvas" style="display:none"></canvas>
                <button id="goLiveBtn" style="background:#E11D48">GO LIVE WITH SOUND</button>
                <button id="stopLiveBtn" style="display:none;background:#475569">STOP LIVE</button>
                <p id="liveStatus">OFFLINE</p></div>
                <script>
                let liveStream=null,liveTimer=null,frameCount=0,audioOn=false;
                const liveVideoEl=document.getElementById('liveVideo');
                const goBtn=document.getElementById('goLiveBtn');
                const stopBtn=document.getElementById('stopLiveBtn');
                const liveStatusEl=document.getElementById('liveStatus');
                function bestAudioMime(){
                  let types=['audio/mp4','audio/aac','audio/ogg;codecs=opus','audio/webm;codecs=opus','audio/webm'];
                  for(let t of types){if(window.MediaRecorder&&MediaRecorder.isTypeSupported(t))return t}
                  return '';
                }
                if(!window.isSecureContext){
                  liveStatusEl.innerHTML='Camera/mic blocked on this address.<br>On laptop open <b>http://127.0.0.1:8000</b> to GO LIVE.<br>Phone keeps using lookbox.local / IP.';
                  goBtn.disabled=true;goBtn.style.opacity='0.5';
                }
                function recordAudioClip(){
                  if(!liveStream||!audioOn) return;
                  try{
                    let audioStream=new MediaStream(liveStream.getAudioTracks());
                    let mime=bestAudioMime();
                    let rec=mime?new MediaRecorder(audioStream,{mimeType:mime}):new MediaRecorder(audioStream);
                    let chunks=[];
                    rec.ondataavailable=e=>chunks.push(e.data);
                    rec.onstop=()=>{
                      let blob=new Blob(chunks,{type:rec.mimeType||mime||'audio/webm'});
                      let reader=new FileReader();
                      reader.onload=async()=>{
                        try{await fetch('/push_audio',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({audio:reader.result})})}catch(e){}
                        recordAudioClip();
                      };
                      reader.readAsDataURL(blob);
                    };
                    rec.start();
                    setTimeout(()=>{if(rec.state=='recording')rec.stop()},2000);
                  }catch(e){liveStatusEl.innerText='Live picture on, sound error: '+e.name}
                }
                goBtn.onclick=async()=>{
                  try{
                    liveStream=await navigator.mediaDevices.getUserMedia({video:true,audio:true});
                    audioOn=liveStream.getAudioTracks().length>0;
                    liveVideoEl.srcObject=liveStream;
                    await liveVideoEl.play();
                    liveVideoEl.style.display='block';
                    goBtn.style.display='none';stopBtn.style.display='block';
                    liveStatusEl.innerText='LIVE with sound ('+(bestAudioMime()||'default')+') - starting...';
                    recordAudioClip();
                    let canvas=document.getElementById('liveCanvas');
                    let ctx=canvas.getContext('2d');
                    async function sendFrame(){
                      if(!liveStream||liveVideoEl.readyState<2) return;
                      canvas.width=480;canvas.height=270;
                      ctx.drawImage(liveVideoEl,0,0,480,270);
                      try{
                        let r=await fetch('/push_frame',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({image:canvas.toDataURL('image/jpeg',0.5)})});
                        if(!r.ok) throw new Error(r.status);
                        frameCount++;
                        liveStatusEl.innerText='LIVE with sound - frames sent: '+frameCount;
                      }catch(e){
                        liveStatusEl.innerText='LIVE camera on, but frame failed: '+e.message;
                      }
                    }
                    sendFrame();
                    liveTimer=setInterval(sendFrame,300);
                  }catch(e){
                    liveStatusEl.innerText='Camera/mic not allowed: '+e.name+' - allow both, use 127.0.0.1 on laptop';
                    alert('Allow camera and microphone. On laptop use http://127.0.0.1:8000');
                  }
                };
                stopBtn.onclick=()=>{
                  clearInterval(liveTimer);audioOn=false;
                  if(liveStream)liveStream.getTracks().forEach(t=>t.stop());
                  liveStream=null;liveVideoEl.style.display='none';
                  goBtn.style.display='block';stopBtn.style.display='none';
                  liveStatusEl.innerText='OFFLINE';
                  fetch('/stop_live');
                };
                </script>'''
                notice_form='<form method="POST" action="/notice"><input name="notice" placeholder="Change notice board..."><button>Post Notice</button></form>'
            else:
                live='''<div class="box live" id="live"><h2>LIVE - Host</h2>
                <img id="liveImg" class="live-img" style="display:none">
                <p id="liveMsg">Host is not live now.</p>
                <button id="liveSoundBtn" style="background:#0F766E">Tap for Live Sound</button>
                <p id="liveSoundStatus" style="font-size:13px;color:#173F35"></p></div>
                <script>
                let soundOn=false,lastAudioSeq=null,audioQueue=[],playingAudio=false,playedClips=0;
                document.getElementById('liveSoundBtn').onclick=function(){
                  soundOn=!soundOn;
                  this.innerText=soundOn?'Live Sound ON - tap to mute':'Tap for Live Sound';
                  document.getElementById('liveSoundStatus').innerText=soundOn?'Waiting for host sound...':'Sound off';
                  lastAudioSeq=null;audioQueue=[];
                  try{let ctx=new (window.AudioContext||window.webkitAudioContext)();ctx.resume()}catch(e){}
                };
                function playNextAudio(){
                  if(playingAudio||!audioQueue.length) return;
                  playingAudio=true;
                  let a=new Audio(audioQueue.shift());
                  a.onended=()=>{playingAudio=false;playedClips++;document.getElementById('liveSoundStatus').innerText='Live sound playing, clips: '+playedClips;playNextAudio()};
                  a.onerror=()=>{playingAudio=false;document.getElementById('liveSoundStatus').innerText='Phone cannot play this sound format. Tell host.';playNextAudio()};
                  a.play().then(()=>{document.getElementById('liveSoundStatus').innerText='Live sound playing...'}).catch(e=>{playingAudio=false;document.getElementById('liveSoundStatus').innerText='Tap Live Sound again: '+e.name});
                }
                async function checkLive(){
                  try{
                    let d=await(await fetch('/live_frame?t='+Date.now(),{cache:'no-store'})).json();
                    let img=document.getElementById('liveImg');
                    let msg=document.getElementById('liveMsg');
                    if(d.live&&d.image){
                      img.src=d.image;img.style.display='block';msg.innerText='LIVE NOW';
                    }else{
                      img.style.display='none';msg.innerText='Host is not live now.';
                    }
                  }catch(e){
                    document.getElementById('liveMsg').innerText='Checking live... connection problem';
                  }
                }
                async function checkLiveAudio(){
                  if(!soundOn) return;
                  try{
                    let since=lastAudioSeq===null?0:lastAudioSeq;
                    let d=await(await fetch('/live_audio?since='+since+'&t='+Date.now(),{cache:'no-store'})).json();
                    if(lastAudioSeq===null){lastAudioSeq=d.seq;return}
                    d.clips.forEach(c=>{audioQueue.push(c.audio);lastAudioSeq=c.seq});
                    if(audioQueue.length>3)audioQueue=audioQueue.slice(-3);
                    playNextAudio();
                  }catch(e){}
                }
                checkLive();setInterval(checkLive,500);
                setInterval(checkLiveAudio,700);
                </script>'''
                notice_form=""
            notes=f"""
            <div class="box notes" id="notes"><details>
            <summary class="folder" style="cursor:pointer;list-style:none">NOTES<small>Tap to open writing area</small></summary>
            <h2 style="margin-top:16px">NOTES - Write and Save</h2>
            <form method="POST" action="/save_note" onsubmit="noteContent.value=editor.innerHTML">
              <div class="neat"><input name="title" placeholder="Note title e.g Biology Notes" required>
              <select name="folder" style="width:170px;flex:none">{folder_options}</select></div>
              <div class="toolbar">
                <button type="button" onclick="cmd('bold')"><b>B</b></button>
                <button type="button" onclick="cmd('italic')"><i>I</i></button>
                <button type="button" onclick="cmd('underline')"><u>U</u></button>
                <button type="button" onclick="cmd('strikeThrough')">S</button>
                <button type="button" onclick="cmd('insertUnorderedList')">List</button>
                <button type="button" onclick="cmd('insertOrderedList')">1. List</button>
                <button type="button" onclick="cmd('justifyLeft')">Left</button>
                <button type="button" onclick="cmd('justifyCenter')">Center</button>
                <button type="button" onclick="cmd('justifyRight')">Right</button>
                <button type="button" onclick="cmd('formatBlock','H1')">Big Title</button>
                <button type="button" onclick="cmd('formatBlock','H3')">Small Title</button>
                <button type="button" onclick="cmd('formatBlock','P')">Normal</button>
                <select onchange="cmd('fontSize',this.value)"><option value="3">Size</option><option value="2">Small</option><option value="4">Medium</option><option value="6">Large</option><option value="7">Very Large</option></select>
                <input type="color" onchange="cmd('foreColor',this.value)" title="Text colour">
                <input type="color" onchange="cmd('hiliteColor',this.value)" title="Highlight">
                <button type="button" onclick="cmd('undo')">Undo</button>
                <button type="button" onclick="cmd('redo')">Redo</button>
                <button type="button" onclick="cmd('removeFormat')">Clear style</button>
              </div>
              <div id="editor" contenteditable="true">Write your notes here...</div>
              <input type="hidden" name="content" id="noteContent">
              <div class="neat"><input name="share_to" placeholder="Share to username, optional">
              <label style="color:#173F35"><input type="checkbox" name="share_all" value="1" style="width:auto"> Share to everyone</label>
              <button>Save Note</button></div>
            </form>
            <script>function cmd(c,v){{document.execCommand(c,false,v||null);editor.focus()}}</script>
            </details></div>"""
            body=f"""
            <h1>LOOKBOX OS</h1><p class="sub">Welcome, <b>{html.escape(name)}</b> | <span id="clock"></span></p>
            <p>Role: <span class="badge">{'ADMIN' if is_admin else 'MEMBER'}</span> <a class="btn grey" href="/discover">Connect devices</a> <a class="btn red" href="/logout">Sign out</a></p>
            <div class="box" style="grid-column:1/-1"><h2>MY BACKGROUND IMAGE</h2>
              <div class="neat"><input type="file" id="bgImage" accept="image/*">
              <button type="button" onclick="resetBg()" style="width:130px">Remove Image</button></div>
              <p style="color:#173F35;font-size:13px">Only on this device. Other people keep their own background.</p></div>
            <div class="box"><h2>NOTICE BOARD</h2><p>{html.escape(get_notice())}</p>{notice_form}</div>
            <div class="box" id="people"><h2>PEOPLE ONLINE ({len(online)})</h2>{online_html}</div>
            {live}
            <div class="box" id="chat"><h2>CHAT</h2><div id="msgs" style="max-height:260px;overflow-y:auto">{chat_html}</div>
              <form method="POST" action="/send"><input name="text" placeholder="Write to everyone..." required><button>Send</button></form>
              <div class="neat"><button type="button" id="voiceBtn" style="background:#0F766E">🎤 Voice Note</button>
              <input type="file" id="voiceFile" accept="audio/*"></div>
              <p id="voiceStatus" style="font-size:13px;color:#173F35"></p></div>
            <div class="box pocket" id="pocket"><h2>MY POCKET - Private ({len(all_pocket)})</h2>{pocket_html}
              <form method="POST" action="/create_folder" class="neat"><input name="folder" placeholder="New folder name e.g School" required><button>Create Folder</button></form></div>
            {notes}
            <div class="box"><h2>ADD FILE TO LOOKBOX - Everyone Can</h2>
              <form method="POST" action="/upload" enctype="multipart/form-data" class="neat"><input type="file" name="file" multiple required><button>Upload</button></form></div>
            <div class="box"><h2>SEARCH</h2><form class="neat"><input name="q" placeholder="Search files..." value="{html.escape(search)}"><button>Search</button></form></div>
            <div class="box" id="mainbox"><h2>MAIN BOX FOLDERS ({len(files)} files)</h2>{main_html}</div>
            <script>
            setInterval(()=>clock.innerText=new Date().toLocaleTimeString(),1000);
            let myName="{html.escape(name.lower())}",myUser="{html.escape(key)}",isAdmin={"true" if is_admin else "false"};
            let bgKey='lookbox_bg_image_'+myUser;
            function applyBg(img){{document.body.style.backgroundImage='url('+img+')';document.body.style.backgroundSize='cover';document.body.style.backgroundPosition='center';document.body.style.backgroundAttachment='fixed';document.body.style.backgroundRepeat='no-repeat'}}
            let savedBg=localStorage.getItem(bgKey);
            if(savedBg)applyBg(savedBg);
            bgImage.addEventListener('change',()=>{{
              let file=bgImage.files[0];if(!file)return;
              let reader=new FileReader();
              reader.onload=()=>{{
                let img=new Image();
                img.onload=()=>{{
                  let canvas=document.createElement('canvas');
                  let scale=Math.min(1,1600/img.width);
                  canvas.width=img.width*scale;canvas.height=img.height*scale;
                  canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);
                  let small=canvas.toDataURL('image/jpeg',0.82);
                  try{{localStorage.setItem(bgKey,small)}}catch(e){{alert('Image too big to save, but it will show now')}}
                  applyBg(small);
                }};
                img.src=reader.result;
              }};
              reader.readAsDataURL(file);
            }});
            function resetBg(){{localStorage.removeItem(bgKey);document.body.style.backgroundImage='none';document.body.style.background='rgb(50, 18, 18)';bgImage.value=''}}
            window.lastChatCount=0;window.lastChatHTML='';
            let chatDownBtn=document.createElement('button');
            chatDownBtn.id='chatDownBtn';
            chatDownBtn.innerText='↓ New messages';
            chatDownBtn.style.cssText='position:fixed;right:14px;bottom:14px;width:auto;z-index:99;display:none;box-shadow:0 4px 14px rgba(0,0,0,.35)';
            document.body.appendChild(chatDownBtn);
            chatDownBtn.onclick=()=>{{msgs.scrollIntoView({{behavior:'smooth',block:'center'}});msgs.scrollTop=msgs.scrollHeight;chatDownBtn.style.display='none'}};
            msgs.addEventListener('scroll',()=>{{if(msgs.scrollHeight-msgs.scrollTop-msgs.clientHeight<120)chatDownBtn.style.display='none'}});
            msgs.scrollTop=msgs.scrollHeight;
            setInterval(async()=>{{try{{
              let playing=[...msgs.querySelectorAll('audio')].some(a=>!a.paused&&!a.ended);
              if(playing)return;
              let d=await(await fetch('/chat_data')).json(),h='';
              d.forEach((m,i)=>{{let del=(isAdmin||m.name.toLowerCase()==myName)?' <a href="/delete_msg/'+i+'">Delete</a>':'';let audio=m.audio?'<br><audio controls preload="metadata" src="'+m.audio+'"></audio>':'';h+='<div class="msg"><div><b>'+m.name+'</b> <span class="time">'+m.time+'</span><br>'+m.text+audio+'</div>'+del+'</div>'}});
              if(h&&h!==window.lastChatHTML){{
                let nearBottom=msgs.scrollHeight-msgs.scrollTop-msgs.clientHeight<120;
                let isNew=d.length>window.lastChatCount;
                window.lastChatCount=d.length;window.lastChatHTML=h;msgs.innerHTML=h;
                if(nearBottom||!isNew){{msgs.scrollTop=msgs.scrollHeight;chatDownBtn.style.display='none'}}else{{chatDownBtn.style.display='block'}}
              }}
            }}catch(e){{}}}},2000);
            document.addEventListener('click',e=>{{document.querySelectorAll('details.menu[open]').forEach(d=>{{if(!d.contains(e.target))d.removeAttribute('open')}})}});
            function bestVoiceMime(){{
              let types=['audio/mp4','audio/aac','audio/ogg;codecs=opus','audio/webm;codecs=opus','audio/webm'];
              for(let t of types){{if(window.MediaRecorder&&MediaRecorder.isTypeSupported(t))return t}}
              return '';
            }}
            let voiceRecorder=null,voiceChunks=[];
            voiceBtn.onclick=async()=>{{
              if(voiceRecorder&&voiceRecorder.state=='recording'){{voiceRecorder.stop();return}}
              if(!window.isSecureContext){{voiceStatus.innerText='Mic blocked on this address. Use voice file attach, or laptop 127.0.0.1';return}}
              try{{
                let stream=await navigator.mediaDevices.getUserMedia({{audio:true}});
                voiceChunks=[];
                let mime=bestVoiceMime();
                voiceRecorder=mime?new MediaRecorder(stream,{{mimeType:mime}}):new MediaRecorder(stream);
                voiceRecorder.ondataavailable=e=>voiceChunks.push(e.data);
                voiceRecorder.onstop=async()=>{{
                  stream.getTracks().forEach(t=>t.stop());
                  voiceBtn.innerText='🎤 Voice Note';voiceStatus.innerText='Sending voice...';
                  let blob=new Blob(voiceChunks,{{type:voiceRecorder.mimeType||mime||'audio/webm'}});
                  let reader=new FileReader();
                  reader.onload=async()=>{{await fetch('/send_voice',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{audio:reader.result}})}});voiceStatus.innerText='Voice sent to everyone'}};
                  reader.readAsDataURL(blob);
                }};
                voiceRecorder.start();voiceBtn.innerText='⏹ Stop and Send';voiceStatus.innerText='Recording ('+(mime||'default')+')... tap Stop';
              }}catch(e){{voiceStatus.innerText='Mic not allowed: '+e.name}}
            }};
            voiceFile.onchange=()=>{{
              let file=voiceFile.files[0];if(!file)return;
              let reader=new FileReader();
              reader.onload=async()=>{{voiceStatus.innerText='Sending voice file...';await fetch('/send_voice',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{audio:reader.result,filename:file.name}})}});voiceStatus.innerText='Voice sent to everyone'}};
              reader.readAsDataURL(file);
            }};
            </script>"""
            return self.html_out(page(body))
        self.html_out("Not found",404)

    def do_POST(self):
        u=urllib.parse.urlparse(self.path)
        length=int(self.headers.get("Content-Length",0))
        if u.path in ("/setup","/register","/login"):
            p=urllib.parse.parse_qs(self.rfile.read(length).decode(errors="ignore"))
            username=p.get("username",[""])[0];password=p.get("password",[""])[0]
            try:
                if u.path=="/setup":
                    if admin_exists(): return self.html_out(page('<p>Admin already created. <a href="/">Sign in</a></p>'))
                    username=create_user(username,p.get("display",[""])[0],password,"admin")
                elif u.path=="/register":
                    if not admin_exists(): return self.html_out(page('<p>Admin must set up first.</p>'))
                    username=create_user(username,p.get("display",[""])[0],password,"member")
            except sqlite3.IntegrityError:
                return self.html_out(page('<p>That username is taken. <a href="/">Go back</a></p>'))
            except ValueError as e:
                return self.html_out(page(f'<p>{html.escape(str(e))} <a href="/">Go back</a></p>'))
            token=login_user(username,password)
            if not token: return self.html_out(page('<p>Login failed. <a href="/">Go back</a></p>'))
            self.send_response(303);self.send_header("Location","/")
            self.send_header("Set-Cookie",f"lookbox_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=86400")
            self.end_headers();return
        user=session_user(self)
        if not user: return self.html_out("Forbidden",403)
        name=user["display_name"];key=user["username"]
        pin=LECTURER_PIN if user["role"]=="admin" else STUDENT_PIN
        if u.path.startswith("/push_audio"):
            if pin!=LECTURER_PIN: return self.html_out("Forbidden",403)
            try:
                clip=json.loads(self.rfile.read(length)).get("audio","")
                if clip.startswith("data:audio"):
                    with LIVE_LOCK:
                        LIVE_AUDIO["seq"]+=1
                        LIVE_AUDIO["clips"].append({"seq":LIVE_AUDIO["seq"],"audio":clip})
                        LIVE_AUDIO["clips"]=LIVE_AUDIO["clips"][-10:]
            except: pass
            return self.json_out({"ok":True})
        if u.path.startswith("/push_frame"):
            if pin!=LECTURER_PIN: return self.html_out("Forbidden",403)
            try:
                img=json.loads(self.rfile.read(length)).get("image","")
                if img.startswith("data:image"):
                    with LIVE_LOCK: LIVE_FRAME.update(data=img,time=time.time(),live=True)
            except: pass
            return self.json_out({"ok":True})
        if u.path.startswith("/send_voice"):
            try:
                data=json.loads(self.rfile.read(length))
                audio=data.get("audio","")
                header,b64=audio.split(",",1)
                ext=".webm"
                if "mp4" in header or "m4a" in header or "aac" in header: ext=".m4a"
                elif "ogg" in header: ext=".ogg"
                elif "mpeg" in header or "mp3" in header: ext=".mp3"
                elif "wav" in header: ext=".wav"
                fname=f"{int(time.time()*1000)}_{safe_key(key)}{ext}"
                open(os.path.join(CHAT_DIR,fname),"wb").write(base64.b64decode(b64))
                m=load_chat();m.append({"name":name,"text":"🎤 Voice note","time":time.strftime("%H:%M"),"audio":fname});save_chat(m)
                print("Voice note saved:",fname)
            except Exception as e:
                print("voice error",e)
            return self.json_out({"ok":True})
        if u.path.startswith("/save_note"):
            p=urllib.parse.parse_qs(self.rfile.read(length).decode(errors="ignore"))
            title=re.sub(r'[^A-Za-z0-9 _-]','',p.get("title",["Note"])[0]).strip()[:60] or "Note"
            folder=p.get("folder",[""])[0];share_to=p.get("share_to",[""])[0].strip().lower();share_all=p.get("share_all",[""])[0]=="1"
            content=re.sub(r'<script.*?</script>','',p.get("content",[""])[0][:100000],flags=re.I|re.S)
            filename=title+".html"
            full=f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title></head><body style='font-family:Arial;padding:20px;line-height:1.5'><h1>{html.escape(title)}</h1><p>By {html.escape(name)}</p>{content}</body></html>"
            pockets=load_pockets();mine=pockets.setdefault(key,{"folders":[],"items":[]})
            mine["items"].append({"file":filename,"folder":folder,"stored":pocket_write(key,filename,full)})
            if share_to and share_to!=key:
                other=pockets.setdefault(share_to,{"folders":[],"items":[]})
                other["items"].append({"file":filename,"folder":"","stored":pocket_write(share_to,filename,full)})
            save_pockets(pockets)
            if share_all: open(os.path.join(FILES_DIR,filename),"w",encoding="utf-8").write(full)
            return self.redir(pin,name)
        if u.path.startswith("/send"):
            p=urllib.parse.parse_qs(self.rfile.read(length).decode(errors="ignore"));text=p.get("text",[""])[0][:500]
            if text.strip():
                m=load_chat();m.append({"name":name,"text":text,"time":time.strftime("%H:%M")});save_chat(m)
            return self.redir(pin,name)
        if u.path.startswith("/create_folder"):
            p=urllib.parse.parse_qs(self.rfile.read(length).decode(errors="ignore"));folder=p.get("folder",[""])[0].strip()[:40]
            if folder:
                pockets=load_pockets();mine=pockets.setdefault(key,{"folders":[],"items":[]})
                if folder not in mine["folders"]: mine["folders"].append(folder)
                save_pockets(pockets)
            return self.redir(pin,name)
        if u.path.startswith("/notice"):
            p=urllib.parse.parse_qs(self.rfile.read(length).decode(errors="ignore"))
            if pin==LECTURER_PIN: open(NOTICE_FILE,"w",encoding="utf-8").write(p.get("notice",[""])[0][:200])
            return self.redir(pin,name)
        if u.path.startswith("/upload"):
            data=self.rfile.read(length);m=re.search(r'boundary=(.+)',self.headers.get("Content-Type",""))
            if m:
                boundary=m.group(1).strip().strip('"').encode()
                for part in data.split(b"--"+boundary):
                    fm=re.search(rb'filename="([^"]+)"',part)
                    if not fm or b"\r\n\r\n" not in part: continue
                    filename=os.path.basename(fm.group(1).decode(errors="ignore"))
                    body=part.split(b"\r\n\r\n",1)[1]
                    if body.endswith(b"\r\n"): body=body[:-2]
                    if filename: open(os.path.join(FILES_DIR,filename),"wb").write(body)
            return self.redir(pin,name)

init_db()
threading.Thread(target=discovery_beacon,daemon=True).start()
threading.Thread(target=mdns_responder,daemon=True).start()
print("LOOKBOX OS v6.7 running")
print(f"Host laptop camera/mic: http://127.0.0.1:{PORT}")
print(f"Phone try name:         http://lookbox.local:{PORT}")
for ip in local_addresses(): print(f"Phone same Wi-Fi:       http://{ip}:{PORT}")
ThreadingHTTPServer(("0.0.0.0",PORT),H).serve_forever()