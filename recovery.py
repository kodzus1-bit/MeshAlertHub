#!/usr/bin/env python3
"""Offline recovery utility for a dedicated MeshAlertHub Debian VM.
Backups contain private credentials; GnuPG encrypts the streamed archive.
Restore is restricted to a freshly installed, stopped bot; never writes networks or Nginx config.
"""
import argparse
import contextlib
import datetime as dt
import getpass
import grp
import io
import json
import os
import posixpath
import pwd
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath

VERSION=1
APP="MeshAlertHub"
STATE="var/lib/mesh-alert-hub"
SMS="var/lib/mesh-alert-hub-sms"
ENV="etc/mesh-alert-hub.env"
WEBENV="etc/mesh-alert-hub-web.env"
SMSENV="etc/mesh-alert-hub-sms.env"
TLS="etc/mesh-alert-hub-tls"
GW="etc/mesh-alert-hub-gateway"
DEVICE="etc/mesh-alert-hub-device-ca"
LE="etc/letsencrypt"
LINEAGE="mesh-alert-hub-ip"
PROGRAM="opt/mesh-alert-hub"
PUBLIC="var/www/mesh-alert-hub-public"
UNIT="mesh-alert-hub.service"
SMST="mesh-alert-hub-sms.timer"
SMSS="mesh-alert-hub-sms.service"
ACMET="mesh-alert-hub-acme.timer"
ACMES="mesh-alert-hub-acme.service"
UNITS=(UNIT,SMST,SMSS,ACMET,ACMES,"mesh-alert-hub-journal.service")
TREE=(STATE,SMS,TLS,GW,DEVICE,LE+"/accounts",LE+"/archive/"+LINEAGE,LE+"/live/"+LINEAGE,PUBLIC,"etc/network/interfaces.d")
FILES=(ENV,WEBENV,SMSENV,LE+"/renewal/"+LINEAGE+".conf","etc/nginx/sites-available/mesh-alert-hub-gateway","etc/nginx/conf.d/mesh-alert-hub-gateway.conf","etc/network/interfaces","etc/resolv.conf.head","etc/resolv.conf.tail","etc/hostname","etc/hosts",*("etc/systemd/system/"+u for u in UNITS))
MAX_SIZE=32*1024**3
MAX_MEMBERS=100000

def env_values(path):
    out={}
    for line in path.read_text().splitlines():
        m=re.fullmatch(r"\s*([A-Z_0-9]+)\s*=\s*(.*?)\s*",line)
        if m:out[m[1]]=m[2].strip("\\\"'")
    return out

def update_env(path,updates,remove=()):
    keys=set(updates)|set(remove)
    lines=[line for line in path.read_text().splitlines() if not any(re.match(r"^\s*"+k+r"\s*=",line) for k in keys)]
    lines.extend(k+"="+v for k,v in updates.items())
    path.write_text("\n".join(lines)+"\n")

def allowed(rel):
    return rel in FILES or any(rel==x or rel.startswith(x+"/") for x in TREE) or (rel.startswith(PROGRAM+"/") and "/" not in rel[len(PROGRAM)+1:] and not rel[len(PROGRAM)+1:].startswith("."))

def safe_symlink(name,target):
    # Certbot's standard relative links, e.g. ../../archive/mesh-alert-hub-ip/fullchain1.pem
    live=LE+"/live/"+LINEAGE+"/"
    if not name.startswith(live) or "/" in name[len(live):] or target.startswith("/"):return False
    dest=posixpath.normpath(posixpath.join(posixpath.dirname(name),target))
    stem=PurePosixPath(name).stem
    return (stem in ("cert","chain","fullchain","privkey") and name==live+stem+".pem"
            and bool(re.fullmatch(re.escape(LE+"/archive/"+LINEAGE+"/"+stem)+r"[0-9]+\.pem",dest)))

def add_bytes(tar,name,content):
    info=tarfile.TarInfo(name);info.size=len(content);info.mode=0o600;info.mtime=int(time.time())
    tar.addfile(info,io.BytesIO(content))

def source_entries(root):
    paths=[root/x for x in (*TREE,*FILES) if (root/x).exists() or (root/x).is_symlink()]
    prog=root/PROGRAM
    if prog.is_dir():paths += [p for p in sorted(prog.iterdir()) if p.is_file() and not p.name.startswith(".") and not p.is_symlink() and p.suffix not in (".pyc",".pyo")]
    seen=set()
    def visit(path):
        rel=path.relative_to(root).as_posix()
        if rel in seen:return
        seen.add(rel)
        if not allowed(rel):raise ValueError("Nieoczekiwana ścieżka w kopii")
        if path.is_symlink():
            if safe_symlink(rel,os.readlink(path)):yield path
            else:
                # Reject symlinks in application/credential state instead of following them.
                if rel.startswith(("etc/network/","etc/systemd/")):return
                raise ValueError("Nieobsługiwane dowiązanie w kopii: "+rel)
        elif path.is_dir():
            yield path
            for child in sorted(path.iterdir()):yield from visit(child)
        elif path.is_file():yield path
        else:raise ValueError("Nieobsługiwany rodzaj pliku: "+rel)
    for p in paths:yield from visit(p)

def app_version(root):
    s=(root/PROGRAM/"webpanel.py").read_text()
    m=re.search(r'["\']version["\']\s*:\s*["\']([23]\.\d+(?:\.\d+)?)["\']',s)
    return m.group(1) if m else "unknown"

def make_archive(root,stream,active=None):
    if not all((root/p).is_file() for p in (ENV,WEBENV,PROGRAM+"/webpanel.py")) or not (root/STATE).is_dir():
        raise ValueError("Nie znaleziono kompletnej instalacji bota")
    e=env_values(root/ENV)
    if e.get("STATE_DIR","/"+STATE)!="/"+STATE or e.get("SMS_DIR","/"+SMS)!="/"+SMS:
        raise ValueError("Pakiet awaryjny obsługuje standardowe STATE_DIR i SMS_DIR; niestandardowe skopiuj osobno.")
    ver=app_version(root)
    if ver not in ("2.19","2.20","2.21","2.22","2.23","2.24","2.25","2.26","2.27","2.27.1","2.27.2","2.27.3","2.27.4","2.27.5","3.0.0"):raise ValueError("Nieobsługiwana wersja zainstalowana: "+ver)
    manifest={"format":VERSION,"app":APP,"app_version":ver,"created":dt.datetime.now(dt.timezone.utc).isoformat(),"active_units":active or {}}
    with tarfile.open(fileobj=stream,mode="w|gz",format=tarfile.PAX_FORMAT) as tar:
        add_bytes(tar,"manifest.json",json.dumps(manifest,ensure_ascii=False).encode())
        total=0
        for count,path in enumerate(source_entries(root),start=1):
            if count>=MAX_MEMBERS-2:raise ValueError("Za wiele wpisów w kopii; użyj backupu VM")
            rel=path.relative_to(root).as_posix()
            info=tar.gettarinfo(str(path),"files/"+rel)
            if info.islnk():
                info.type=tarfile.REGTYPE;info.linkname="";info.size=path.stat().st_size
            if info.isfile():
                total+=info.size
                if total>MAX_SIZE:raise ValueError("Stan przekracza 32 GiB; użyj backupu VM")
                with path.open("rb") as f:tar.addfile(info,f)
            else:tar.addfile(info)
        # Snapshot actual resolver contents even if /etc/resolv.conf points to /run.
        resolver=root/"etc/resolv.conf"
        if resolver.is_file():add_bytes(tar,"resolver.txt",resolver.read_bytes()[:65536])

def unpack_archive(stream,stage):
    seen=set();links=[];total=0;manifest=None
    with tarfile.open(fileobj=stream,mode="r|gz") as tar:
        for i,m in enumerate(tar):
            if i>=MAX_MEMBERS:raise ValueError("Za wiele wpisów w kopii")
            n=m.name
            p=PurePosixPath(n)
            if n in seen or p.is_absolute() or ".." in p.parts or p.as_posix()!=n or "\\" in n:
                raise ValueError("Niebezpieczna lub powtórzona ścieżka archiwum")
            seen.add(n)
            if n in ("manifest.json","resolver.txt"):
                if not m.isfile() or not 0<=m.size<=65536:raise ValueError("Uszkodzone metadane")
                data=tar.extractfile(m).read()
                if n=="manifest.json":manifest=json.loads(data)
                else:(stage/n).write_bytes(data)
                continue
            if not n.startswith("files/") or not allowed(n[6:]):raise ValueError("Ścieżka poza dozwolonym zakresem")
            dst=stage/n
            if m.isdir():dst.mkdir(mode=0o700,parents=True,exist_ok=True);continue
            if m.issym():
                if not safe_symlink(n[6:],m.linkname):raise ValueError("Niedozwolone dowiązanie")
                links.append((dst,m.linkname));continue
            if not m.isfile() or m.size<0:raise ValueError("Nieobsługiwany typ pliku")
            total+=m.size
            if total>MAX_SIZE:raise ValueError("Kopia przekracza 32 GiB; użyj backupu VM")
            dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with dst.open("xb") as f:shutil.copyfileobj(tar.extractfile(m),f)
            dst.chmod(0o600)
        # Delaying symlinks until after all regular entries prevents symlink traversal.
        for dst,target in links:
            dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            resolved=(dst.parent/target).resolve()
            if not resolved.is_relative_to(stage/"files"/LE/"archive"/LINEAGE) or not resolved.is_file():
                raise ValueError("Niekompletne archiwum certyfikatu")
            dst.symlink_to(target)
    if not isinstance(manifest,dict) or manifest.get("format")!=VERSION or manifest.get("app")!=APP or manifest.get("app_version") not in ("2.19","2.20","2.21","2.22","2.23","2.24","2.25","2.26","2.27","2.27.1","2.27.2","2.27.3","2.27.4","2.27.5","3.0.0"):
        raise ValueError("Nieobsługiwany format lub wersja kopii")
    if not all((stage/"files"/p).is_file() for p in (ENV,WEBENV,PROGRAM+"/webpanel.py")) or not (stage/"files"/STATE).is_dir():
        raise ValueError("Niekompletna kopia stanu")
    return manifest

def password(confirm=False):
    if not sys.stdin.isatty():raise ValueError("Uruchom w interaktywnym terminalu (hasło nie może być argumentem polecenia)")
    secret=getpass.getpass("Hasło szyfrowania kopii: ")
    if len(secret)<16 or len(secret.encode())>512 or any(c in secret for c in "\r\n\x00"):
        raise ValueError("Użyj silnego hasła co najmniej 16 znaków (maks. 512 bajtów)")
    if confirm and secret!=getpass.getpass("Powtórz hasło: "):raise ValueError("Hasła nie są identyczne")
    return secret

@contextlib.contextmanager
def gpg_process(secret,homedir,args,stdin=None,stdout=None):
    # Password via private pipe, never in argv, environment, disk or logs.
    r,w=os.pipe()
    try:
        os.write(w,(secret+"\n").encode())
    finally:os.close(w)
    try:
        cmd=["gpg","--no-options","--homedir",str(homedir),"--batch","--yes","--pinentry-mode","loopback","--passphrase-fd",str(r),"--no-symkey-cache",*args]
        p=subprocess.Popen(cmd,stdin=stdin,stdout=stdout,pass_fds=(r,))
    finally:os.close(r)
    try:
        yield p
        if p.wait()!=0:raise ValueError("GPG: nie udało się potwierdzić szyfrowania/odszyfrowania")
    finally:
        if p.stdin and not p.stdin.closed:p.stdin.close()
        if p.stdout and not p.stdout.closed:p.stdout.close()
        if p.poll() is None:p.kill();p.wait()
        if shutil.which("gpgconf"):subprocess.run(["gpgconf","--homedir",str(homedir),"--kill","gpg-agent"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)

def active(unit):
    return subprocess.run(["systemctl","is-active","--quiet",unit],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0

def systemctl(*args):
    subprocess.run(["systemctl",*args],check=True)

def unit_state(unit):
    return subprocess.run(["systemctl","show","-p","ActiveState","--value",unit],capture_output=True,text=True).stdout.strip()

@contextlib.contextmanager
def pause_services():
    states={u:active(u) for u in UNITS}
    stopped=[]
    try:
        for u in (SMST,ACMET):
            if states[u]:stopped.append(u);systemctl("stop",u)
        # No disruption of a currently running ACME transaction.
        for _ in range(120):
            if unit_state(ACMES) not in ("active","activating","deactivating"):break
            time.sleep(1)
        else:raise ValueError("Trwa odnowienie ACME; spróbuj ponownie później.")
        if unit_state(SMSS) in ("active","activating","deactivating"):systemctl("stop",SMSS)
        if states[UNIT]:stopped.append(UNIT);systemctl("stop",UNIT)
        elif unit_state(UNIT) not in ("inactive","failed",""):raise ValueError("Bot zmienia stan, spróbuj ponownie.")
        yield states
    finally:
        failed=[]
        for u in reversed(stopped):
            try:systemctl("start",u)
            except subprocess.CalledProcessError:failed.append(u)
        if failed:raise RuntimeError("Sprawdź ręcznie uruchomienie usług: "+", ".join(failed))

def encrypt_archive(root,output,secret,states,homedir):
    with gpg_process(secret,homedir,["--cipher-algo","AES256","--s2k-mode","3","--s2k-digest-algo","SHA256","--s2k-count","65011712","--compress-algo","none","--output",str(output),"--symmetric","-"],stdin=subprocess.PIPE) as p:
        try:make_archive(root,p.stdin,states)
        finally:p.stdin.close()

def decrypt_archive(source,stage,secret,homedir):
    with gpg_process(secret,homedir,["--decrypt",str(source)],stdout=subprocess.PIPE) as p:
        manifest=unpack_archive(p.stdout,stage)
        # Consume trailing gzip/tar blocks and let GPG verify the end-of-stream integrity.
        while p.stdout.read(1024*1024):pass
        p.stdout.close()
    return manifest

def file_mode_tree(path,uid,gid,file_mode,dir_mode):
    for p in [path,*path.rglob("*")]:
        if p.is_symlink():os.chown(p,uid,gid,follow_symlinks=False);continue
        os.chown(p,uid,gid);p.chmod(dir_mode if p.is_dir() else file_mode)

def copy_tree(src,dst,uid,gid,file_mode=0o600,dir_mode=0o750):
    if not src.is_dir():return
    if dst.is_symlink() or (dst.exists() and not dst.is_dir()):raise ValueError("Niebezpieczny cel kopii")
    shutil.copytree(src,dst,dirs_exist_ok=True,symlinks=True)
    file_mode_tree(dst,uid,gid,file_mode,dir_mode)

def copy_file(src,dst,uid,gid,mode):
    if not src.is_file():return
    if dst.is_symlink():raise ValueError("Niebezpieczny cel kopii")
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dst);os.chown(dst,uid,gid);dst.chmod(mode)

def restore_preflight(root,stage,manifest):
    # Fresh install creates empty state/inbox and env files. Existing DBs/certs/other nginx sites are never overwritten.
    if not (root/PROGRAM/"gateway_security.py").is_file() or app_version(root)!="3.0.0":
        raise ValueError("Najpierw zainstaluj kod v3.0.0 z tego pakietu.")
    for d,allowed_empty in ((STATE,{"inbox"}),(SMS,set())):
        dest=root/d
        if dest.is_symlink() or not dest.is_dir():raise ValueError("Brak świeżego katalogu stanu: "+d)
        for f in dest.iterdir():
            if f.name not in allowed_empty or not f.is_dir() or f.is_symlink() or any(f.iterdir()):
                raise ValueError("Katalog stanu nie jest pusty. Nie nadpisuję istniejącej instalacji: "+d)
    for d in (TLS,GW,DEVICE,LE+"/accounts",LE+"/archive/"+LINEAGE,LE+"/live/"+LINEAGE,LE+"/renewal/"+LINEAGE+".conf"):
        p=root/d
        if p.exists() or p.is_symlink():raise ValueError("Istniejące certyfikaty/konta: "+d)
    for d in ("etc/nginx/sites-enabled","etc/nginx/conf.d"):
        p=root/d
        if p.is_dir() and any(x.name!="default" for x in p.iterdir()):raise ValueError("Istniejąca konfiguracja Nginx")
    if env_values(root/WEBENV).get("WEB_GATEWAY_ENABLED")=="1":raise ValueError("Brama już aktywna")
    src=stage/"files"
    env=env_values(src/ENV)
    if env.get("STATE_DIR","/"+STATE)!="/"+STATE or env.get("SMS_DIR","/"+SMS)!="/"+SMS:raise ValueError("Niestandardowe katalogi stanu")

def restore_files(root,stage,uid,gid,manifest):
    restore_preflight(root,stage,manifest)
    src=stage/"files"
    # Restore app data, not saved executables or nginx config. New service UID/GID may differ.
    copy_tree(src/STATE,root/STATE,uid,gid)
    copy_tree(src/SMS,root/SMS,0,gid,0o640)
    for d in (TLS,DEVICE):
        copy_tree(src/d,root/d,0,gid,0o640)
    ca=root/TLS/"ca.key"
    if ca.exists():ca.chmod(0o600);os.chown(ca,0,0)
    copy_tree(src/GW,root/GW,0,0,0o600,0o700)
    for d in (LE+"/accounts",LE+"/archive/"+LINEAGE,LE+"/live/"+LINEAGE):
        copy_tree(src/d,root/d,0,0,0o600,0o700)
    if (src/LE).exists():
        for d in (LE,LE+"/archive",LE+"/live",LE+"/renewal"):
            (root/d).mkdir(mode=0o700,parents=True,exist_ok=True)
            os.chown(root/d,0,0);(root/d).chmod(0o700)
    copy_file(src/(LE+"/renewal/"+LINEAGE+".conf"),root/(LE+"/renewal/"+LINEAGE+".conf"),0,0,0o600)
    # The archived nginx config contains the old gateway token; deliberately regenerate it.
    copy_file(src/ENV,root/ENV,0,gid,0o640)
    copy_file(src/WEBENV,root/WEBENV,0,gid,0o640)
    copy_file(src/SMSENV,root/SMSENV,0,0,0o600)
    update_env(root/ENV,{"DRY_RUN":"1"})
    update_env(root/WEBENV,{"WEB_GATEWAY_ENABLED":"0","WEB_GATEWAY_2FA":"0"},remove=("WEB_GATEWAY_TOKEN",))
    # Older snapshots can resurrect revoked credentials. Re-enrol all Internet devices.
    if (root/GW).is_dir():
        p=root/GW/"clients.json";p.write_text("{}\n");p.chmod(0o600);os.chown(p,0,0)
    # Preserve the login audit but discard previously trusted devices and credentials.
    # An old snapshot must not resurrect revoked devices, spent recovery codes, or seeds.
    security_db=root/STATE/"web-security.sqlite3"
    if security_db.is_file():
        with contextlib.closing(sqlite3.connect(security_db)) as db:
            with db:
                db.execute("DELETE FROM devices")
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='authenticators'").fetchone():db.execute("DELETE FROM authenticators")
        for p in (root/STATE).glob("web-security.sqlite3*"):
            if p.is_file():os.chown(p,uid,gid);p.chmod(0o600)
    (root/DEVICE/"mfa.json").unlink(missing_ok=True)


def backup(output):
    root=Path("/")
    output=output.resolve()
    parent=output.parent
    if not parent.is_dir() or parent.stat().st_uid!=0 or parent.stat().st_mode&0o022:
        raise ValueError("Kopia wymaga katalogu zapisywalnego wyłącznie przez root, np. /root")
    if output.exists():raise ValueError("Plik już istnieje")
    if not output.name.endswith(".tar.gz.gpg"):raise ValueError("Użyj rozszerzenia .tar.gz.gpg")
    secret=password(True)
    with tempfile.TemporaryDirectory(prefix=".alertbot-backup-",dir=parent) as d:
        d=Path(d);home=d/"gnupg";home.mkdir(mode=0o700);partial=d/"partial"
        print("Zatrzymuję na krótko bota i timery; nie zmieniam stanu nadawania.")
        with pause_services() as states:
            encrypt_archive(root,partial,secret,states,home)
        partial.chmod(0o600)
        os.link(partial,output)
    print("Zaszyfrowana kopia:",output)
    print("Wykonaj verify i skopiuj plik poza dysk VM. Zachowaj hasło w innym miejscu.")

def verify_or_restore(source,restore=False):
    source=source.resolve()
    if not source.is_file():raise ValueError("Brak pliku kopii")
    if restore:
        if active(UNIT) or active(SMST) or active(SMSS) or active(ACMET) or active(ACMES):raise ValueError("Najpierw zatrzymaj bota i timery.")
        if input("Odtwarzanie wyłącznie na świeżej VM, NAT wyłączony, stara VM wyłączona. Wpisz ODTWORZ: ")!="ODTWORZ":
            raise ValueError("Anulowano")
    secret=password()
    with tempfile.TemporaryDirectory(prefix=".alertbot-recovery-",dir="/root") as d:
        d=Path(d);home=d/"gnupg";home.mkdir(mode=0o700);stage=d/"stage";stage.mkdir(mode=0o700)
        manifest=decrypt_archive(source,stage,secret,home)
        print("Kopia zweryfikowana:",manifest["app_version"],manifest["created"])
        if restore:
            uid=pwd.getpwnam("alertbot").pw_uid;gid=grp.getgrnam("alertbot").gr_gid
            restore_files(Path("/"),stage,uid,gid,manifest)
            print("Stan odtworzony. Bot nadal zatrzymany, DRY_RUN=1, publiczna brama wyłączona.")
            print("Sprawdź radio i LAN. Potem przywróć HTTPS, ustaw NOWE 2FA (activate-2fa) oraz urządzenia wg instrukcji.")

def main():
    if os.geteuid()!=0:raise ValueError("Uruchom jako root (su -)")
    if not shutil.which("gpg"):raise ValueError("Zainstaluj: apt-get install -y gnupg")
    os.umask(0o077)
    os.environ["PATH"]="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    p=argparse.ArgumentParser(description="Awaryjna kopia lub odtworzenie MeshAlertHub")
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("backup");a.add_argument("file",nargs="?",type=Path,default=Path("/root/mesh-alert-hub-backup-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S")+".tar.gz.gpg"))
    for name in ("verify","restore"):sub.add_parser(name).add_argument("file",type=Path)
    args=p.parse_args()
    if args.action=="backup":backup(args.file)
    else:verify_or_restore(args.file,args.action=="restore")

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,RuntimeError,tarfile.TarError,subprocess.CalledProcessError,KeyError) as e:
        print("Przerwano:",e,file=sys.stderr);sys.exit(1)
