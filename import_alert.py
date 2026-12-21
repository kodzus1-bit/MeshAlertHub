#!/usr/bin/env python3
"""Local trusted import; run as alertbot. No public HTTP endpoint."""
import argparse
import json
import os
from pathlib import Path
import tempfile
from bot import parse_import
from region_profile import load_profile

p=argparse.ArgumentParser()
p.add_argument("source",choices=["RCB","RSO"])
p.add_argument("--teryt",nargs="+",required=True)
p.add_argument("--issued",required=True,help="ISO 8601")
p.add_argument("--expires",required=True,help="ISO 8601")
p.add_argument("--text",required=True)
p.add_argument("--test",action="store_true")
p.add_argument("--inbox",default="/var/lib/mesh-alert-hub/inbox")
p.add_argument("--profile",default=os.getenv("REGION_PROFILE"))
a=p.parse_args()
record={k:getattr(a,k) for k in ("source","teryt","issued","expires","text","test")}
alert=parse_import(record,profile=load_profile(a.profile or Path(a.inbox).parent/"region.json"))
if alert is None:
    p.error("Komunikat wygasł lub nie dotyczy obszaru")
directory=Path(a.inbox)
directory.mkdir(parents=True,exist_ok=True)
with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=directory,suffix=".tmp",delete=False) as f:
    json.dump(record,f,ensure_ascii=False)
    f.flush()
    os.fsync(f.fileno())
os.replace(f.name,directory/(alert.key+".json"))
print("Dodano do skrzynki:",alert.key+".json")
