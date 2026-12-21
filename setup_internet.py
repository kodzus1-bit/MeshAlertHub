#!/usr/bin/env python3
"""Opt-in Internet gateway: static public page, mTLS + password admin behind Nginx."""
import argparse
import base64
import time
import ssl
import http.client
from urllib.parse import quote
from gateway_security import CONFIG as MFA_CONFIG, CA as DEVICE_CA, digest, match_step
import getpass
import grp
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from setup_https import openssl,write_private

ROOT=Path("/etc/mesh-alert-hub-gateway")
ENV=Path("/etc/mesh-alert-hub-web.env")
SITE=Path("/etc/nginx/sites-available/mesh-alert-hub-gateway")
LINK=Path("/etc/nginx/sites-enabled/mesh-alert-hub-gateway")
LIMITS=Path("/etc/nginx/conf.d/mesh-alert-hub-gateway.conf")
ACME=Path("/var/lib/mesh-alert-hub-acme")
CERT_NAME="mesh-alert-hub-ip"
CERT=Path("/etc/letsencrypt/live")/CERT_NAME
CERTBOT=Path("/opt/mesh-alert-hub-acme/bin/certbot")
ADMIN_PATHS=("/admin","/login","/radio","/kanaly","/wiadomosci","/historia","/odtwarzacz","/kontakty","/mapa","/telemetria","/komendy","/alerty","/ustawienia","/logi",
             "/assets/panel.js","/assets/prefs.js","/assets/login.js","/assets/contacts.js",
             "/api/auth","/api/status","/api/preferences","/api/messages","/api/rpt-history","/api/journal","/api/login","/api/logout","/api/password","/api/change","/api/channel","/api/message","/api/usb","/api/messages/clear","/api/messages/read","/api/web-port","/api/activity","/api/telemetry","/api/rpt-schedule","/api/alert-sources","/api/contacts","/api/contacts/action")
PUBLIC_FILES={"/index.html":"/var/www/mesh-alert-hub-public/index.html","/assets/panel.css":"/var/www/mesh-alert-hub-public/assets/panel.css",
              "/assets/clock.js":"/var/www/mesh-alert-hub-public/assets/clock.js","/assets/public.js":"/var/www/mesh-alert-hub-public/assets/public.js","/api/public-status":"/run/mesh-alert-hub-public/status.json"}

def validate_ip(raw):
    ip=ipaddress.IPv4Address(raw)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:raise ValueError("Podaj stały publiczny IPv4, nie adres LAN/CGNAT")
    return str(ip)

def read_env(path=ENV):
    v={}
    for line in path.read_text().splitlines():
        m=re.fullmatch(r"\s*(WEB_[A-Z0-9_]+)\s*=\s*([^#]*?)\s*",line)
        if m:v[m[1]]=m[2].strip('"\'')
    return v

def change_env(values,path=ENV,gid=None):
    raw=path.read_text().splitlines()
    raw=[line for line in raw if not any(re.match(r"^\s*"+k+r"\s*=",line) for k in values)]
    raw += [f"{k}={v}" for k,v in values.items()]
    write_private(path,("\n".join(raw)+"\n").encode(),0o640 if gid is not None else 0o600,gid)

def render_limits(clients):
    fingerprints=[]
    for fp in clients.values():
        if not re.fullmatch(r"[a-f0-9]{40}",fp):raise ValueError("Błędny odcisk certyfikatu")
        fingerprints.append(fp)
    return ('limit_req_zone $binary_remote_addr zone=alertbot_ip:10m rate=2r/s;\n'
            'limit_req_zone $server_name zone=alertbot_total:1m rate=30r/s;\n'
            'limit_conn_zone $binary_remote_addr zone=alertbot_conn:10m;\n'
            'map "$ssl_client_verify:$ssl_client_fingerprint" $alertbot_client {\n default 0;\n'+
            ''.join(f' "SUCCESS:{fp}" 1;\n' for fp in fingerprints)+'}\n')

def render_site(ip,port,local_tls,token,tls=False,mfa=False):
    ip=validate_ip(ip)
    if type(port) is not int or not 1024<=port<=65535:raise ValueError("Port panelu musi być inny niż publiczne 80/443")
    if not re.fullmatch(r"[a-f0-9]{64}",token):raise ValueError("Błędny token zaplecza")
    # HTTP serves only ACME proof. Public content and administrator are HTTPS-only.
    http=f"""server {{
 listen 80 default_server;
 server_name {ip};
 location ^~ /.well-known/acme-challenge/ {{ root {ACME}; default_type text/plain; try_files $uri =404; }}
 location / {{ {"return 308 https://"+ip+"$request_uri;" if tls else "return 404;"} }}
}}
"""
    if not tls:return http
    scheme="https" if local_tls else "http"
    static=" location = / { rewrite ^ /index.html last; }\n location = /status { rewrite ^ /index.html last; }\n"
    for route,path in PUBLIC_FILES.items():
        mime='default_type application/json;' if route=="/api/public-status" else 'default_type text/html;' if route=="/index.html" else ""
        static+=f' location = {route} {{ limit_except GET {{ deny all; }} alias {path}; {mime} }}\n'
    proxy=""
    routes=ADMIN_PATHS+(("/api/security","/api/security/revoke","/api/security/certificate","/assets/security.js","/api/security/totp/start","/api/security/totp/confirm","/api/security/totp/cancel","/api/security/totp/revoke","/api/security/totp/qr") if mfa else ())
    for route in routes:
        gate="" if mfa else "if ($alertbot_client = 0) { return 403; }"
        proxy+=f""" location = {route} {{
  {gate}
  limit_except GET POST {{ deny all; }}
  proxy_pass {scheme}://127.0.0.1:{port};
  proxy_set_header Host {ip};
  proxy_set_header X-Alertbot-Gateway {token};
  proxy_set_header X-Alertbot-MFA {"1" if mfa else "0"};
  proxy_set_header X-Alertbot-IP $remote_addr;
  proxy_set_header X-Alertbot-Client $alertbot_client;
  proxy_set_header X-Alertbot-Verify $ssl_client_verify;
  proxy_set_header X-Alertbot-Fingerprint $ssl_client_fingerprint;
  proxy_set_header X-Forwarded-For "";
  proxy_set_header X-Forwarded-Proto "";
  proxy_set_header Connection close;
  proxy_connect_timeout 3s;
  {"client_max_body_size 5m;" if route=="/api/iptv/import" else ""}
  proxy_read_timeout {"30s" if route=="/api/security/certificate" else "20s" if route=="/api/iptv/import" else "15s"};
  {"access_log off; proxy_buffering off;" if route.startswith("/api/iptv/tvh/") else ""}
  proxy_send_timeout 10s;
  proxy_ssl_verify off;
 }}
"""
    client_ca=ROOT/("client-ca-bundle.crt" if mfa else "client-ca.crt")
    return http+f"""server {{
 listen 443 ssl default_server;
 server_name {ip};
 if ($host != "{ip}") {{ return 444; }}
 ssl_certificate {CERT}/fullchain.pem;
 ssl_certificate_key {CERT}/privkey.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 ssl_client_certificate {client_ca};
 ssl_verify_client optional;
 ssl_verify_depth 1;
 ssl_session_cache off;
 ssl_session_tickets off;
 server_tokens off;
 client_max_body_size 32k;
 client_body_timeout 8s;
 client_header_timeout 8s;
 keepalive_timeout 5s;
 send_timeout 10s;
 limit_req zone=alertbot_ip burst=12 nodelay;
 limit_req zone=alertbot_total burst=40 nodelay;
 limit_req_status 429;
 limit_conn alertbot_conn 8;
 add_header Strict-Transport-Security "max-age=86400" always;
 add_header Cache-Control "no-store" always;
 add_header X-Content-Type-Options nosniff always;
 add_header X-Frame-Options DENY always;
 add_header Referrer-Policy no-referrer always;
 add_header Content-Security-Policy "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' https:; media-src 'self' https: blob:; frame-src https://analyzer.marwoj.net; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'" always;
{static}{proxy}
 location / {{ return 404; }}
}}
"""

def run(*args):
    subprocess.run([str(x) for x in args],check=True)
def write(path,text,mode=0o600):
    write_private(path,text.encode(),mode)
def load_clients():
    p=ROOT/"clients.json"
    return json.loads(p.read_text()) if p.exists() else {}
def create_ca():
    if (ROOT/"client-ca.key").exists()!=(ROOT/"client-ca.crt").exists():raise ValueError("Niekompletna CA klienta")
    if not (ROOT/"client-ca.key").exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            d=Path(d)
            openssl("req","-x509","-newkey","rsa:3072","-nodes","-sha256","-days","3650","-subj","/CN=MeshAlertHub Client CA","-addext","basicConstraints=critical,CA:TRUE,pathlen:0","-addext","keyUsage=critical,keyCertSign,cRLSign","-keyout",d/"key","-out",d/"cert")
            write_private(ROOT/"client-ca.key",(d/"key").read_bytes(),0o600)
            write_private(ROOT/"client-ca.crt",(d/"cert").read_bytes(),0o644)

def apply_config(site,limits):
    previous={p:p.read_bytes() if p.exists() else None for p in (SITE,LIMITS)}
    newlink=not LINK.exists()
    try:
        write(SITE,site);write(LIMITS,limits)
        if newlink:LINK.symlink_to(SITE)
        run("nginx","-t")
        run("systemctl","reload","nginx")
    except BaseException:
        if newlink and LINK.is_symlink():LINK.unlink()
        for path,old in previous.items():
            if old is None:path.unlink(missing_ok=True)
            else:write_private(path,old,0o600)
        raise

def backend_config():
    env=read_env()
    # Persisted web port takes precedence. Refuse special/custom layouts.
    portfile=Path("/var/lib/mesh-alert-hub/web-port")
    port=int(portfile.read_text().strip()) if portfile.exists() else int(env.get("WEB_PORT","8080"))
    if not 1024<=port<=65535:raise ValueError("Najpierw ustaw port lokalnego panelu >= 1024")
    if env.get("WEB_ENABLED","1")!="1" or not Path("/var/lib/mesh-alert-hub/web-auth.json").is_file():raise ValueError("Najpierw włącz panel i skonfiguruj hasło w LAN")
    return env,port,env.get("WEB_TLS_ENABLED","0")=="1"

def enable(ip,email):
    ip=validate_ip(ip)
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email) or email.startswith("-"):raise ValueError("Podaj prawidłowy e-mail ACME")
    env,port,local_tls=backend_config()
    if env.get("WEB_GATEWAY_IP") and env.get("WEB_GATEWAY_IP")!=ip:raise ValueError("Zmień certyfikat publiczny i konfigurację ręcznie przed zmianą IP")
    run("apt-get","update");run("apt-get","install","-y","nginx","python3-venv","openssl","ca-certificates")
    other=[p for p in LINK.parent.iterdir() if p.name not in ("default",LINK.name)]
    other+= [p for p in LIMITS.parent.glob("*.conf") if p!=LIMITS]
    if other:raise ValueError("Wykryto inną konfigurację Nginx; użyj dedykowanej VM lub skonfiguruj ręcznie")
    default=LINK.parent/"default"
    if default.exists() or default.is_symlink():
        if not default.is_symlink() or default.resolve()!=Path("/etc/nginx/sites-available/default"):raise ValueError("Niestandardowy default Nginx")
        print("Wyłączam standardowe dowiązanie default Nginx na dedykowanej VM; plik pozostaje w sites-available.")
        default.unlink()
    ROOT.mkdir(mode=0o700,exist_ok=True);os.chmod(ROOT,0o700)
    ACME.mkdir(mode=0o755,exist_ok=True)
    (ACME/".well-known"/"acme-challenge").mkdir(parents=True,exist_ok=True)
    create_ca()
    token=env.get("WEB_GATEWAY_TOKEN") if env.get("WEB_GATEWAY_ENABLED")=="1" else secrets.token_hex(32)
    if not CERTBOT.exists():run("python3","-m","venv",CERTBOT.parent.parent)
    run(CERTBOT.parent/"pip","install","--upgrade","certbot>=5.4,<6")
    # Do not replace active TLS with plaintext (HTTP always ACME-only/redirect).
    if not (CERT/"fullchain.pem").exists() or not LINK.exists():
        apply_config(render_site(ip,port,local_tls,token,False),render_limits(load_clients()))
    run(CERTBOT,"certonly","--non-interactive","--agree-tos","--email",email,"--preferred-profile","shortlived","--webroot","--webroot-path",ACME,"--ip-address",ip,"--cert-name",CERT_NAME,"--keep-until-expiring")
    run("openssl","x509","-in",CERT/"fullchain.pem","-noout","-checkip",ip)
    run("openssl","x509","-in",CERT/"fullchain.pem","-noout","-checkend","3600")
    apply_config(render_site(ip,port,local_tls,token,True,env.get("WEB_GATEWAY_2FA")=="1"),render_limits(load_clients()))
    change_env({"WEB_GATEWAY_ENABLED":"1","WEB_GATEWAY_IP":ip,"WEB_GATEWAY_TOKEN":token},gid=grp.getgrnam("alertbot").gr_gid)
    run("systemctl","enable","--now","mesh-alert-hub-acme.timer")
    print("Zrestartuj bota: systemctl restart mesh-alert-hub")
    print("Publiczny widok: https://"+ip+" (80 tylko ACME/redirect). "+("Administrator: hasło + 2FA lub zatwierdzony certyfikat." if env.get("WEB_GATEWAY_2FA")=="1" else "Administrator wymaga certyfikatu klienta i hasła."))
    print("Utwórz własny certyfikat: python3 /opt/mesh-alert-hub/setup_internet.py client moj-pc")
    print("Nie przekierowuj portu LAN bota ani SSH na routerze.")

def activate_mfa(reset=False):
    """First enroll at the physical/root console. Never expose password-only login."""
    env,port,local_tls=backend_config()
    if env.get("WEB_GATEWAY_ENABLED")!="1" or not LINK.exists() or not (CERT/"fullchain.pem").is_file():
        raise ValueError("Najpierw skonfiguruj publiczne HTTPS.")
    if MFA_CONFIG.exists() and not reset:
        print("2FA już skonfigurowane. Odtwarzam konfigurację bramy bez zmiany kodów.")
    else:
        if reset and input("Reset unieważni kody i automatyczne urządzenia. Wpisz RESET: ")!="RESET":
            raise ValueError("Anulowano")
        if not shutil.which("qrencode"):run("apt-get","install","-y","qrencode")
        seed=base64.b32encode(secrets.token_bytes(20)).decode()
        uri="otpauth://totp/"+quote("MeshAlertHub:admin")+"?secret="+seed+"&issuer=MeshAlertHub&digits=6&period=30"
        print("Zeskanuj QR w Google/Microsoft Authenticator. Nie publikuj go ani klucza.")
        subprocess.run(["qrencode","-t","ANSIUTF8"],input=uri.encode(),check=True)
        print("Klucz ręczny:",seed)
        step=None
        for _ in range(3):
            step=match_step(seed,getpass.getpass("Aktualny kod z aplikacji: "))
            if step is not None:break
        if step is None:raise ValueError("Nie potwierdzono 2FA; konfiguracja niezmieniona.")
        codes=[base64.b32encode(secrets.token_bytes(16)).decode().rstrip("=") for _ in range(10)]
        gid=grp.getgrnam("alertbot").gr_gid
        DEVICE_CA.mkdir(mode=0o750,exist_ok=True)
        if DEVICE_CA.is_symlink():raise ValueError("Nieprawidłowy katalog CA")
        os.chown(DEVICE_CA,0,gid);os.chmod(DEVICE_CA,0o750)
        write_private(MFA_CONFIG,json.dumps({"secret":seed,"recovery":[digest(c) for c in codes],"initial_step":step}).encode(),0o640,gid)
        print("KODY AWARYJNE (każdy jednokrotny; zapisz offline, nie przesyłaj w czacie):")
        for code in codes:print("  "+"-".join(code[i:i+4] for i in range(0,len(code),4)))
    gid=grp.getgrnam("alertbot").gr_gid
    key=DEVICE_CA/"device-ca.key";crt=DEVICE_CA/"device-ca.crt"
    if key.exists()!=crt.exists():raise ValueError("Niekompletna CA urządzeń")
    if not key.exists():
        with tempfile.TemporaryDirectory(dir=DEVICE_CA) as tmp:
            d=Path(tmp)
            openssl("req","-x509","-newkey","rsa:3072","-nodes","-sha256","-days","3650","-subj","/CN=MeshAlertHub Device CA","-addext","basicConstraints=critical,CA:TRUE,pathlen:0","-addext","keyUsage=critical,keyCertSign,cRLSign","-keyout",d/"key","-out",d/"crt")
            write_private(key,(d/"key").read_bytes(),0o640,gid)
            write_private(crt,(d/"crt").read_bytes(),0o644,gid)
    write(ROOT/"client-ca-bundle.crt",(ROOT/"client-ca.crt").read_text()+"\n"+crt.read_text(),0o644)
    # Backend must start with MFA enforcement before Nginx permits no-cert requests.
    change_env({"WEB_GATEWAY_2FA":"1"},gid=gid)
    run("systemctl","restart","mesh-alert-hub")
    run("systemctl","is-active","--quiet","mesh-alert-hub")
    # Probe loopback only, using the existing authenticated gateway secret.
    # Until it explicitly reports MFA, leave the original Nginx mTLS rule intact.
    for _ in range(20):
        connection=(http.client.HTTPSConnection("127.0.0.1",port,timeout=2,context=ssl._create_unverified_context())
                    if local_tls else http.client.HTTPConnection("127.0.0.1",port,timeout=2))
        try:
            connection.request("GET","/api/auth",headers={"Host":env["WEB_GATEWAY_IP"],"X-Alertbot-Gateway":env["WEB_GATEWAY_TOKEN"],"X-Alertbot-MFA":"1"})
            response=connection.getresponse()
            if response.status==200 and json.loads(response.read(8192)).get("mfa") is True:break
        except (OSError,ValueError,http.client.HTTPException):pass
        finally:connection.close()
        time.sleep(1)
    else:raise ValueError("Zaplecze nie potwierdziło 2FA; nie otwarto dostępu bez certyfikatu. Sprawdź log bota.")
    apply_config(render_site(env["WEB_GATEWAY_IP"],port,local_tls,env["WEB_GATEWAY_TOKEN"],True,True),render_limits(load_clients()))
    print("2FA aktywne. Otwórz publiczne /login; zaczekaj na następny kod. Certyfikaty w Ustawieniach.")

def name_ok(name):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,30}",name):raise ValueError("Nazwa urządzenia: litery, cyfry, _ lub -")
    return name

def commit_clients(clients,previous):
    write(ROOT/"clients.json",json.dumps(clients))
    try:apply_config(SITE.read_text(),render_limits(clients))
    except BaseException:
        write(ROOT/"clients.json",json.dumps(previous))
        raise

def client(name):
    if read_env().get("WEB_GATEWAY_ENABLED")!="1" or not LINK.exists():raise ValueError("Brama wyłączona")
    name=name_ok(name);clients=load_clients();previous=clients.copy()
    if name in clients:raise ValueError("Nazwa już istnieje; odwołaj stary certyfikat")
    if not (ROOT/"client-ca.crt").exists() or not SITE.exists():raise ValueError("Najpierw włącz bramę")
    pwd=getpass.getpass("Hasło pliku P12 (min. 12 znaków): ")
    if len(pwd)<12 or pwd!=getpass.getpass("Powtórz hasło: "):raise ValueError("Nieprawidłowe hasło P12")
    output=Path("/root")/("mesh-alert-hub-"+name+".p12")
    if output.exists():raise ValueError("Plik P12 już istnieje; przenieś go bezpiecznie")
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        d=Path(d)
        openssl("req","-new","-newkey","rsa:2048","-nodes","-subj","/CN="+name,"-keyout",d/"key","-out",d/"csr")
        (d/"ext").write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n")
        openssl("x509","-req","-in",d/"csr","-CA",ROOT/"client-ca.crt","-CAkey",ROOT/"client-ca.key","-set_serial","0x"+secrets.token_hex(16),"-days","365","-sha256","-extfile",d/"ext","-out",d/"crt")
        fp=subprocess.check_output(["openssl","x509","-in",str(d/"crt"),"-noout","-fingerprint","-sha1"],text=True).split("=")[-1].replace(":","").strip().lower()
        subprocess.run(["openssl","pkcs12","-export","-inkey",str(d/"key"),"-in",str(d/"crt"),"-certfile",str(ROOT/"client-ca.crt"),"-out",str(d/"device.p12"),"-passout","stdin"],input=pwd+"\n",text=True,check=True)
        write_private(output,(d/"device.p12").read_bytes(),0o600)
    clients[name]=fp
    commit_clients(clients,previous)
    print("Certyfikat klienta:",output,". Przenieś go bezpiecznym SFTP, chroń hasłem, usuń kopię po imporcie.")

def revoke(name):
    if read_env().get("WEB_GATEWAY_ENABLED")!="1" or not LINK.exists():raise ValueError("Brama wyłączona")
    name=name_ok(name);clients=load_clients();previous=clients.copy()
    if name not in clients:raise ValueError("Brak urządzenia")
    del clients[name]
    commit_clients(clients,previous)
    print("Odebrano dostęp dla urządzenia",name)

def disable():
    # Disable Nginx vhost first, then remove trust marker from backend.
    if LINK.is_symlink():LINK.unlink()
    run("nginx","-t");run("systemctl","reload","nginx")
    change_env({"WEB_GATEWAY_ENABLED":"0"},gid=grp.getgrnam("alertbot").gr_gid)
    run("systemctl","disable","--now","mesh-alert-hub-acme.timer")
    print("Zrestartuj bota i usuń przekierowania 80/443 na routerze.")

def main():
    os.environ["PATH"]="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    ap=argparse.ArgumentParser()
    sub=ap.add_subparsers(dest="action",required=True)
    e=sub.add_parser("enable");e.add_argument("ip");e.add_argument("email")
    c=sub.add_parser("client");c.add_argument("name")
    r=sub.add_parser("revoke");r.add_argument("name")
    sub.add_parser("disable")
    sub.add_parser("activate-2fa")
    sub.add_parser("reset-2fa")
    a=ap.parse_args()
    if os.geteuid()!=0:ap.error("Uruchom jako root")
    try:
        if a.action=="enable":enable(a.ip,a.email)
        elif a.action=="client":client(a.name)
        elif a.action=="revoke":revoke(a.name)
        elif a.action in ("activate-2fa","reset-2fa"):activate_mfa(a.action=="reset-2fa")
        else:disable()
    except (OSError,ValueError,subprocess.CalledProcessError) as ex:ap.exit(1,f"Brama: {ex}\n")
if __name__=="__main__":main()
