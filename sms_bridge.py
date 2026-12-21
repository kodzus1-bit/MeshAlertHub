#!/usr/bin/env python3
"""Optional read-only ModemManager importer; never sends or deletes SMS."""
import grp
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from datetime import timedelta
from bot import AREAS, clean, digest, dt, now, norm
from region_profile import load_profile
from sources import Bulletin

SPOOL=Path("/var/lib/mesh-alert-hub-sms")

def lookup(data,*paths):
    for path in paths:
        if path in data:
            return data[path]
        value=data
        for key in path.split("."):
            if not isinstance(value,dict) or key not in value:
                break
            value=value[key]
        else:
            return value
    return None

def sms_paths(data):
    paths=lookup(data,"modem.messaging.sms")
    if paths in (None, "--"):
        raise ValueError("Brak pola listy SMS")
    if not isinstance(paths,list):
        raise ValueError("Nieznany format listy SMS")
    return [p for p in paths if isinstance(p,str) and re.fullmatch(r"/org/freedesktop/ModemManager1/SMS/\d+",p)]

def eligible(data,senders,location,current=None,areas=None):
    areas=AREAS if areas is None else areas
    current=current or now()
    if location not in areas:
        raise ValueError("SMS_LOCATION musi być kodem miejscowości/powiatu odbioru")
    if lookup(data,"sms.properties.state")!="received":
        return None
    sender=lookup(data,"sms.content.number")
    if not isinstance(sender,str) or sender not in senders:
        return None
    text=lookup(data,"sms.content.text")
    if not isinstance(text,str) or not text.strip() or len(text.encode())>1000:
        return None
    # Reject ordinary messages even if the configured sender identifier matches.
    if not re.match(r"^(uwaga|pogoda|alert rcb|cwiczenia)\b",norm(clean(text))):
        return None
    if re.search(r"\b(?:cwiczenia|trening|test syren)\b",norm(text)):
        return None
    stamp=lookup(data,"sms.properties.timestamp")
    try:
        # Modem timestamp must carry timezone, not guessed local time.
        if not isinstance(stamp,str) or not re.search(r"(?:Z|[+-]\d\d(?::?\d\d)?)$",stamp):
            return None
        start=dt(stamp)
    except (ValueError,TypeError):
        return None
    end=start+timedelta(hours=2)
    if start>current or end<=current:
        return None
    return Bulletin("RCB SMS (niezweryfikowany)", "odbiór SIM: "+areas[location]+" (nie zasięg alertu)",
                    "SMS",start,end,clean(text))

def mmcli(*args):
    r=subprocess.run(["/usr/bin/mmcli",*args,"-J"],capture_output=True,timeout=25,check=True)
    return json.loads(r.stdout)

def atomic_json(path,record):
    # root-owned spool, read-only for alertbot; do not write to bot-owned inbox as root
    gid=grp.getgrnam("alertbot").gr_gid
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False,suffix=".tmp") as f:
        os.fchown(f.fileno(),0,gid)
        os.fchmod(f.fileno(),0o640)
        json.dump(record,f,ensure_ascii=False)
        f.flush();os.fsync(f.fileno())
    os.replace(f.name,path)

def main():
    if os.getenv("SMS_ACCEPT_UNVERIFIED","0")!="1":
        raise SystemExit("SMS nie włączone; ustaw SMS_ACCEPT_UNVERIFIED=1")
    senders={s.strip() for s in os.getenv("SMS_ALLOW_SENDERS","").split(",") if s.strip()}
    location=os.getenv("SMS_LOCATION","")
    modem=os.getenv("SMS_MODEM","")
    profile=load_profile(os.getenv("REGION_PROFILE","/var/lib/mesh-alert-hub/region.json"))
    areas=profile.counties.copy()
    if not areas and profile.province and re.fullmatch(profile.province+r"\d{2}",location) and not location.endswith("00"):areas[location]="TERYT "+location
    if not senders or location not in areas or not re.fullmatch(r"\d+|/org/freedesktop/ModemManager1/Modem/\d+",modem):
        raise SystemExit("Ustaw SMS_MODEM, SMS_ALLOW_SENDERS i SMS_LOCATION")
    st=SPOOL.stat()
    if st.st_uid!=0 or st.st_mode & 0o022 or SPOOL.is_symlink():
        raise SystemExit("Skrzynka SMS musi należeć do root i nie być zapisywalna przez grupę/innych")
    paths=sms_paths(mmcli("-m",modem,"--messaging-list-sms"))
    current=now()
    count=0
    for p in paths:
        try:
            a=eligible(mmcli("-s",p),senders,location,current,areas)
            if a:
                atomic_json(SPOOL/(a.key+".json"),{"source":a.source,"area":a.area,"title":a.title,
                    "start":a.start.isoformat(),"end":a.end.isoformat(),"detail":a.detail})
                count+=1
        except (ValueError,subprocess.SubprocessError,KeyError):
            raise SystemExit("Błąd odczytu SMS; nie zapisano statusu") from None
    for p in SPOOL.glob("*.json"):
        if p.name=="status.json":
            continue
        try:
            if dt(json.loads(p.read_text())["end"])<=current:
                p.unlink()
        except (ValueError,KeyError,OSError):
            pass
    atomic_json(SPOOL/"status.json",{"checked":current.isoformat()})
    print("Odczyt SMS zakończony. Pasujących świeżych:",count)

if __name__=="__main__":
    main()
