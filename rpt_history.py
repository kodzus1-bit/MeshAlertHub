"""Bounded 24h remote telemetry samples and explicit polling configuration."""
import json
import logging
import math
import os
import re
import sqlite3
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from contextlib import contextmanager,closing

def valid_key(key):
    return isinstance(key,str) and re.fullmatch(r"[a-fA-F0-9]{64}",key) is not None

def validate_schedule(values):
    if not isinstance(values,dict) or len(values)>8:raise ValueError("Maks. 8 monitorowanych RPT")
    result={}
    for key,v in values.items():
        if not valid_key(key) or not isinstance(v,dict) or set(v)!={"minutes","mode"}:
            raise ValueError("Nieprawidłowy harmonogram")
        if type(v["minutes"]) is not int or not 5<=v["minutes"]<=1440 or v["mode"] not in ("status","telemetry","both"):
            raise ValueError("Interwał 5–1440 minut, status/telemetria/oba")
        result[key.lower()]=v
    return result

class Schedule:
    def __init__(self,state_dir):
        self.path=Path(state_dir)/"rpt-schedule.json"
        try:self.data=validate_schedule(json.loads(self.path.read_text()) if self.path.exists() else {})
        except (ValueError,OSError):
            self.data={};logging.getLogger("alertbot.rpt").warning("Nieprawidłowy harmonogram RPT; odpytywanie wyłączone")
    def save(self,data):
        data=validate_schedule(data);tmp=None
        try:
            with NamedTemporaryFile(mode="w",dir=self.path.parent,prefix=".rpt-schedule-",delete=False) as f:
                tmp=Path(f.name);os.fchmod(f.fileno(),0o600);json.dump(data,f);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path);self.data=data
        finally:
            if tmp and tmp.exists():tmp.unlink()

class TelemetryHistory:
    def __init__(self,state_dir):
        self.path=Path(state_dir)/"rpt-telemetry.sqlite"
    @contextmanager
    def connect(self):
        fd=os.open(self.path,os.O_CREAT|os.O_RDWR,0o600);os.close(fd)
        with closing(sqlite3.connect(self.path,timeout=.2)) as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("CREATE TABLE IF NOT EXISTS samples (key TEXT NOT NULL,name TEXT NOT NULL,metric TEXT NOT NULL,value REAL NOT NULL,stamp REAL NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS sample_key_time ON samples(key,stamp)")
            db.execute("CREATE INDEX IF NOT EXISTS sample_time ON samples(stamp)")
            with db:yield db
    def prune(self,db,now):
        db.execute("DELETE FROM samples WHERE stamp<=?",(now-86400,))
    def record(self,key,name,rows):
        if not valid_key(key):raise ValueError("Klucz RPT")
        now=time.time()
        with self.connect() as db:
            for r in rows:
                metric=r.get("name");v=r.get("value")
                if isinstance(metric,str) and len(metric)<=80 and type(v) in (float,int) and math.isfinite(v):
                    db.execute("INSERT INTO samples VALUES(?,?,?,?,?)",(key.lower(),str(name)[:80],metric,v,now))
            self.prune(db,now)
    def nodes(self):
        if not self.path.exists():return []
        with self.connect() as db:
            self.prune(db,time.time())
            return [{"key":k,"name":n} for k,n in db.execute("SELECT key,name FROM samples GROUP BY key ORDER BY name")]
    def query(self,key):
        if not valid_key(key):raise ValueError("Wybierz repeater")
        now=time.time()
        if not self.path.exists():return {"from":now-86400,"to":now,"series":[]}
        with self.connect() as db:
            self.prune(db,now)
            series={}
            for metric,val,stamp in db.execute("SELECT metric,value,stamp FROM samples WHERE key=? ORDER BY stamp",(key.lower(),)):
                if metric=="bat":category="battery";val=val/1000;unit="V"
                elif metric.lower().startswith("temperature"):category="temperature";unit="°C"
                elif metric.lower().startswith("voltage"):category="voltage";unit="V"
                else:continue
                k=(metric,category,unit);series.setdefault(k,[]).append([stamp,val])
            return {"from":now-86400,"to":now,"series":[{"name":k[0],"category":k[1],"unit":k[2],"points":v[-2000:]} for k,v in series.items()]}
    def maintenance(self):
        if self.path.exists():
            with self.connect() as db:self.prune(db,time.time())
