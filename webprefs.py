"""Authenticated panel preferences; no outbound HTTP or radio access."""
import ipaddress
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

NORMAL_SESSION_SECONDS=12*3600
REMEMBER_SESSION_SECONDS=24*3600
REMEMBER_IDLE_DEFAULT=REMEMBER_SESSION_SECONDS//60
SESSION_POLICY_VERSION=2
DEFAULTS={"idle_minutes":30,"remember_idle_minutes":REMEMBER_IDLE_DEFAULT,"allow_private":True,"vpn_networks":[],"theme":"dark","accent":"auto","style":"classic","stations":[],"station":0,"volume":0.65,"autoplay":True}
THEMES=("dark","light","navy","forest","violet","graphite","sand","contrast")
ACCENTS=("auto","mint","blue","cyan","amber","violet","rose","red")
STYLES=("classic","modern","compact","technical","comfortable")

def public_appearance(values):
    """Only predefined non-sensitive visual settings may be exposed before login."""
    if not isinstance(values,dict):values={}
    return {k:values[k] if values.get(k) in options else DEFAULTS[k]
            for k,options in (("theme",THEMES),("accent",ACCENTS),("style",STYLES))}

PRIVATE=[ipaddress.IPv4Network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","100.64.0.0/10")]
def validate(values):
    if not isinstance(values,dict) or not set(values)<=set(DEFAULTS):raise ValueError("Nieznane ustawienie")
    v={**DEFAULTS,**values}
    for key,maximum in (("idle_minutes",NORMAL_SESSION_SECONDS//60),("remember_idle_minutes",REMEMBER_SESSION_SECONDS//60)):
        if type(v[key]) is not int or not 1<=v[key]<=maximum:raise ValueError(f"Czas wylogowania: 1–{maximum} minut")
    if type(v["allow_private"]) is not bool:raise ValueError("Nieprawidłowy tryb sieci")
    nets=v["vpn_networks"]
    if not isinstance(nets,list) or len(nets)>12 or any(not isinstance(n,str) or len(n)>32 for n in nets):raise ValueError("Maks. 12 podsieci IPv4")
    result=[]
    for n in nets:
        try:net=ipaddress.IPv4Network(n,strict=False)
        except ValueError:raise ValueError("Podaj podsieć IPv4, np. 10.8.0.0/24")
        # Deliberately only private, narrowly scoped VPN ranges.
        if net.prefixlen<16 or not any(net.subnet_of(p) for p in PRIVATE):raise ValueError("Dodatkowa sieć VPN musi być prywatna, /16–/32")
        result.append(str(net))
    v["vpn_networks"]=list(dict.fromkeys(result))
    if v["theme"] not in THEMES:raise ValueError("Nieznany motyw")
    if v["accent"] not in ACCENTS:raise ValueError("Nieznany kolor akcentu")
    if v["style"] not in STYLES:raise ValueError("Nieznany styl panelu")
    stations=v["stations"]
    if not isinstance(stations,list) or len(stations)>20:raise ValueError("Maks. 20 stacji")
    for item in stations:
        if not isinstance(item,dict) or set(item)!={"name","url"} or not isinstance(item["name"],str) or not 1<=len(item["name"])<=100 or not item["name"].isprintable():raise ValueError("Nieprawidłowa nazwa stacji")
        u=item["url"]
        if not isinstance(u,str) or not 1<=len(u)<=1000 or not u.isprintable() or any(c.isspace() for c in u):raise ValueError("Nieprawidłowy URL")
        try:
            p=urlsplit(u)
            if p.scheme not in ("http","https") or not p.hostname or p.username or p.password:raise ValueError()
            _=p.port
        except ValueError:raise ValueError("Stacje: tylko URL HTTP/HTTPS bez danych logowania")
    if type(v["station"]) is not int or not 0<=v["station"]<max(1,len(stations)):raise ValueError("Nieprawidłowa stacja")
    if type(v["volume"]) not in (int,float) or not 0<=v["volume"]<=1 or type(v["autoplay"]) is not bool:raise ValueError("Nieprawidłowe ustawienia radia")
    return v

class Preferences:
    def __init__(self,path):
        self.path=Path(path)
        exists=self.path.exists()
        raw=json.loads(self.path.read_text()) if exists else {}
        if not isinstance(raw,dict):raise ValueError("Nieprawidłowe ustawienia panelu")
        # On-disk marker, never exposed or configurable through the web API.
        version=raw.pop("_session_policy",1)
        if type(version) is not int or version not in (1,SESSION_POLICY_VERSION):
            raise ValueError("Nieznana wersja ustawień sesji")
        self.data=validate(raw)
        if exists and version==1:
            # One-time upgrade requested by the owner: old remembered sessions
            # used <=12h. Reset ONLY the extended-mode timeout to 24h.
            self.update({"remember_idle_minutes":REMEMBER_IDLE_DEFAULT})
    def update(self,patch):
        values=validate({**self.data,**patch})
        tmp=None
        try:
            with NamedTemporaryFile(mode="w",dir=self.path.parent,prefix=".web-prefs-",delete=False) as f:
                tmp=Path(f.name);os.fchmod(f.fileno(),0o600);json.dump({**values,"_session_policy":SESSION_POLICY_VERSION},f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
            self.data=values
        finally:
            if tmp and tmp.exists():tmp.unlink()
        return dict(self.data)
