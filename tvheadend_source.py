"""One explicitly authorized private IPTV server; no arbitrary LAN fetches."""
import http.client
import re
import time
from urllib.parse import urlsplit

TVH_HOST="192.168.88.39"
TVH_PORT=9981
TVH_BASE=f"http://{TVH_HOST}:{TVH_PORT}"
TVH_PLAYLIST=TVH_BASE+"/playlist/channels"
PLAYLIST_MAX=2*1024*1024

def playlist_allowed(url):
    return url in (TVH_PLAYLIST,TVH_PLAYLIST+"?profile=pass")

def stream_path(url):
    """Return canonical MPEG-TS path only for the configured TVH server."""
    if not isinstance(url,str):return None
    try:
        p=urlsplit(url)
        if p.scheme!="http" or p.netloc!=f"{TVH_HOST}:{TVH_PORT}" or p.fragment or p.query not in ("","profile=pass"):return None
        m=re.fullmatch(r"/stream/channelid/([0-9]{1,10})",p.path)
        if m and int(m[1])<=4294967295:return "/stream/channelid/"+str(int(m[1]))+"?profile=pass"
        m=re.fullmatch(r"/stream/channel/([a-fA-F0-9]{32})",p.path)
        if m:return "/stream/channel/"+m[1].lower()+"?profile=pass"
    except ValueError:pass
    return None

def open_tvh(path,timeout=8):
    if path not in ("/playlist/channels","/playlist/channels?profile=pass") and not stream_path(TVH_BASE+path):
        raise ValueError("Niedozwolona ścieżka Tvheadend")
    conn=http.client.HTTPConnection(TVH_HOST,TVH_PORT,timeout=timeout)
    try:
        conn.request("GET",path,headers={"User-Agent":"MeshAlertHub TVHeadend","Accept-Encoding":"identity","Connection":"close"})
        response=conn.getresponse()
        if response.status!=200:raise ValueError(f"Tvheadend HTTP {response.status} (bez przekierowań)")
        if response.getheader("Content-Encoding","identity").lower() not in ("","identity"):raise ValueError("Nieobsługiwane kodowanie Tvheadend")
        return conn,response
    except BaseException:
        conn.close();raise

def fetch_tvh_playlist(url):
    if not playlist_allowed(url):raise ValueError("Dozwolony jest tylko skonfigurowany adres playlisty Tvheadend")
    conn=None
    try:
        conn,r=open_tvh(url[len(TVH_BASE):])
        data=bytearray();deadline=time.monotonic()+10
        while True:
            if time.monotonic()>deadline:raise ValueError("Przekroczono czas pobierania Tvheadend")
            chunk=r.read1(min(65536,PLAYLIST_MAX+1-len(data)))
            if not chunk:break
            data.extend(chunk)
            if len(data)>PLAYLIST_MAX:raise ValueError("Playlista Tvheadend przekracza 2 MB")
        return data.decode("utf-8-sig",errors="replace"),url
    except (OSError,http.client.HTTPException):
        raise ValueError("Brak połączenia z Tvheadend. Sprawdź trasę WireGuard do 192.168.88.39:9981.") from None
    finally:
        if conn:conn.close()
