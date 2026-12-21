"""Read only the fixed bot unit; run in a separate journal-reader service."""
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

UNIT="mesh-alert-hub.service"
PATH=Path("/run/mesh-alert-hub-journal/entries.json")
LIMIT=250
COMMAND=["/usr/bin/journalctl","--unit="+UNIT,"--lines="+str(LIMIT),"--no-pager","--output=json","--output-fields=MESSAGE,PRIORITY,__REALTIME_TIMESTAMP"]

def atomic_json(path,value,mode):
    tmp=None
    try:
        with NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as f:
            tmp=Path(f.name);os.fchmod(f.fileno(),mode)
            json.dump(value,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp and tmp.exists():tmp.unlink()

def parse_entries(raw):
    rows=[]
    for line in raw.splitlines()[-LIMIT:]:
        try:
            r=json.loads(line)
            stamp=int(r["__REALTIME_TIMESTAMP"])/1_000_000
            level=int(r.get("PRIORITY",6))
            msg=r.get("MESSAGE","")
            if not isinstance(msg,str):msg="[wpis binarny lub za duży]"
            msg=msg[:3000]
            rows.append({"timestamp":stamp,"priority":max(0,min(7,level)),"message":msg})
        except (ValueError,TypeError,KeyError,OverflowError):continue
    return rows

def collect():
    p=subprocess.run(COMMAND,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8,check=True)
    return parse_entries(p.stdout)

def read_snapshot(path=PATH):
    try:
        with path.open("rb") as f:raw=f.read(4_000_001)
        if len(raw)>4_000_000:raise ValueError()
        data=json.loads(raw)
        if not isinstance(data,dict) or not 0<=time.time()-float(data["updated_at"])<=30 or not isinstance(data["entries"],list):
            raise ValueError()
        return {"available":bool(data["available"]),"updated_at":data["updated_at"],"entries":data["entries"][-LIMIT:]}
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        return {"available":False,"updated_at":None,"entries":[]}

def main():
    while True:
        try:rows=collect();available=True
        except (OSError,subprocess.SubprocessError):rows=[];available=False
        atomic_json(PATH,{"updated_at":time.time(),"available":available,"entries":rows},0o640)
        time.sleep(3)

if __name__=="__main__":main()
