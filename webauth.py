"""One-account local panel authentication; single HTTP-server thread owns this state."""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import time
from collections import OrderedDict, deque
from http.cookies import SimpleCookie
from pathlib import Path
from tempfile import NamedTemporaryFile
from webprefs import Preferences, PRIVATE, NORMAL_SESSION_SECONDS, REMEMBER_SESSION_SECONDS

ITERATIONS=600_000
SESSION_SECONDS=NORMAL_SESSION_SECONDS
COOKIE="meshah_session"

def password_ok(p):
    return isinstance(p,str) and 12<=len(p)<=128 and len(p.encode("utf-8"))<=512 and p.isprintable() and bool(p.strip())

def derive(password,salt):
    return hashlib.pbkdf2_hmac("sha256",password.encode("utf-8"),salt,ITERATIONS)

class Auth:
    def __init__(self,path,setup_code,networks,secure=False):
        self.path=Path(path)
        self.secure=bool(secure)
        self.setup_code=setup_code
        self.base_networks=tuple(ipaddress.IPv4Network(n.strip()) for n in networks.split(",") if n.strip())
        self.preferences=Preferences(self.path.parent/"web-preferences.json")
        self.apply_networks()
        if not self.base_networks or any(n.prefixlen==0 for n in self.base_networks):
            raise ValueError("Ustaw konkretne WEB_ALLOWED_NETWORKS, nie 0.0.0.0/0")
        self.sessions={}
        self.attempts=OrderedDict()
        self.global_attempts=deque()
        self.salt=None
        self.digest=None
        if self.path.exists():
            # A damaged credential file must fail closed, never reopen setup.
            data=json.loads(self.path.read_text())
            if data["version"]!=1 or data["iterations"]!=ITERATIONS:
                raise ValueError("Nieznany format danych logowania")
            self.salt=bytes.fromhex(data["salt"])
            self.digest=bytes.fromhex(data["hash"])
            if len(self.salt)!=32 or len(self.digest)!=32: raise ValueError("Uszkodzone dane logowania")
        elif len(setup_code)<24:
            raise ValueError("Brak prawidłowego WEB_SETUP_CODE do pierwszej konfiguracji")

    @property
    def configured(self):
        return self.digest is not None

    def allowed(self,ip):
        try:return any(ipaddress.IPv4Address(ip) in n for n in self.networks)
        except ValueError:return False

    def host_allowed(self,host,port):
        # IP literals only: blocks DNS rebinding and unexpected Host headers.
        address,sep,p=host.partition(":")
        if (sep and p!=str(port)) or (not sep and port!=(443 if self.secure else 80)):
            return False
        return (address=="localhost" and self.allowed("127.0.0.1")) or self.allowed(address)

    def limit(self,ip):
        now=time.monotonic()
        while self.global_attempts and self.global_attempts[0]<=now-60:self.global_attempts.popleft()
        if len(self.global_attempts)>=30:return False
        q=self.attempts.setdefault(ip,deque())
        self.attempts.move_to_end(ip)
        while len(self.attempts)>256:self.attempts.popitem(last=False)
        while q and q[0]<=now-60:q.popleft()
        if len(q)>=5:return False
        q.append(now)
        self.global_attempts.append(now)
        return True

    def verify(self,p):
        return self.configured and isinstance(p,str) and len(p)<=128 and hmac.compare_digest(self.digest,derive(p,self.salt))

    def store(self,p):
        if not password_ok(p):raise ValueError("Hasło: 12–128 znaków, bez znaków sterujących.")
        salt=secrets.token_bytes(32)
        digest=derive(p,salt)
        record={"version":1,"iterations":ITERATIONS,"salt":salt.hex(),"hash":digest.hex()}
        tmp=None
        try:
            with NamedTemporaryFile(mode="w",dir=self.path.parent,prefix=".web-auth-",delete=False) as f:
                tmp=Path(f.name)
                os.fchmod(f.fileno(),0o600)
                json.dump(record,f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,self.path)
            self.salt,self.digest=salt,digest
            self.setup_code=""
            self.sessions.clear()
        finally:
            if tmp and tmp.exists():tmp.unlink()

    def setup(self,code,password,confirm):
        if self.configured:raise ValueError("Panel został już skonfigurowany.")
        if not isinstance(code,str) or not hmac.compare_digest(code.encode(),self.setup_code.encode()):
            raise ValueError("Nieprawidłowy kod inicjalizacji.")
        if password!=confirm:raise ValueError("Hasła nie są identyczne.")
        self.store(password)

    def change_password(self,old,password,confirm):
        if not self.verify(old):raise ValueError("Nieprawidłowe dotychczasowe hasło.")
        if password!=confirm:raise ValueError("Hasła nie są identyczne.")
        self.store(password)

    def apply_networks(self):
        v=self.preferences.data
        self.networks=self.base_networks+tuple(PRIVATE[:3] if v["allow_private"] else ())+tuple(ipaddress.IPv4Network(n) for n in v["vpn_networks"])

    def update_preferences(self,patch):
        result=self.preferences.update(patch)
        self.apply_networks()
        return result

    def _expire(self):
        now=time.monotonic()
        prefs=self.preferences.data
        self.sessions={k:v for k,v in self.sessions.items() if v[0]+(REMEMBER_SESSION_SECONDS if v[2] else SESSION_SECONDS)>now and v[1]+60*prefs["remember_idle_minutes" if v[2] else "idle_minutes"]>now}

    def touch(self,header):
        self._expire()
        key=self.key(header)
        if key in self.sessions:
            start,_,remember=self.sessions[key]
            self.sessions[key]=(start,time.monotonic(),remember)
            return True
        return False

    def issue(self,secure=None,stay_signed_in=False):
        self._expire()
        if len(self.sessions)>=128:self.sessions.pop(next(iter(self.sessions)))
        token=secrets.token_urlsafe(32)
        now=time.monotonic()
        secure=self.secure if secure is None else bool(secure)
        remember=secure and stay_signed_in is True
        self.sessions[hashlib.sha256(token.encode()).digest()]=(now,now,remember)
        age=REMEMBER_SESSION_SECONDS if remember else SESSION_SECONDS
        return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}"+("; Secure" if secure else "")

    def key(self,header):
        try:
            c=SimpleCookie();c.load(header)
            token=c[COOKIE].value
            if len(token)!=43:return None
            return hashlib.sha256(token.encode()).digest()
        except (KeyError,ValueError):return None
        except Exception:return None

    def authenticated(self,header):
        self._expire()
        return self.key(header) in self.sessions

    def logout(self,header,secure=None):
        self.sessions.pop(self.key(header),None)
        return f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"+("; Secure" if (self.secure if secure is None else secure) else "")
