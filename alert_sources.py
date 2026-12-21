"""Persistent source catalogue and bounded, public HTTPS custom feeds."""
import http.client
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

BUILTIN = {
    "IMGW-M": ("IMGW – meteorologiczne", "https://danepubliczne.imgw.pl/api/data/warningsmeteo"),
    "IMGW-H": ("IMGW – hydrologiczne", "https://danepubliczne.imgw.pl/api/data/warningshydro"),
    "RSO": ("RSO – województwo z profilu", "https://komunikaty.tvp.pl/"),
    "RCB-web": ("RCB – gov.pl", "https://www.gov.pl/web/rcb/komunikaty"),
    "SMS": ("RCB – import SMS", ""),
    "import": ("Import lokalny RCB / RSO", ""),
}
MAX_BYTES = 512_000
MAX_CUSTOM = 8

def validate_url(url):
    if not isinstance(url,str) or not 1<=len(url)<=1000 or not url.isascii() or any(c.isspace() or ord(c)<33 for c in url):
        raise ValueError("Podaj poprawny publiczny URL HTTPS (ASCII, maks. 1000 znaków)")
    try:
        p=urlsplit(url)
        if p.scheme!="https" or not p.hostname or p.username is not None or p.password is not None or p.port not in (443,None) or p.fragment or "\\" in url:
            raise ValueError()
        if not re.fullmatch(r"[a-zA-Z0-9.-]+",p.hostname) or "." not in p.hostname or p.hostname.endswith("."):
            raise ValueError()
        try:ipaddress.ip_address(p.hostname)
        except ValueError:pass
        else:raise ValueError()
        if any(not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?",label) for label in p.hostname.split(".")):
            raise ValueError()
    except ValueError:
        raise ValueError("Dozwolone są wyłącznie publiczne domeny HTTPS na porcie 443, bez loginu i przekierowań") from None
    return p

def public_ip(value):
    ip=ipaddress.ip_address(value)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_loopback and not ip.is_link_local and getattr(ip,"ipv4_mapped",None) is None and not (ip.version==6 and (ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network("2002::/16") or ip in ipaddress.ip_network("2001::/32")))

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip):
        super().__init__(host,443,timeout=8,context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        raw=socket.create_connection((self.ip,443),self.timeout)
        try:self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:raw.close();raise

def fetch_custom(url):
    p=validate_url(url)
    # Pin a public DNS result for the actual connection. No proxy or redirects.
    addresses=sorted({r[4][0] for r in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)})
    if not addresses or not all(public_ip(ip) for ip in addresses):
        raise ValueError("Domena wskazuje na niedozwolony adres IP")
    conn=PinnedHTTPS(p.hostname,addresses[0])
    try:
        conn.request("GET",(p.path or "/")+("?" + p.query if p.query else ""),headers={"User-Agent":"MeshAlertHub/2.16","Accept":"application/json, application/xml, text/xml","Connection":"close"})
        res=conn.getresponse()
        if res.status!=200:raise ValueError(f"HTTP {res.status}; przekierowania niedozwolone")
        if res.getheader("Content-Encoding","identity").lower()!="identity":raise ValueError("Kompresja niedozwolona")
        size=res.getheader("Content-Length")
        if size is not None and not 0<=int(size)<=MAX_BYTES:raise ValueError("Za duża odpowiedź")
        parts=[];total=0;deadline=time.monotonic()+15
        while True:
            if time.monotonic()>deadline:raise TimeoutError("Limit czasu pobrania")
            part=res.read1(min(65536,MAX_BYTES+1-total))
            if not part:break
            parts.append(part);total+=len(part)
            if total>MAX_BYTES:raise ValueError("Za duża odpowiedź")
        return b"".join(parts)
    finally:conn.close()

def validate_custom(name,url,fmt):
    if not isinstance(name,str) or not 1<=len(name.strip())<=40 or not name.isprintable():
        raise ValueError("Nazwa źródła: 1–40 znaków")
    validate_url(url)
    if fmt not in ("json","xml"):raise ValueError("Wybierz JSON albo XML")
    return {"name":name.strip(),"url":url,"format":fmt}

def decode_custom(raw,fmt):
    if len(raw)>MAX_BYTES:raise ValueError("Za duża odpowiedź")
    if fmt=="json":
        rows=json.loads(raw)
        if not isinstance(rows,list):raise ValueError("JSON: oczekiwano listy alertów")
    else:
        # UTF-8 only; refuse DTD/entities before XML parsed.
        text=raw.decode("utf-8-sig")
        if re.search(r"<!\s*(DOCTYPE|ENTITY)\b",text,re.I) or "\x00" in text:raise ValueError("DTD niedozwolone")
        root=ET.fromstring(text)
        if root.tag!="alerts" or any(item.tag!="alert" for item in root):raise ValueError("XML: oczekiwano alerts/alert")
        rows=[]
        for item in root:
            if len({x.tag for x in item})!=len(item):raise ValueError("Powtórzone pole XML")
            r={x.tag:x.text for x in item if x.tag!="teryt"}
            r["teryt"]=[x.text for x in item.findall("teryt/code")]
            rows.append(r)
    if len(rows)>100:raise ValueError("Maksymalnie 100 wpisów")
    return rows

def parse_custom(raw,fmt,name,current=None,profile=None):
    from bot import Alert,match_codes,dt,now,clean
    current=current or now()
    out=[]
    for row in decode_custom(raw,fmt):
        if not isinstance(row,dict):raise ValueError("Nieprawidłowy alert")
        area=match_codes(row["teryt"],profile)
        start,end=dt(row["issued"]),dt(row["expires"])
        if start>end:raise ValueError("Niepoprawne daty")
        title,body=clean(row["title"]),clean(row["text"])
        if not title or len(title.encode())>160 or not body or len(body.encode())>1800:
            raise ValueError("Pusty lub za długi tytuł/tekst")
        if area and start<=current<end:
            out.append(Alert("Własne: "+name,area,title,start,end,body))
    return list({a.key:a for a in out}.values())

def get_custom(spec,profile=None):
    return parse_custom(fetch_custom(spec["url"]),spec["format"],spec["name"],profile=profile)

class SourceCatalog:
    def __init__(self,cfg):
        self.path=Path(cfg.state_dir)/"alert-sources.json"
        defaults={key:{"enabled":{"RSO":cfg.rso,"RCB-web":cfg.rcb,"SMS":cfg.sms}.get(key,True)} for key in BUILTIN}
        if getattr(cfg,"profile",None) is not None and not cfg.profile.province:
            for k in ("IMGW-M","IMGW-H","RSO","RCB-web"):defaults[k]={"enabled":False}
        self.data=defaults
        if self.path.exists():
            try:
                raw=json.loads(self.path.read_text())
                self.data=self.validate(raw,defaults)
            except (OSError,ValueError,TypeError):
                self.data={k:{"enabled":False} for k in defaults}
                logging.getLogger("alertbot").error("Błędny alert-sources.json: wszystkie źródła wyłączono")
    def validate(self,raw,defaults):
        if not isinstance(raw,dict):raise ValueError("Nieprawidłowa konfiguracja")
        out=dict(defaults);names=set()
        for key,v in raw.items():
            if not isinstance(v,dict) or type(v.get("enabled")) is not bool:raise ValueError("Nieprawidłowy stan")
            if key in BUILTIN:
                if set(v)!={"enabled"}:raise ValueError("Nieprawidłowe źródło systemowe")
                out[key]=v.copy()
            elif re.fullmatch(r"custom-[0-9a-f]{12}",key) and set(v)=={"enabled","name","url","format"}:
                spec=validate_custom(v["name"],v["url"],v["format"])
                if spec["name"].casefold() in names:raise ValueError("Nazwa własnego źródła już istnieje")
                names.add(spec["name"].casefold());out[key]={**spec,"enabled":v["enabled"]}
            else:raise ValueError("Nieznane źródło")
        if len(out)>len(BUILTIN)+MAX_CUSTOM:raise ValueError("Maksymalnie 8 własnych źródeł")
        return out
    def enabled(self,key):
        return self.data.get(key,{}).get("enabled",False)
    def save(self,data):
        data=self.validate(data,{k:{"enabled":False} for k in BUILTIN})
        temp=None
        try:
            with NamedTemporaryFile(mode="w",dir=self.path.parent,prefix=".alert-sources-",delete=False) as f:
                temp=Path(f.name);os.fchmod(f.fileno(),0o600);json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.replace(temp,self.path);self.data=data
        finally:
            if temp and temp.exists():temp.unlink()
    def change(self,req):
        kind=req.get("kind");key=req.get("id")
        data={k:v.copy() for k,v in self.data.items()}
        if kind=="toggle" and set(req)=={"kind","id","enabled"} and isinstance(key,str) and key in data and type(req["enabled"]) is bool:
            data[key]["enabled"]=req["enabled"]
        elif kind=="add" and set(req)=={"kind","name","url","format"}:
            spec=validate_custom(req["name"],req["url"],req["format"])
            key="custom-"+uuid.uuid4().hex[:12];data[key]={**spec,"enabled":False}
        elif kind=="delete" and set(req)=={"kind","id"} and isinstance(key,str) and key in data and key not in BUILTIN:
            del data[key]
        else:raise ValueError("Nieprawidłowa operacja źródła")
        self.save(data)
        return key
