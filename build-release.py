#!/usr/bin/env python3
"""Build a release from the explicit distribution manifest, not live local state."""
from pathlib import Path, PurePosixPath
import hashlib
import re
import sys
import zipfile

ROOT=Path(__file__).resolve().parent
version=(ROOT/"VERSION").read_text().strip()
if not re.fullmatch(r"v\d+\.\d+\.\d+",version): raise SystemExit("Bad VERSION")
output=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT/"dist"
output.mkdir(parents=True,exist_ok=True)
manifest=(ROOT/"release-files.txt").read_text().splitlines()
paths=[]
for raw in manifest:
    if not raw or raw.startswith("#"): continue
    p=PurePosixPath(raw)
    if p.is_absolute() or any(x in (".","..") for x in p.parts) or "\\" in raw or str(p)!=raw or raw in paths:
        raise SystemExit("Bad manifest path")
    f=ROOT/p
    if not f.is_file() or f.is_symlink() or f.resolve()!=f:
        raise SystemExit("Missing or linked distribution file: "+raw)
    if f.suffix.lower() in (".p12",".pem",".key",".db",".sqlite",".sqlite3",".gpg",".apk"):
        raise SystemExit("Sensitive/binary file not permitted in distribution manifest: "+raw)
    if f.name.endswith(".env") and f.name not in ("config.env","sms.env"):
        raise SystemExit("Local environment file not permitted: "+raw)
    paths.append(raw)
dest=output/f"MeshAlertHub-{version}.zip"
with zipfile.ZipFile(dest,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for rel in sorted(paths): z.write(ROOT/rel,f"MeshAlertHub-{version}/{rel}")
with zipfile.ZipFile(dest) as z:
    if z.testzip() is not None: raise SystemExit("Invalid ZIP")
digest=hashlib.sha256(dest.read_bytes()).hexdigest()
(output/"SHA256SUMS.txt").write_text(f"{digest}  {dest.name}\n",encoding="ascii")
print(dest)
print(output/"SHA256SUMS.txt")
