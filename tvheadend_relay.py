"""One private, authenticated HLS session for the explicitly configured Tvheadend.
The HTTP source is fixed and redirects are refused. FFmpeg only receives a TS
pipe and writes short-lived HLS files; it never receives an arbitrary URL.
"""
import os
import re
import secrets
import select
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from tvheadend_source import open_tvh, stream_path, TVH_BASE

IDLE=35
MAX_START=45
MAX_LIFE=4*3600
MAX_SEGMENT=16*1024*1024
MAX_DISK=96*1024*1024
SEGMENT=re.compile(r"seg[0-9]{8}\.ts")

def ffmpeg_args(binary,folder,mode):
    args=[binary,"-hide_banner","-loglevel","error","-nostdin","-protocol_whitelist","pipe,file","-f","mpegts","-i","pipe:0","-map","0:v:0?","-map","0:a:0?"]
    if mode=="h264":
        args += ["-c:v","libx264","-preset","veryfast","-tune","zerolatency","-crf","25","-vf","scale=-2:720","-pix_fmt","yuv420p","-threads","2","-force_key_frames","expr:gte(t,n_forced*3)"]
    else:args += ["-c:v","copy"]
    args += ["-c:a","aac","-b:a","128k","-ac","2","-sn","-dn","-f","hls","-hls_time","3","-hls_list_size","5","-hls_delete_threshold","2","-hls_flags","delete_segments+temp_file+omit_endlist","-hls_segment_filename",str(folder/"seg%08d.ts"),str(folder/"index.m3u8")]
    return args

class Session:
    def __init__(self,owner,path,mode,binary,temp_root=None):
        self.owner=owner;self.path=path;self.mode=mode;self.binary=binary;self.temp_root=temp_root
        self.token=secrets.token_hex(16);self.cancel=threading.Event()
        self.start_at=self.last=time.monotonic();self.ready=False;self.done=False;self.error=None;self.folder=None;self.proc=None
        self.thread=threading.Thread(target=self.worker,name="tvheadend-hls",daemon=True)
    def expired(self):
        now=time.monotonic()
        return self.cancel.is_set() or now-self.last>IDLE or now-self.start_at>MAX_LIFE
    def check(self):
        if self.expired():return False
        if not self.ready and time.monotonic()-self.start_at>MAX_START:raise ValueError("Nie uzyskano pierwszych segmentów HLS z Tvheadend")
        return True
    def stop(self):
        self.cancel.set()
        p=self.proc
        if p and p.poll() is None:
            try:p.terminate()
            except OSError:pass
    def worker(self):
        conn=None;response=None;proc=None;tmp=None
        try:
            tmp=tempfile.TemporaryDirectory(prefix="alertbot-tvh-",dir=self.temp_root)
            self.folder=Path(tmp.name)
            if self.expired():return
            conn,response=open_tvh(self.path,timeout=8)
            if self.expired():return
            proc=subprocess.Popen(ffmpeg_args(self.binary,self.folder,self.mode),stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,bufsize=0)
            self.proc=proc
            fd=proc.stdin.fileno();os.set_blocking(fd,False)
            last_disk=0
            while self.check():
                if proc.poll() is not None:raise ValueError("FFmpeg zakończył odbiór. Sprawdź sygnał Tvheadend lub tryb H.264.")
                chunk=response.read1(65536)
                if not chunk:raise ValueError("Tvheadend zakończył transmisję")
                pending=memoryview(chunk)
                while pending and self.check():
                    if proc.poll() is not None:raise ValueError("FFmpeg nie mógł przetworzyć strumienia")
                    if select.select([], [fd], [], .4)[1]:
                        try:pending=pending[os.write(fd,pending):]
                        except BlockingIOError:pass
                now=time.monotonic()
                if now-last_disk>0.8:
                    last_disk=now
                    self.ready=(self.folder/"index.m3u8").is_file()
                    size=0
                    for p in self.folder.iterdir():
                        try:size+=p.stat().st_size
                        except FileNotFoundError:pass # FFmpeg rotates old segments.
                    if size>MAX_DISK:
                        raise ValueError("Przekroczono limit bufora telewizji")
        except Exception as exc:
            if not self.cancel.is_set():
                self.error=str(exc)[:150] if isinstance(exc,ValueError) else "Przerwano połączenie z Tvheadend lub procesem FFmpeg"
        finally:
            self.ready=False;self.done=True
            if response:
                try:response.close()
                except OSError:pass
            if conn:
                try:conn.close()
                except OSError:pass
            if proc:
                if proc.poll() is None:
                    try:proc.terminate();proc.wait(timeout=2)
                    except (OSError,subprocess.TimeoutExpired):
                        try:proc.kill();proc.wait(timeout=2)
                        except (OSError,subprocess.TimeoutExpired):pass
                if proc.stdin:
                    try:proc.stdin.close()
                    except OSError:pass
            if tmp:tmp.cleanup()
    def state(self):
        return {"token":self.token,"ready":self.ready and not self.done and not self.cancel.is_set(),"done":self.done or self.cancel.is_set(),"error":self.error}
    def media(self,filename):
        if not self.ready or self.done or self.cancel.is_set() or self.folder is None:raise FileNotFoundError()
        if filename!="index.m3u8" and not SEGMENT.fullmatch(filename):raise ValueError("Niedozwolony plik")
        p=self.folder/filename
        limit=32768 if filename=="index.m3u8" else MAX_SEGMENT
        with p.open("rb") as f:body=f.read(limit+1)
        if len(body)>limit:raise ValueError("Przekroczono limit segmentu")
        if filename!="index.m3u8":return "video/mp2t",body
        lines=body.decode("utf-8").splitlines()
        if not lines or lines[0]!="#EXTM3U":raise ValueError("Błędny manifest")
        result=[]
        for line in lines:
            if line.startswith("#"):
                if "URI=" in line.upper():raise ValueError("Niedozwolone URI manifestu")
                result.append(line)
            elif line:
                if not SEGMENT.fullmatch(line):raise ValueError("Niedozwolony segment manifestu")
                result.append("/api/iptv/tvh/segment?token="+self.token+"&file="+line)
        return "application/vnd.apple.mpegurl",("\n".join(result)+"\n").encode()

class TVHRelay:
    def __init__(self,temp_root=None,binary=None):
        self.current=None;self.lock=threading.RLock();self.temp_root=temp_root;self.binary=binary
    def start(self,owner,path,mode):
        if not owner or stream_path(TVH_BASE+path)!=path or mode not in ("copy","h264"):raise ValueError("Niedozwolony strumień lub tryb")
        binary=self.binary or shutil.which("ffmpeg")
        if not binary:raise ValueError("Brakuje FFmpeg (apt-get install ffmpeg)")
        with self.lock:
            old=self.current
            if old and old.thread.is_alive():
                if old.owner!=owner and not old.expired():raise ValueError("Inne zalogowane urządzenie ogląda Tvheadend. Dostępny jeden strumień.")
                old.stop();old.thread.join(timeout=1.5)
                if old.thread.is_alive():raise ValueError("Poprzedni strumień jeszcze się zamyka. Odczekaj kilka sekund.")
            s=Session(owner,path,mode,binary,self.temp_root);self.current=s;s.thread.start();return s.state()
    def get(self,owner,token):
        if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{32}",token):raise ValueError("Nieprawidłowa sesja IPTV")
        with self.lock:
            s=self.current
            if not owner or not s or s.owner!=owner or s.token!=token:raise PermissionError("Brak dostępu do tej sesji TV")
            if s.expired():s.stop()
            else:s.last=time.monotonic()
            return s
    def state(self,owner,token):return self.get(owner,token).state()
    def media(self,owner,token,filename):return self.get(owner,token).media(filename)
    def stop(self,owner,token):
        self.get(owner,token).stop()
    def stop_owner(self,owner):
        with self.lock:
            if self.current and self.current.owner==owner:self.current.stop()
    def stop_all(self,join=False):
        with self.lock:
            s=self.current
            if s:s.stop()
        if join and s:s.thread.join(timeout=10)
