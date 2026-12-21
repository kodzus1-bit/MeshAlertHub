#!/usr/bin/env python3
"""Root-only setup of a private LAN CA and server certificate. No external ACME."""
import argparse
import grp
import ipaddress
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT=Path("/etc/mesh-alert-hub-tls")
ENV=Path("/etc/mesh-alert-hub-web.env")
NETWORKS=[ipaddress.IPv4Network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","100.64.0.0/10","127.0.0.0/8")]

def validate_ips(values):
    if not 1<=len(values)<=8:raise ValueError("Podaj 1–8 lokalnych adresów IPv4 VM")
    ips=[]
    for value in values:
        ip=ipaddress.IPv4Address(value)
        if not any(ip in net for net in NETWORKS):raise ValueError("Tylko prywatne IPv4, CGNAT lub localhost")
        if str(ip) not in ips:ips.append(str(ip))
    return ips

def openssl(*args):
    subprocess.run(["openssl",*map(str,args)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def write_private(path,contents,mode,gid=None):
    """Atomic install of a generated file, with explicit Unix permissions."""
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            tmp=Path(f.name);os.fchmod(f.fileno(),mode)
            if gid is not None:os.fchown(f.fileno(),0,gid)
            f.write(contents);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp and tmp.exists():tmp.unlink()

def generate_certificates(directory,ips,gid=None):
    directory=Path(directory);ips=validate_ips(ips)
    directory.mkdir(mode=0o750 if gid is not None else 0o700,parents=True,exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():raise ValueError("Nieprawidłowy katalog certyfikatów")
    if gid is not None:os.chown(directory,0,gid);os.chmod(directory,0o750)
    ca_key=directory/"ca.key";ca_cert=directory/"ca.crt"
    if ca_key.exists()!=ca_cert.exists():raise ValueError("Niekompletna para CA. Przywróć kopię zamiast nadpisywać.")
    for path in (ca_key,ca_cert,directory/"server.key",directory/"server.crt"):
        if path.is_symlink():raise ValueError("Nieoczekiwane dowiązanie symboliczne")
    with tempfile.TemporaryDirectory(prefix=".tls-",dir=directory) as work:
        work=Path(work)
        if not ca_key.exists():
            openssl("req","-x509","-newkey","rsa:3072","-nodes","-sha256","-days","3650",
                    "-subj","/CN=MeshAlertHub LAN CA","-addext","basicConstraints=critical,CA:TRUE,pathlen:0",
                    "-addext","keyUsage=critical,keyCertSign,cRLSign","-addext","subjectKeyIdentifier=hash",
                    "-keyout",work/"ca.key","-out",work/"ca.crt")
            write_private(ca_key,(work/"ca.key").read_bytes(),0o600)
            write_private(ca_cert,(work/"ca.crt").read_bytes(),0o644,gid)
        else:
            os.chmod(ca_key,0o600)
            if gid is not None:os.chown(ca_key,0,0)
        openssl("req","-new","-newkey","rsa:2048","-nodes","-sha256","-subj","/CN="+ips[0],
                "-keyout",work/"server.key","-out",work/"server.csr")
        ext=work/"extensions.cnf"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName="+",".join("IP:"+ip for ip in ips)+"\n")
        openssl("x509","-req","-in",work/"server.csr","-CA",ca_cert,"-CAkey",ca_key,
                "-set_serial","0x"+os.urandom(16).hex(),"-days","365","-sha256","-extfile",ext,"-out",work/"server.crt")
        for ip in ips:openssl("verify","-CAfile",ca_cert,"-verify_ip",ip,work/"server.crt")
        write_private(directory/"server.key",(work/"server.key").read_bytes(),0o640 if gid is not None else 0o600,gid)
        write_private(directory/"server.crt",(work/"server.crt").read_bytes(),0o644,gid)
    return ca_cert

def update_env(path,enabled,gid=None,root=ROOT):
    if not path.is_file() or path.is_symlink():raise ValueError("Najpierw zainstaluj bota")
    lines=path.read_text().splitlines()
    values={"WEB_TLS_ENABLED":"1" if enabled else "0"}
    if enabled:values.update({"WEB_TLS_CERT":str(root/"server.crt"),"WEB_TLS_KEY":str(root/"server.key")})
    lines=[line for line in lines if not any(re.match(r"^\s*"+key+r"\s*=",line) for key in values)]
    lines.extend(key+"="+value for key,value in values.items())
    write_private(path,("\n".join(lines)+"\n").encode(),0o640 if gid is not None else 0o600,gid)

def main():
    parser=argparse.ArgumentParser(description="Wygeneruj lokalny certyfikat TLS (365 dni) i włącz HTTPS; istniejąca CA pozostaje.")
    parser.add_argument("ips",nargs="*",help="Adresy używane w przeglądarce, np. 10.0.0.17")
    parser.add_argument("--disable",action="store_true",help="Wyłącz TLS bez usuwania certyfikatów; wymaga potwierdzenia")
    args=parser.parse_args()
    if os.geteuid()!=0:parser.error("Uruchom jako root (su -)")
    if not ENV.is_file():parser.error("Najpierw zainstaluj bota")
    if re.search(r"(?m)^\s*WEB_GATEWAY_ENABLED\s*=\s*1\s*$",ENV.read_text()):parser.error("Najpierw wyłącz bramę internetową; zmiana protokołu zaplecza wymaga ponownej konfiguracji")
    gid=grp.getgrnam("alertbot").gr_gid
    if args.disable:
        if args.ips:parser.error("--disable bez adresów IP")
        if input("Wyłączyć szyfrowanie HTTPs? Wpisz TAK: ")!="TAK":return
        update_env(ENV,False,gid);print("HTTPS wyłączone w konfiguracji. Zrestartuj usługę świadomie.");return
    if shutil.which("openssl") is None:parser.error("Zainstaluj openssl: apt-get install openssl")
    try:
        ips=validate_ips(args.ips)
        ca=generate_certificates(ROOT,ips,gid)
        update_env(ENV,True,gid)
    except (OSError,ValueError,subprocess.CalledProcessError) as e:
        parser.exit(1,f"Nie udało się przygotować TLS: {e}\n")
    print("Certyfikat CA do zaufania na klientach:",ca)
    subprocess.run(["openssl","x509","-in",str(ca),"-noout","-fingerprint","-sha256"],check=True)
    print("Nie kopiuj ani nie udostępniaj żadnych plików .key.")
    print("Zainstaluj CA na urządzeniach, następnie: systemctl restart mesh-alert-hub")
    print("Użyj HTTPS i aktualnego portu panelu. IP certyfikatu:",", ".join(ips))

if __name__=="__main__":main()
