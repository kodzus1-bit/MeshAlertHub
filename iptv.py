"""Private IPTV playlist storage and bounded, public-only playlist fetching.
Public video is fetched directly by the client; the designated TVH has a separate HLS relay.
"""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit, urlunsplit
from tvheadend_source import TVH_BASE, playlist_allowed, stream_path, fetch_tvh_playlist

MAX_BYTES=2*1024*1024
MAX_CHANNELS=5000
MAX_URL=2048
MAX_BODY=5*1024*1024
TIMEOUT=10

def validated_url(value,base=None):
    if not isinstance(value,str):raise ValueError("Nieprawidłowy URL")
    if not value or len(value)>MAX_URL or any(c.isspace() or not c.isprintable() for c in value) or "\\" in value:raise ValueError("Nieprawidłowy URL")
    try:
        p=urlsplit(urljoin(base,value) if base else value)
        if p.scheme not in ("http","https") or not p.hostname or p.username is not None or p.password is not None:raise ValueError()
        if p.port is not None and not 1<=p.port<=65535:raise ValueError()
        if len(p.geturl())>MAX_URL:raise ValueError()
        host=p.hostname.encode("idna").decode("ascii")
        if ":" in host:host="["+host+"]"
        return urlunsplit((p.scheme,host+(f":{p.port}" if p.port else ""),p.path or "/",p.query,""))
    except (ValueError,UnicodeError):raise ValueError("Tylko adresy HTTP/HTTPS bez danych logowania w części adresu hosta") from None

def clean(value,limit):
    return "".join(c for c in value if c.isprintable()).strip()[:limit]

def attr(metadata,name):
    m=re.search(r'(?:^|\s)'+re.escape(name)+r'\s*=\s*"([^"]*)"',metadata,re.I)
    return m.group(1) if m else ""

def split_metadata(s):
    quoted=False
    for i,c in enumerate(s):
        if c=='"':quoted=not quoted
        if c=="," and not quoted:return s[:i],s[i+1:]
    return s,""

def channel(url,name="",group=""):
    path=urlsplit(url).path.lower()
    kind="hls" if path.endswith((".m3u8",".m3u")) else "ts" if path.endswith((".ts",".m2ts",".flv")) else "native" if path.endswith((".mp4",".webm",".ogg",".ogv",".m4v")) else "auto"
    if stream_path(url):kind="tvh"
    return {"id":hashlib.sha256(url.encode()).hexdigest()[:24],"name":clean(name,140) or urlsplit(url).hostname,"group":clean(group,100) or "Bez grupy","url":url,"kind":kind}

def parse_playlist(text,base=None):
    if not isinstance(text,str) or len(text.encode("utf-8"))>MAX_BYTES:raise ValueError("Playlista ma ponad 2 MB")
    if base:base=validated_url(base)
    lines=text.lstrip("\ufeff").splitlines()
    if not lines:raise ValueError("Playlista jest pusta")
    if not any(line.strip().startswith("#EXTM3U") for line in lines[:3]):
        # Basic M3U files may omit the extended header, but must contain only URLs/comments.
        entries=[line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]
        if not entries:raise ValueError("Nie jest to playlista M3U/M3U8")
        try:
            for entry in entries:validated_url(entry)
        except ValueError:raise ValueError("Nie jest to playlista M3U/M3U8") from None
    # A direct HLS manifest is one station, not a list of its media segments.
    if any(line.strip().startswith("#EXT-X-") for line in lines):
        if not base:raise ValueError("Plik zawiera manifest HLS. Podaj URL manifestu zamiast pliku.")
        item=channel(base,"Strumień HLS","HLS");item["kind"]="hls"
        return [item],0
    result=[];seen=set();name="";group="";skipped=0
    for raw in lines:
        line=raw.strip()
        if not line:continue
        if line.startswith("#EXTINF:"):
            m,name=split_metadata(line[8:]);name=name.strip() or attr(m,"tvg-name")
            group=attr(m,"group-title");continue
        if line.startswith("#EXTGRP:"):group=line[8:].strip();continue
        if line.startswith("#"):continue
        try:
            u=validated_url(line,base)
            if u in seen:continue
            if len(result)>=MAX_CHANNELS:skipped+=1;continue
            seen.add(u);result.append(channel(u,name,group))
        except ValueError:skipped+=1
        finally:name="";group=""
    if not result:raise ValueError("Nie znaleziono kanałów HTTP/HTTPS. Lokalne pliki muszą mieć pełne adresy strumieni.")
    return result,skipped

def global_address(address):
    ip=ipaddress.ip_address(address)
    if ip.version==6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.scope_id or ip not in ipaddress.ip_network("2000::/3")):return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_loopback and not ip.is_link_local

def resolve_public(host,port,blocked=()):
    if host.lower().rstrip(".") in {str(x).lower().rstrip(".") for x in blocked if x}:raise ValueError("Adres własnej bramy nie jest dozwolony")
    try:
        rows=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
        addresses=list(dict.fromkeys(row[4][0] for row in rows))
        if not addresses or any(not global_address(a) or a in blocked for a in addresses):raise ValueError()
    except (OSError,ValueError):raise ValueError("Import URL wymaga publicznego adresu; dla LAN pobierz plik M3U") from None
    return sorted(addresses,key=lambda a:ipaddress.ip_address(a).version)

class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self,host,port,address,timeout):
        super().__init__(host,port,timeout=timeout);self.address=address
    def connect(self):self.sock=socket.create_connection((self.address,self.port),self.timeout)

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,port,address,timeout):
        super().__init__(host,port,timeout=timeout,context=ssl.create_default_context());self.address=address
    def connect(self):
        raw=socket.create_connection((self.address,self.port),self.timeout)
        try:self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:raw.close();raise

def fetch_public_playlist(raw_url,blocked=()):
    url=validated_url(raw_url);deadline=time.monotonic()+TIMEOUT
    for _ in range(4):
        p=urlsplit(url);port=p.port or (443 if p.scheme=="https" else 80)
        addresses=resolve_public(p.hostname,port,blocked)
        remaining=deadline-time.monotonic()
        if remaining<=0:raise ValueError("Przekroczono czas pobierania playlisty")
        cls=PinnedHTTPS if p.scheme=="https" else PinnedHTTP
        conn=cls(p.hostname,port,addresses[0],max(.1,remaining))
        try:
            target=(p.path or "/")+("?" + p.query if p.query else "")
            conn.request("GET",target,headers={"User-Agent":"MeshAlertHub IPTV","Accept":"application/x-mpegURL, application/vnd.apple.mpegurl, text/plain, */*;q=0.1","Accept-Encoding":"identity","Connection":"close"})
            response=conn.getresponse()
            if response.status in (301,302,303,307,308):
                location=response.getheader("Location")
                if not location:raise ValueError("Błędne przekierowanie playlisty")
                new=validated_url(location,url)
                if p.scheme=="https" and urlsplit(new).scheme!="https":raise ValueError("Przekierowanie HTTPS do HTTP odrzucone")
                url=new;continue
            if response.status!=200:raise ValueError(f"Serwer playlisty odpowiedział HTTP {response.status}")
            if response.getheader("Content-Encoding","identity").lower() not in ("","identity"):raise ValueError("Nieobsługiwane kodowanie playlisty")
            size=response.getheader("Content-Length")
            if size and int(size)>MAX_BYTES:raise ValueError("Playlista ma ponad 2 MB")
            parts=[];total=0
            while True:
                if time.monotonic()>=deadline:raise ValueError("Przekroczono czas pobierania playlisty")
                chunk=response.read1(min(65536,MAX_BYTES+1-total))
                if not chunk:break
                total+=len(chunk)
                if total>MAX_BYTES:raise ValueError("Playlista ma ponad 2 MB")
                parts.append(chunk)
            return b"".join(parts).decode("utf-8-sig",errors="replace"),url
        except (OSError,http.client.HTTPException,UnicodeError):raise ValueError("Nie udało się pobrać playlisty z dostawcy. Pobierz plik i zaimportuj ręcznie.") from None
        finally:conn.close()
    raise ValueError("Za dużo przekierowań playlisty")

class IPTVStore:
    def __init__(self,path):
        self.path=Path(path);self.last_fetch=-TIMEOUT
    def _read(self):
        if not self.path.exists():return {"name":"","channels":[],"updated":None}
        try:return json.loads(self.path.read_text())
        except (OSError,ValueError):raise ValueError("Nie udało się odczytać zapisanej playlisty")
    @staticmethod
    def view(data):
        result={**{k:v for k,v in data.items() if k!="source_url"},"can_refresh":bool(data.get("source_url"))}
        result["channels"]=[{**row,"kind":"tvh"} if stream_path(row.get("url")) else row for row in result.get("channels",[])]
        return result
    def get(self):return self.view(self._read())
    def write(self,data):
        tmp=None
        try:
            with NamedTemporaryFile(mode="w",dir=self.path.parent,prefix=".iptv-",delete=False) as f:
                tmp=Path(f.name);os.fchmod(f.fileno(),0o600);json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
        finally:
            if tmp and tmp.exists():tmp.unlink()
        return self.view(data)
    def import_list(self,payload,blocked=()):
        source=payload.get("source")
        original=None
        if source=="refresh":
            old=self._read()
            if not old.get("source_url"):raise ValueError("Brak zapisanej playlisty URL")
            payload={"source":"url","url":old["source_url"],"name":old.get("name","")}
            source="url"
        if source=="url":
            original=validated_url(payload.get("url"))
            now=time.monotonic()
            if now-self.last_fetch<TIMEOUT:raise ValueError("Odczekaj 10 sekund przed pobieraniem kolejnej playlisty")
            self.last_fetch=now
            text,base=fetch_tvh_playlist(original) if playlist_allowed(original) else fetch_public_playlist(original,blocked)
        elif source=="file":text=payload.get("text");base=None
        elif source=="stream":
            url=validated_url(payload.get("url"))
            item=channel(url,payload.get("name") if isinstance(payload.get("name"),str) else "")
            name=clean(payload.get("name",""),100) if isinstance(payload.get("name"),str) else ""
            return self.write({"name":name or "Strumień IPTV","channels":[item],"updated":int(time.time()),"skipped":0})
        else:raise ValueError("Wybierz źródło playlisty")
        items,skipped=parse_playlist(text,base)
        if original and playlist_allowed(original):
            kept=[item for item in items if stream_path(item["url"])]
            skipped+=len(items)-len(kept);items=kept
            if not items:raise ValueError("Lista Tvheadend nie zawiera dozwolonych strumieni z tego hosta")
        name=payload.get("name")
        name=clean(name,100) if isinstance(name,str) else ""
        data={"name":name or "Playlista IPTV","channels":items,"updated":int(time.time()),"skipped":skipped}
        if original:
            data["source_url"]=original
            if len(items)==1 and items[0]["group"]=="HLS" and items[0]["name"]=="Strumień HLS":
                # Keep the stable original URL rather than a potentially expiring redirect.
                items[0]["url"]=original;items[0]["id"]=hashlib.sha256(original.encode()).hexdigest()[:24]
        return self.write(data)
    def tvh_path(self,channel_id):
        if not isinstance(channel_id,str) or not re.fullmatch(r"[a-f0-9]{24}",channel_id):raise ValueError("Nieprawidłowy kanał")
        for item in self._read().get("channels",[]):
            if item.get("id")==channel_id:
                path=stream_path(item.get("url"))
                if path:return path
        raise ValueError("Kanał nie należy do skonfigurowanego Tvheadend")
    def clear(self):return self.write({"name":"","channels":[],"updated":None})
