"""Publish a strict read-only snapshot for an independent static web server."""
import asyncio
import logging
import os
import time
from pathlib import Path
from journal_reader import atomic_json
from webprefs import public_appearance
PATH=Path("/run/mesh-alert-hub-public/status.json")

def filtered(value):
    keys=("radio","uptime","temperature","battery_v","updated_at")
    out={key:value.get(key) for key in keys}
    out["sources"]=[{k:s.get(k) for k in ("label","state","count")} for s in value.get("sources",[]) if s.get("label") in ("IMGW meteorologiczne","IMGW hydrologiczne","IMGW – meteorologiczne","IMGW – hydrologiczne","RSO – województwo z profilu","RCB gov.pl","RCB – gov.pl")]
    out["appearance"]=public_appearance(value.get("appearance"))
    return out

async def publish(panel,path=PATH):
    if os.getenv("WEB_GATEWAY_ENABLED","0")!="1" or os.getenv("WEB_PUBLIC_STATUS","1")!="1":
        try:path.unlink()
        except FileNotFoundError:pass
        except OSError:logging.getLogger("alertbot").warning("Nie udało się usunąć migawki publicznej")
        return
    while True:
        try:atomic_json(path,filtered(await panel.public_snapshot()),0o644)
        except (OSError,ValueError,TypeError):logging.getLogger("alertbot").warning("Nie zapisano migawki publicznej")
        await asyncio.sleep(10)
