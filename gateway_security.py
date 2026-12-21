"""Internet-only MFA, device credentials and audited sessions. Never trusts client-supplied proxy headers."""
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import shutil
from urllib.parse import quote
import secrets
import sqlite3
import struct
import plistlib
import uuid
import subprocess
import tempfile
import time
from contextlib import contextmanager
from http.cookies import SimpleCookie
from pathlib import Path
from webprefs import NORMAL_SESSION_SECONDS, REMEMBER_SESSION_SECONDS

CONFIG=Path("/etc/mesh-alert-hub-device-ca/mfa.json")
CA=CONFIG.parent
REMOTE="__Host-meshah_remote"
TRUST="__Host-meshah_device"
DAYS=30*86400
SESSION=NORMAL_SESSION_SECONDS
ENROLL_TTL=300
MAX_AUTHENTICATORS=10
PRIMARY='primary'

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def cookie_value(header,name):
    try:
        c=SimpleCookie();c.load(header);v=c[name].value
        return v if re.fullmatch(r"[A-Za-z0-9_-]{43}",v) else ""
    except Exception:return ""

def cookie(name,value,age):
    return f"{name}={value}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age={age}"

def otp(seed,step):
    key=base64.b32decode(seed+"="*((-len(seed))%8),casefold=False)
    mac=hmac.new(key,struct.pack(">Q",step),hashlib.sha1).digest()
    off=mac[-1]&15
    return f"{(struct.unpack('>I',mac[off:off+4])[0]&0x7fffffff)%1000000:06d}"

def match_step(seed,code,now=None):
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code):return None
    step=int((time.time() if now is None else now)//30)
    for s in (step,step-1):
        if s>=0 and hmac.compare_digest(otp(seed,s),code):return s
    return None

def normalize_recovery(code):
    return code.replace("-","").strip().upper() if isinstance(code,str) else ""

def identity(ip):
    try:return str(ipaddress.ip_address(ip))
    except ValueError:return "unknown"

def label(ua):
    return "".join(c for c in str(ua)[:180] if c.isprintable()) or "Przeglądarka"

def enrollment_uri(seed,name):
    return "otpauth://totp/MeshAlertHub:"+quote("admin ("+name+")",safe="")+"?secret="+seed+"&issuer=MeshAlertHub&algorithm=SHA1&digits=6&period=30"

def qr_png(uri):
    if not shutil.which("qrencode"):
        raise ValueError("Brak qrencode. Zainstaluj na Debianie: apt-get install -y qrencode")
    try:
        png=subprocess.run(["qrencode","-t","PNG","-s","6","-m","4","-l","M","-o","-"],input=uri.encode(),check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=8).stdout
    except (OSError,subprocess.SubprocessError) as exc:raise ValueError("Nie udało się wygenerować kodu QR") from exc
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png)>300000:raise ValueError("Nieprawidłowy obraz QR")
    return png

def crypt_key(seed):
    # Separate encryption key derived from the root-held primary seed; not stored with SQLite.
    return hmac.new(base64.b32decode(seed),b"MeshAlertHub authenticator encryption v1",hashlib.sha256).digest()

def seal_seed(master,generation,id,seed):
    from Crypto.Cipher import AES
    nonce=secrets.token_bytes(12)
    cipher=AES.new(crypt_key(master),AES.MODE_GCM,nonce=nonce)
    cipher.update((generation+":"+id).encode())
    encrypted,tag=cipher.encrypt_and_digest(seed.encode())
    return base64.b64encode(nonce+tag+encrypted).decode()

def open_seed(master,generation,id,value):
    from Crypto.Cipher import AES
    raw=base64.b64decode(value,validate=True)
    if len(raw)!=60:raise ValueError("Uszkodzony klucz 2FA")
    cipher=AES.new(crypt_key(master),AES.MODE_GCM,nonce=raw[:12])
    cipher.update((generation+":"+id).encode())
    seed=cipher.decrypt_and_verify(raw[28:],raw[12:28]).decode()
    if not re.fullmatch(r"[A-Z2-7]{32}",seed):raise ValueError("Uszkodzony klucz 2FA")
    return seed

class Security:
    def __init__(self,path,config=CONFIG,ca=CA):
        self.path=Path(path);self.ca=Path(ca)
        cfg=json.loads(Path(config).read_text())
        self.seed=cfg["secret"]
        if not re.fullmatch(r"[A-Z2-7]{32}",self.seed):raise ValueError("Uszkodzona konfiguracja 2FA")
        self.generation=digest(self.seed)
        self.recovery=set(cfg["recovery"])
        if not self.recovery or any(not re.fullmatch(r"[a-f0-9]{64}",h) for h in self.recovery):raise ValueError("Uszkodzone kody 2FA")
        self.sessions={}
        self.pending={}
        with self.db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS factors(gen TEXT PRIMARY KEY, step INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS used(gen TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY(gen,hash));
              CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, epoch TEXT NOT NULL, label TEXT NOT NULL,
                ip TEXT NOT NULL, created INTEGER NOT NULL, seen INTEGER NOT NULL, token TEXT, trusted INTEGER NOT NULL DEFAULT 0,
                cert TEXT, cert_until INTEGER NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, ip TEXT NOT NULL, label TEXT NOT NULL, result TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts);
              CREATE TABLE IF NOT EXISTS authenticators(id TEXT PRIMARY KEY,gen TEXT NOT NULL,name TEXT NOT NULL,
                sealed TEXT NOT NULL,step INTEGER NOT NULL,created INTEGER NOT NULL,last_used INTEGER,revoked INTEGER NOT NULL DEFAULT 0);

            """)
            columns={r["name"] for r in db.execute("PRAGMA table_info(devices)")}
            for column in ("trust_factor","cert_factor"):
                if column not in columns:db.execute("ALTER TABLE devices ADD COLUMN "+column+" TEXT")
            db.execute("INSERT OR IGNORE INTO factors VALUES(?,?)",(self.generation,int(cfg.get("initial_step",-1))))

        self.path.chmod(0o600)

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=3)
        db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()

    def epoch(self,auth):
        return digest(self.generation+":"+(auth.digest or b"").hex())

    def allow(self,ip):
        now=int(time.time())
        with self.db() as db:
            return (db.execute("SELECT COUNT(*) FROM audit WHERE ts>? AND result IN ('success','failure')",(now-60,)).fetchone()[0]<30
                and db.execute("SELECT COUNT(*) FROM audit WHERE ts>? AND ip=? AND result IN ('success','failure')",(now-60,ip)).fetchone()[0]<5
                and db.execute("SELECT COUNT(*) FROM audit WHERE ts>? AND ip=? AND result='failure'",(now-900,ip)).fetchone()[0]<20)

    def audit(self,ip,ua,result):
        with self.db() as db:
            db.execute("INSERT INTO audit(ts,ip,label,result) VALUES(?,?,?,?)",(int(time.time()),identity(ip),label(ua),result))
            db.execute("DELETE FROM audit WHERE ts<? OR id < (SELECT COALESCE(MAX(id),0)-1999 FROM audit)",(int(time.time())-90*86400,))

    def consume_detail(self,code,allow_recovery=True):
        # Unique match across all authenticators, with atomic per-token replay protection.
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            matches=[]
            step=match_step(self.seed,code)
            if step is not None:matches.append((PRIMARY,step))
            if isinstance(code,str) and re.fullmatch(r"[0-9]{6}",code):
                for row in db.execute("SELECT id,sealed FROM authenticators WHERE gen=? AND revoked=0",(self.generation,)):
                    try:seed=open_seed(self.seed,self.generation,row["id"],row["sealed"])
                    except (ValueError,TypeError):continue
                    step=match_step(seed,code)
                    if step is not None:matches.append((row["id"],step))
            if len(matches)==1:
                id,step=matches[0]
                if id==PRIMARY:
                    updated=db.execute("UPDATE factors SET step=? WHERE gen=? AND step<?",(step,self.generation,step))
                else:
                    updated=db.execute("UPDATE authenticators SET step=?,last_used=? WHERE id=? AND gen=? AND revoked=0 AND step<?",(step,int(time.time()),id,self.generation,step))
                return ("totp",id) if updated.rowcount else (None,None)
            if matches:return None,None
            if allow_recovery:
                normalized=normalize_recovery(code)
                if re.fullmatch(r"[A-Z2-7]{26}",normalized):
                    value=digest(normalized)
                    if value in self.recovery:
                        res=db.execute("INSERT OR IGNORE INTO used VALUES(?,?)",(self.generation,value))
                        if res.rowcount:return "recovery",None
        return None,None

    def consume(self,code,allow_recovery=True):
        return self.consume_detail(code,allow_recovery)[0]

    def factor_active(self,id):
        if id==PRIMARY:return True
        if not id:return False
        with self.db() as db:
            return bool(db.execute("SELECT 1 FROM authenticators WHERE id=? AND gen=? AND revoked=0",(id,self.generation)).fetchone())

    def prune_pending(self):
        now=time.monotonic()
        self.pending={k:v for k,v in self.pending.items() if v["expires"]>now}

    def reauthenticator(self,auth,payload,ip,ua):
        if not self.allow(identity(ip)):raise ValueError("Za dużo prób. Odczekaj przed ponowieniem.")
        if not auth.verify(payload.get("password")):
            self.audit(ip,ua,"failure");raise ValueError("Nieprawidłowe dane uwierzytelnienia")
        method,id=self.consume_detail(payload.get("otp"),False)
        if method!="totp" or not id:
            self.audit(ip,ua,"failure");raise ValueError("Wpisz świeży kod z aktywnego Authenticatora (poczekaj na następny kod).")
        return id

    def start_enrollment(self,auth,owner,payload,ip,ua):
        name=payload.get("name")
        if not isinstance(name,str) or not 1<=len(name.strip())<=40 or not name.strip().isprintable() or ":" in name:
            raise ValueError("Nazwa telefonu: 1–40 znaków, bez dwukropka")
        name=name.strip()
        self.prune_pending()
        if len(self.pending)>=32 and owner not in self.pending:raise ValueError("Za dużo oczekujących rejestracji")
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM authenticators WHERE gen=? AND revoked=0",(self.generation,)).fetchone()[0]>=MAX_AUTHENTICATORS:
                raise ValueError("Limit dodatkowych Authenticatorów (10)")
        proof=self.reauthenticator(auth,payload,ip,ua)
        seed=base64.b32encode(secrets.token_bytes(20)).decode()
        png=qr_png(enrollment_uri(seed,name))
        self.pending[owner]={"id":secrets.token_hex(16),"seed":seed,"name":name,"proof":proof,"png":png,"expires":time.monotonic()+ENROLL_TTL,"attempts":0}
        self.audit(ip,ua,"totp_start")
        return {"ok":True,"secret":seed,"expires_in":ENROLL_TTL}

    def pending_item(self,owner):
        self.prune_pending()
        item=self.pending.get(owner)
        if not item or not self.factor_active(item["proof"]):
            self.pending.pop(owner,None);raise ValueError("Kod QR wygasł lub rejestracja została odwołana.")
        return item

    def enrollment_qr(self,owner):
        return self.pending_item(owner)["png"]

    def cancel_enrollment(self,owner):
        self.pending.pop(owner,None)

    def confirm_enrollment(self,owner,payload,ip,ua):
        item=self.pending_item(owner)
        if not self.allow(identity(ip)):raise ValueError("Za dużo prób. Odczekaj przed ponowieniem.")
        step=match_step(item["seed"],payload.get("code"))
        if step is None:
            item["attempts"]+=1
            if item["attempts"]>=5:self.cancel_enrollment(owner)
            self.audit(ip,ua,"failure")
            raise ValueError("Nieprawidłowy kod z NOWEGO telefonu. Po 5 błędach wygeneruj nowy QR.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM authenticators WHERE gen<>? OR revoked=1",(self.generation,))
            if db.execute("SELECT COUNT(*) FROM authenticators WHERE gen=? AND revoked=0",(self.generation,)).fetchone()[0]>=MAX_AUTHENTICATORS:
                raise ValueError("Limit dodatkowych Authenticatorów (10)")
            sealed=seal_seed(self.seed,self.generation,item["id"],item["seed"])
            db.execute("INSERT INTO authenticators(id,gen,name,sealed,step,created,last_used) VALUES(?,?,?,?,?,?,?)",(item["id"],self.generation,item["name"],sealed,step,int(time.time()),int(time.time())))
        self.cancel_enrollment(owner)
        self.audit(ip,ua,"totp_added")
        return {"ok":True}

    def revoke_authenticator(self,auth,payload,ip,ua):
        id=payload.get("id")
        if not isinstance(id,str) or not re.fullmatch(r"[a-f0-9]{32}",id) or not self.factor_active(id):
            raise ValueError("Wybierz aktywny dodatkowy Authenticator (główny: reset-2fa w konsoli).")
        self.reauthenticator(auth,payload,ip,ua)
        with self.db() as db:
            db.execute("UPDATE authenticators SET revoked=1,sealed='' WHERE id=? AND gen=?",(id,self.generation))
            rows=db.execute("SELECT id FROM devices WHERE epoch=? AND (trust_factor=? OR cert_factor=?)",(self.epoch(auth),id,id)).fetchall()
            ids={r["id"] for r in rows}
            db.execute("UPDATE devices SET revoked=1,token=NULL,trusted=0,cert=NULL,cert_until=0 WHERE epoch=? AND (trust_factor=? OR cert_factor=?)",(self.epoch(auth),id,id))
        self.sessions={k:v for k,v in self.sessions.items() if v.get("proof_id")!=id and v["device"] not in ids}
        self.pending={k:v for k,v in self.pending.items() if v["proof"]!=id}
        self.audit(ip,ua,"totp_revoked")

    def device(self,epoch,header,fp):
        t=cookie_value(header,TRUST)
        now=int(time.time())
        with self.db() as db:
            if fp and re.fullmatch(r"[a-f0-9]{40}",fp):
                row=db.execute("SELECT * FROM devices WHERE epoch=? AND cert=? AND cert_until>? AND revoked=0",(epoch,fp,now)).fetchone()
                if row:return row,"certificate"
            if t:
                row=db.execute("SELECT * FROM devices WHERE epoch=? AND token=? AND trusted>? AND revoked=0",(epoch,digest(t),now)).fetchone()
                if row:return row,"trusted"
        return None,None

    def login(self,auth,header,ip,ua,payload,fp="",legacy=False):
        ip=identity(ip);epoch=self.epoch(auth)
        if not self.allow(ip):return 429,{"error":"Za dużo prób. Odczekaj przed ponowieniem."},[]
        row,method=self.device(epoch,header,fp)
        legacy_factor=False
        proof_id=(row["cert_factor"] if method=="certificate" else row["trust_factor"]) if row else None
        if not auth.verify(payload.get("password")):
            self.audit(ip,ua,"failure");return 401,{"error":"Nieprawidłowe dane logowania."},[]
        code=payload.get("otp")
        if code:
            method,proof_id=self.consume_detail(code)
        elif not method and legacy and re.fullmatch(r"[a-f0-9]{40}",fp):
            method="certificate";legacy_factor=True
        if not method:
            self.audit(ip,ua,"failure");return 401,{"error":"Wpisz aktualny kod 2FA lub jednorazowy kod odzyskiwania."},[]
        now=int(time.time())
        device_id=row["id"] if row else secrets.token_hex(16)
        token=None
        with self.db() as db:
            db.execute("DELETE FROM devices WHERE epoch<>? OR revoked=1 OR (seen<? AND trusted<? AND cert_until<?)",(epoch,now-DAYS,now,now))
            if row is None:
                # Cap all stored device records, including recently revoked ones.
                if db.execute("SELECT COUNT(*) FROM devices WHERE epoch=? AND revoked=0",(epoch,)).fetchone()[0]>=100:
                    return 409,{"error":"Limit urządzeń. Odwołaj nieużywane urządzenie z LAN."},[]
                db.execute("INSERT INTO devices(id,epoch,label,ip,created,seen) VALUES(?,?,?,?,?,?)",(device_id,epoch,label(ua),ip,now,now))
            else:db.execute("UPDATE devices SET seen=?,ip=? WHERE id=?",(now,ip,device_id))
            if payload.get("remember") is True and method in ("totp","certificate"):
                token=secrets.token_urlsafe(32)
                db.execute("UPDATE devices SET token=?,trusted=?,trust_factor=? WHERE id=?",(digest(token),now+DAYS,proof_id,device_id))
        token_s=secrets.token_urlsafe(32)
        self.expire(auth)
        if len(self.sessions)>=128:self.sessions.pop(next(iter(self.sessions)))
        self.sessions[digest(token_s)]={"device":device_id,"epoch":epoch,"start":time.monotonic(),"last":time.monotonic(),"fresh":time.monotonic() if method=="totp" else -10000,"legacy_fp":fp if legacy_factor else "","proof_id":proof_id,"stay_signed_in":payload.get("stay_signed_in") is True}
        self.audit(ip,ua,"success")
        cookies=[cookie(REMOTE,token_s,REMEMBER_SESSION_SECONDS if payload.get("stay_signed_in") is True else SESSION)]
        if token:cookies.append(cookie(TRUST,token,DAYS))
        return 200,{"ok":True,"method":method,"certificate_offer":row is None and not bool(fp) and method=="totp"},cookies

    def expire(self,auth):
        now=time.monotonic();epoch=self.epoch(auth);prefs=auth.preferences.data
        self.sessions={k:v for k,v in self.sessions.items() if v["epoch"]==epoch and now-v["last"]<60*prefs["remember_idle_minutes" if v.get("stay_signed_in") else "idle_minutes"] and now-v["start"]<(REMEMBER_SESSION_SECONDS if v.get("stay_signed_in") else SESSION)}

    def current(self,auth,header,touch=False,legacy_fp=None):
        self.expire(auth)
        key=digest(cookie_value(header,REMOTE))
        s=self.sessions.get(key)
        if not s:return None
        if legacy_fp is not None and s.get("legacy_fp") and not hmac.compare_digest(s["legacy_fp"],legacy_fp):return None
        with self.db() as db:
            row=db.execute("SELECT id FROM devices WHERE id=? AND epoch=? AND revoked=0",(s["device"],s["epoch"])).fetchone()
        if not row:self.sessions.pop(key,None);return None
        if touch:s["last"]=time.monotonic()
        return s

    def logout(self,header):
        self.sessions.pop(digest(cookie_value(header,REMOTE)),None)
        return cookie(REMOTE,"",0)

    def revoke(self,auth,device):
        if not isinstance(device,str) or not re.fullmatch(r"[a-f0-9]{32}",device):raise ValueError("Nieprawidłowe urządzenie")
        with self.db() as db:
            res=db.execute("UPDATE devices SET revoked=1,token=NULL,trusted=0,cert=NULL,cert_until=0 WHERE id=? AND epoch=?",(device,self.epoch(auth)))
            if not res.rowcount:raise ValueError("Urządzenie nie istnieje")
        self.sessions={k:v for k,v in self.sessions.items() if v["device"]!=device}

    def status(self,auth,header):
        now=int(time.time());self.expire(auth);cur=self.current(auth,header)
        active={s["device"] for s in self.sessions.values()}
        with self.db() as db:
            result=[]
            for r in db.execute("SELECT id,label,ip,seen,trusted,cert_until,revoked FROM devices WHERE epoch=? ORDER BY seen DESC LIMIT 200",(self.epoch(auth),)):
                result.append({**dict(r),"active":r["id"] in active,"current":bool(cur and cur["device"]==r["id"]),"trusted":r["trusted"]>now,"certificate":r["cert_until"]>now})
            audit=[dict(r) for r in db.execute("SELECT ts,ip,label,result FROM audit ORDER BY id DESC LIMIT 100")]
            remaining=len(self.recovery)-db.execute("SELECT COUNT(*) FROM used WHERE gen=?",(self.generation,)).fetchone()[0]
            primary=db.execute("SELECT step FROM factors WHERE gen=?",(self.generation,)).fetchone()
            authenticators=[{"id":PRIMARY,"name":"Główny Authenticator (konsola)","last_used":primary["step"]*30 if primary and primary["step"]>=0 else None,"primary":True}]
            authenticators.extend(dict(r) for r in db.execute("SELECT id,name,created,last_used FROM authenticators WHERE gen=? AND revoked=0 ORDER BY created",(self.generation,)))
        return {"authenticators":authenticators,"enabled":True,"devices":result,"history":audit,"remaining":max(0,remaining),"can_issue":bool(cur),"fresh":bool(cur and time.monotonic()-cur["fresh"]<300)}

    def issue_certificate(self,auth,header,payload,ip,ua):
        s=self.current(auth,header)
        if not s:raise PermissionError("Wymagana sesja internetowa")
        if not self.allow(identity(ip)):raise ValueError("Za dużo prób")
        fmt=payload.get("format","p12")
        if fmt not in ("p12","ios"):raise ValueError("Format certyfikatu")
        password=payload.get("p12_password")
        if not isinstance(password,str) or not 12<=len(password)<=128 or not password.isprintable() or not password.strip():raise ValueError("Hasło P12: od 12 do 128 znaków")
        if time.monotonic()-s["fresh"]>=300:
            method,proof=self.consume_detail(payload.get("otp"),False)
            if method!="totp":
                self.audit(ip,ua,"failure");raise ValueError("Wymagany aktualny kod 2FA")
            s["fresh"]=time.monotonic()
            s["proof_id"]=proof
        # One issuance per fresh proof. No private client key is retained.
        s["fresh"]=-10000
        blob,fp=make_client(self.ca,s["device"],password)
        with self.db() as db:
            db.execute("UPDATE devices SET cert=?,cert_until=?,cert_factor=? WHERE id=? AND revoked=0",(fp,int(time.time())+365*86400,s.get("proof_id"),s["device"]))
        self.audit(ip,ua,"issued")
        filename="mesh-alert-hub-"+s["device"][:8]
        if fmt=="ios":blob=ios_profile(blob,filename);filename+=".mobileconfig"
        else:filename+=".p12"
        return {"data":base64.b64encode(blob).decode(),"filename":filename}

def ios_profile(p12,name):
    ident="net.meshalerthub."+str(uuid.uuid4())
    core={"PayloadVersion":1,"PayloadOrganization":"MeshAlertHub"}
    return plistlib.dumps({**core,"PayloadType":"Configuration","PayloadIdentifier":ident,"PayloadUUID":str(uuid.uuid4()),"PayloadDisplayName":"MeshAlertHub — certyfikat klienta","PayloadContent":[{**core,"PayloadType":"com.apple.security.pkcs12","PayloadIdentifier":ident+".identity","PayloadUUID":str(uuid.uuid4()),"PayloadDisplayName":"MeshAlertHub","PayloadCertificateFileName":name+".p12","PayloadContent":p12,"KeyIsExtractable":False}]})


def make_client(ca,device,password):
    if not re.fullmatch(r"[a-f0-9]{32}",device):raise ValueError("Nieprawidłowe urządzenie")
    def run(*args,**kw):
        return subprocess.run(["openssl",*map(str,args)],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,**kw).stdout
    with tempfile.TemporaryDirectory(prefix="alertbot-p12-") as directory:
        d=Path(directory)
        run("req","-new","-newkey","rsa:2048","-nodes","-subj","/CN=alertbot-"+device[:12],"-keyout",d/"key","-out",d/"csr")
        (d/"ext").write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n")
        run("x509","-req","-in",d/"csr","-CA",ca/"device-ca.crt","-CAkey",ca/"device-ca.key","-set_serial","0x"+secrets.token_hex(16),"-days","365","-sha256","-extfile",d/"ext","-out",d/"cert")
        fp=run("x509","-in",d/"cert","-noout","-fingerprint","-sha1").decode().split("=")[-1].replace(":","").strip().lower()
        run("pkcs12","-export","-inkey",d/"key","-in",d/"cert","-certfile",ca/"device-ca.crt","-out",d/"p12","-passout","stdin",input=(password+"\n").encode())
        return (d/"p12").read_bytes(),fp
