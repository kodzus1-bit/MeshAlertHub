"""Install/migrate LAN configuration. Called by root installer, not HTTP server."""
from pathlib import Path
import os
import re
import secrets
import sys
import tempfile

def migrate(path,reset=False):
    old=path.read_text().splitlines() if path.exists() else []
    values={}
    for line in old:
        match=re.match(r"^\s*(WEB_[A-Z0-9_]+)\s*=\s*(.*?)\s*$",line)
        if match:values[match[1]]=match[2]
    first="WEB_SETUP_CODE" not in values
    if first or reset:values["WEB_SETUP_CODE"]=secrets.token_urlsafe(32)
    values.pop("WEB_PASSWORD",None)
    values.setdefault("WEB_ENABLED","1")
    if first:values["WEB_BIND"]="0.0.0.0"
    values.setdefault("WEB_BIND","0.0.0.0")
    values.setdefault("WEB_PORT","8080")
    values.setdefault("WEB_PUBLIC_STATUS","1")
    values.setdefault("WEB_GATEWAY_ENABLED","0")
    values.setdefault("WEB_TLS_ENABLED","0")
    values.setdefault("WEB_TLS_CERT","/etc/mesh-alert-hub-tls/server.crt")
    values.setdefault("WEB_TLS_KEY","/etc/mesh-alert-hub-tls/server.key")
    values.setdefault("WEB_ALLOWED_NETWORKS","127.0.0.0/8")
    keep=[line for line in old if not re.match(r"^\s*WEB_[A-Z0-9_]+\s*=",line)]
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        os.fchmod(f.fileno(),0o600)
        f.write("\n".join(keep+[f"{key}={value}" for key,value in values.items()])+"\n")
    try:os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()

if __name__=="__main__":
    migrate(Path("/etc/mesh-alert-hub-web.env"),"--reset" in sys.argv)
