#!/usr/bin/env python3
"""Fresh installation wizard. Preview mode never changes the host."""
import argparse
import getpass
import grp
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import ssl
from urllib.request import build_opener, HTTPSHandler, ProxyHandler

from region_profile import PROVINCES, parse_profile
from radio_ble import validate_ble
from radio_tcp import validate_tcp
from channel_admin import COMMAND_KEYS, add_spec
from setup_https import validate_ips

ROOT = Path(__file__).resolve().parent
PROGRAM = Path("/opt/mesh-alert-hub")
STATE = Path("/var/lib/mesh-alert-hub")
ENV = Path("/etc/mesh-alert-hub.env")
WEB = Path("/etc/mesh-alert-hub-web.env")
PYTHON = PROGRAM / ".venv/bin/python"
SERVICE = "mesh-alert-hub.service"

def ask(prompt, default=""):
    answer = input(prompt + (f" [{default}]" if default else "") + ": ").strip()
    return answer or default

def yes(prompt, default=False):
    while True:
        answer = ask(prompt + " (t/n)", "t" if default else "n").lower()
        if answer in ("t", "tak", "y", "yes"): return True
        if answer in ("n", "nie", "no"): return False

def number(prompt, default, low, high):
    while True:
        try:
            n = int(ask(prompt, str(default)))
            if low <= n <= high: return n
        except ValueError: pass
        print(f"Wpisz liczbę od {low} do {high}.")

def menu(prompt, entries, default=""):
    for key, label in entries.items(): print(f"  {key}. {label}")
    while True:
        key = ask(prompt, default)
        if key in entries: return key
        print("Wybierz pozycję z listy.")

def region():
    """Wizard profile, ISO/TERYT format and constraints verified by shared validator."""
    while True:
        print("\n=== 1. Region i pogoda ===")
        province = menu("Województwo", {"0":"bez polskich alertów / poza Polską", **PROVINCES}, "0")
        p = {"province": None if province=="0" else province,
             "counties": {}, "local_codes": [], "weather": {},
             "default_city": None, "timezone":"Europe/Warsaw"}
        if p["province"] and not yes("Całe województwo?", True):
            print("Wpisz czterocyfrowy kod powiatu z GUS (https://eteryt.stat.gov.pl/).")
            while True:
                code=ask("Kod TERYT powiatu (Enter kończy)")
                if not code and p["counties"]: break
                if not re.fullmatch(re.escape(province)+r"\d{2}", code) or code.endswith("00") or code in p["counties"]:
                    print("Wpisz unikalny kod powiatu z tego województwa."); continue
                name=ask("Nazwa powiatu/miasta")
                aliases=ask("Jednoznaczne formy z komunikatów, oddziel |")
                p["counties"][code]={"name":name,"aliases":[a.strip() for a in aliases.split("|") if a.strip()] or [name]}
                try: parse_profile(p)
                except (ValueError, KeyError) as exc:
                    del p["counties"][code]; print("Nieprawidłowy powiat:", exc); continue
                if yes("Dołączyć powiat także do podzbioru lokalnego?", True):
                    p["local_codes"].append(code)
        print("Pogoda może dotyczyć dowolnego miejsca na świecie. Alias to argument !pogoda, np. centrum.")
        while True:
            alias=ask("Alias pogodowy (Enter kończy)")
            if not alias: break
            name=ask("Nazwa miasta", alias)
            try:
                lat=float(ask("Szerokość geograficzna (np. 52.23)").replace(",","."))
                lon=float(ask("Długość geograficzna (np. 21.01)").replace(",","."))
                if alias in p["weather"]: raise ValueError("Alias już istnieje")
                trial={**p,"weather":{**p["weather"],alias:[name,lat,lon]}}
                parse_profile(trial)
                p=trial
            except (ValueError, KeyError) as exc: print("Nieprawidłowa lokalizacja:", exc)
        p["default_city"]=next(iter(p["weather"]),None)
        p["timezone"]=ask("Strefa czasowa IANA pogody", "Europe/Warsaw")
        try:
            parse_profile(p)
            return p
        except (ValueError, KeyError, TypeError) as exc:
            print("Błąd profilu:", exc,"; ponów wybór.")

def env_value(s):
    """Safe for EnvironmentFile AND the documented bash source command."""
    if not isinstance(s,str) or not s.isprintable() and s!="" or any(c in s for c in ('"', "'", "\\", "$", "`")):
        raise ValueError("Niedozwolony znak w ustawieniu ENV")
    return '"'+s+'"'

def text_setting(prompt, default, maxbytes):
    while True:
        s=ask(prompt, default)
        try:
            env_value(s)
            if 1<=len(s.encode())<=maxbytes: return s
        except ValueError: pass
        print(f"Użyj zwykłego tekstu (maks. {maxbytes} bajtów, bez znaków specjalnych powłoki).")

def radio():
    print("\n=== 2. Companion ===")
    mode=menu("Typ połączenia", {"1":"USB","2":"Bluetooth LE","3":"TCP w LAN/VPN"}, "1")
    cfg={"RADIO_TRANSPORT":{"1":"usb","2":"ble","3":"tcp"}[mode],
         "RADIO_PORT":"auto","USB_SERIAL":"","BLE_ADDRESS":"","BLE_PIN":"","TCP_HOST":"","TCP_PORT":"5000"}
    if mode=="1":
        paths=sorted(str(p) for p in Path("/dev/serial/by-id").glob("*"))
        paths+=sorted(str(p) for p in Path("/dev").glob("ttyACM*"))
        paths+=sorted(str(p) for p in Path("/dev").glob("ttyUSB*"))
        for path in paths: print("  "+path)
        while True:
            port=ask("Port (auto lub /dev/serial/by-id/…)", "auto")
            if port=="auto" or (re.fullmatch(r"/dev/(?:tty(?:ACM|USB)\d+|serial/by-id/[A-Za-z0-9._:+-]+)", port)):
                cfg["RADIO_PORT"]=port
                break
            print("Podaj prawidłowy port USB.")
    elif mode=="2":
        print("Adapter Bluetooth musi być dostępny w systemie/VM; adres sprawdzisz przez bluetoothctl.")
        while True:
            addr=ask("MAC Companion BLE")
            pin=getpass.getpass("PIN (Enter = sparowany, nie pokazuję PIN-u): ").strip()
            try: validate_ble(addr,pin); break
            except ValueError as exc: print(exc)
        cfg.update(BLE_ADDRESS=addr.upper(),BLE_PIN=pin)
    else:
        while True:
            host=ask("Prywatny IPv4 Companion TCP")
            port=number("Port TCP",5000,1,65535)
            try: validate_tcp(host,port); break
            except ValueError as exc: print(exc)
        cfg.update(TCP_HOST=host,TCP_PORT=str(port))
    cfg["TEST_LOCATION"]=text_setting("Nazwa stacji (odpowiedź test)", "Moja stacja MeshCore", 60)
    return cfg

def routes(profile):
    print("\n=== 3. Kanały ===")
    print("Public tylko RX. Nie konfigurujemy #emergency ani nie nadpisujemy istniejących kanałów.")
    result=[]
    while yes("Dodać kanał hashtag?", False):
        slot=number("Slot",1,1,39)
        name=ask("Nazwa kanału (małe litery, z #)", "#mesh-alerts")
        policy=menu("Polityka",{"manual":"tylko ręczne TX/komendy", "test":"testy bez alertów",
            "all":"automatyczne alerty regionalne", "local":"alerty z lokalnego podzbioru"}, "manual")
        if policy=="local" and not profile["local_codes"]:
            print("Brak powiatów w lokalnym podzbiorze."); continue
        if policy in ("all","local") and not profile["province"]:
            print("Bez polskiego regionu wybierz manual/test."); continue
        if not re.fullmatch(r"#[a-z0-9_-]{1,30}",name) or name=="#emergency" or any(slot==r["index"] or name==r["name"] for r in result):
            print("Nieprawidłowa lub powtarzająca się nazwa/slot."); continue
        if yes("Włączyć komendy na kanale?", False):
            default=("!pomoc !test !ping !trasa !radio !uptime !statystyki !heard !repeater"
                     if policy=="test" else " ".join(COMMAND_KEYS))
            print("Komendy do wyboru: "+" ".join(COMMAND_KEYS))
            keys=ask("Lista oddzielona spacją",default).split()
        else: keys=[]
        row={"index":slot,"name":name,"policy":policy,"commands":bool(keys),"command_keys":keys}
        try:
            _,_,_,_,keys=add_spec({**row,"confirm":True})
        except ValueError as exc: print(exc); continue
        row["command_keys"]=list(keys);result.append(row)
        if len(result)>=39: break
    return result

def local_addresses():
    try:
        data=json.loads(subprocess.check_output(["ip","-j","-4","addr","show","up"],text=True,timeout=5,stderr=subprocess.DEVNULL))
        return sorted({a["local"] for item in data for a in item["addr_info"]
                       if a["scope"]=="global" and private_addr(a["local"])})
    except (OSError,ValueError,KeyError,subprocess.SubprocessError): return []

def private_addr(addr):
    try: return any(ipaddress.IPv4Address(addr) in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
    except (ValueError,TypeError): return False

def web_options():
    print("\n=== 4. Panel WWW ===")
    print("TLS lokalny: wygenerujemy własny CA. Bez przekierowań portów na routerze.")
    choices=local_addresses()
    for addr in choices: print("  Wykryty adres IPv4:", addr)
    while True:
        ip=ask("Adres LAN panelu (127.0.0.1 = tylko lokalnie/SSH tunnel)", choices[0] if choices else "127.0.0.1")
        if ip=="127.0.0.1" or private_addr(ip): break
        print("Podaj prywatny IPv4.")
    if ip!="127.0.0.1" and ip not in choices:
        print("UWAGA: tego adresu nie wykryto. Panel może nie wystartować, dopóki IP nie będzie przypisany.")
        if not yes("Mimo to użyć tego adresu?",False): ip="127.0.0.1"
    return ip,number("Port HTTPS LAN",8080,1024,65535)

def collect():
    p=region(); cfg=radio()
    print("\n=== Źródła alertów ===")
    sources={x:{"enabled": bool(p["province"]) and yes("Włączyć "+label+"?",True)}
             for x,label in (("IMGW-M","IMGW meteorologiczne"),("IMGW-H","IMGW hydrologiczne"),
                             ("RSO","RSO"),("RCB-web","RCB gov.pl"))}
    sources["import"]={"enabled":bool(p["province"]) and yes("Pozwolić na zaufany lokalny import RCB/RSO?",True)}
    sources["SMS"]={"enabled":False}
    r=routes(p)
    ip,port=web_options()
    cfg.update(DRY_RUN="1",INITIAL_CHANNEL_ENABLED="0",MULTI_CHANNEL="0",
               TEST_CHANNEL_ENABLED="0",EMERGENCY_ENABLED="0",SMS_ENABLED="0",
               POLL_SECONDS=str(number("Odstęp pobierania alertów (sekundy)",300,120,3600)),
               TX_GAP_SECONDS=str(number("Minimalny odstęp fragmentów TX (sekundy)",40,30,3600)),
               CMD_GAP_SECONDS=str(number("Minimalny odstęp odpowiedzi (sekundy)",45,30,3600)))
    return p,cfg,sources,r,ip,port

def run(*args, check=True, **kwargs):
    return subprocess.run(list(map(str,args)),check=check,**kwargs).returncode

def preflight():
    if os.geteuid()!=0: raise RuntimeError("Uruchom jako root: sudo bash setup.sh")
    if not Path("/run/systemd/system").is_dir(): raise RuntimeError("Wymagana maszyna Linux z systemd.")
    if not Path("/etc/debian_version").exists(): raise RuntimeError("Instalator obsługuje Debian/Ubuntu.")
    for path in (ENV, WEB, STATE, PROGRAM, Path("/etc/lubelski-alertbot.env"),
                 Path("/etc/systemd/system/lubelski-alertbot.service"),
                 Path("/etc/systemd/system/mesh-alert-hub.service")):
        if path.exists() or path.is_symlink(): raise RuntimeError("Wykryto wcześniejszą instalację: "+str(path)+". Użyj osobnej VM lub udokumentowanej aktualizacji.")

def atomic(path, content, uid, gid, mode=0o640):
    path=Path(path); tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
            tmp=Path(f.name); os.fchmod(f.fileno(),mode); os.fchown(f.fileno(),uid,gid)
            f.write(content); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp and tmp.exists(): tmp.unlink()

def render_env(old,updates):
    keys=set(updates)
    lines=[line for line in old.splitlines() if not any(re.match(r"^\s*"+re.escape(k)+r"\s*=",line) for k in keys)]
    return "\n".join(lines+[k+"="+env_value(str(v)) for k,v in updates.items()])+"\n"

def configure_env(path,updates,gid):
    atomic(path,render_env(Path(path).read_text(),updates),0,gid)

def write_state(filename,data):
    import pwd
    user=pwd.getpwnam("alertbot")
    atomic(STATE/filename,json.dumps(data,ensure_ascii=False,indent=2)+"\n",user.pw_uid,user.pw_gid,0o600 if filename!="region.json" else 0o640)

def as_bot(*args,env):
    # The helper and venv live in /opt, not in the temporary root-only download folder.
    groups=["-G","dialout"]
    if env.get("RADIO_TRANSPORT")=="ble":
        try: grp.getgrnam("bluetooth"); groups+=["-G","bluetooth"]
        except KeyError: pass
    return run("runuser","-u","alertbot","-g","alertbot",*groups,"--",*args,
               check=False,env={**os.environ,**env})

def check_panel(ip,port):
    """Verify local HTTPS with the generated CA, no cert bypass and no proxy."""
    try:
        context=ssl.create_default_context(cafile="/etc/mesh-alert-hub-tls/ca.crt")
        opener=build_opener(ProxyHandler({}),HTTPSHandler(context=context))
    except (OSError,ValueError): return False
    for _ in range(10):
        try:
            with opener.open(f"https://{ip}:{port}/api/public-status",timeout=2) as res:
                return res.status==200
        except (OSError,ValueError): time.sleep(1)
    return False

def do_install(plan):
    p,cfg,sources,r,ip,port=plan
    run("bash",ROOT/"install.sh")
    gid=grp.getgrnam("alertbot").gr_gid
    configure_env(ENV,cfg,gid)
    write_state("region.json",p)
    write_state("alert-sources.json",sources)
    write_state("web-routes.json",{"version":1,"routes":r})
    # Current panel supports loopback or all IPv4; TLS and private IP ACL protect LAN mode.
    configure_env(WEB,{"WEB_BIND":"127.0.0.1" if ip=="127.0.0.1" else "0.0.0.0","WEB_PORT":str(port)},gid)
    run("python3",PROGRAM/"setup_https.py",ip)
    if cfg["RADIO_TRANSPORT"]=="ble":
        if not yes("Zainstalować i uruchomić BlueZ teraz?",True):
            print("Pominięto BlueZ. Użyj setup-bluetooth.sh przed aktywacją radia.")
        else: run("bash",PROGRAM/"setup-bluetooth.sh")
    env={"STATE_DIR":str(STATE),"REGION_PROFILE":str(STATE/"region.json"),
         "SMS_DIR":"/var/lib/mesh-alert-hub-sms",**cfg}
    print("\n=== 5. Sprawdzenie ===")
    api_ok=as_bot(PYTHON,PROGRAM/"bot.py","--check-api",env=env)==0
    radio_ok=False
    if yes("Sprawdzić połączenie z Companion (bez TX)?",True):
        create=bool(r) and yes("Utworzyć wskazane kanały WYŁĄCZNIE w pustych slotach?",False)
        radio_ok=as_bot(PYTHON,PROGRAM/"setup_radio.py",*(["--create"] if create else []),env=env)==0
    run("systemctl","enable","--now",SERVICE)
    panel_ok=check_panel(ip,port)
    print("Panel HTTPS:", "OK" if panel_ok else "nie potwierdzono — sprawdź IP, port i logi")
    auto=any(x["policy"] in ("all","local") for x in r)
    if panel_ok and radio_ok and (api_ok or not auto):
        print("Tryb aktywny: odczyt radia i możliwość odpowiedzi/nadawania według tras. Przy automatycznych alertach może wysłać już znane aktualne ostrzeżenia.")
        if ask("Wpisz AKTYWUJ aby przełączyć na tryb aktywny (Enter = bezpieczny podgląd)")=="AKTYWUJ":
            configure_env(ENV,{"DRY_RUN":"0"},gid)
            run("systemctl","restart",SERVICE)
    else: print("Nie potwierdzono warunków aktywacji; DRY_RUN pozostaje włączony.")
    print(f"\nPanel: https://{ip}:{port}")
    print("Zainstaluj wyłącznie CA /etc/mesh-alert-hub-tls/ca.crt zgodnie z HTTPS.md.")
    print("Kod pierwszego uruchomienia: grep '^WEB_SETUP_CODE=' /etc/mesh-alert-hub-web.env")
    if ip=="127.0.0.1": print(f"SSH tunnel z PC: ssh -L {port}:127.0.0.1:{port} użytkownik@adres-VM")
    print("Status: systemctl status mesh-alert-hub --no-pager")
    print("Logi: journalctl -u mesh-alert-hub -f")
    print("Nie otwieraj portu panelu ani portu TCP Companion na WAN. Opcjonalna brama internetowa z 2FA: INTERNET.md i 2FA.md.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview",action="store_true",help="Wypełnij kreator bez instalowania i zapisywania ustawień")
    args=parser.parse_args()
    if not sys.stdin.isatty(): parser.error("Kreator wymaga terminala SSH; użyj ssh -t lub uruchom lokalnie.")
    try:
        if not args.preview: preflight()
        print("MeshAlertHub 3.0 | Kreator pierwszej instalacji")
        p,cfg,sources,r,ip,port=plan=collect()
        print("\n=== Podsumowanie ===")
        print(parse_profile(p).detail,"|",cfg["RADIO_TRANSPORT"],"|",cfg["TEST_LOCATION"])
        print("Źródła:",", ".join(k for k,v in sources.items() if v["enabled"]) or "brak")
        print("Kanały:",", ".join(f'{x["index"]}:{x["name"]} ({x["policy"]})' for x in r) or "brak TX")
        print(f"HTTPS: {ip}:{port} | domyślnie DRY_RUN=1")
        if args.preview: print("PODGLĄD: nie zmieniono systemu.");return 0
        if not yes("Zainstalować pakiety i uruchomić usługę, zgodnie z podsumowaniem?",False):
            print("Anulowano bez instalacji.");return 0
        preflight();do_install(plan);return 0
    except (KeyboardInterrupt,EOFError):
        print("\nPrzerwano. Jeżeli instalacja już się zaczęła, sprawdź stan i logi; nie uruchamiaj ponownie w ciemno.",file=sys.stderr)
        return 130
    except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError) as exc:
        print("Błąd:",exc,file=sys.stderr);return 1
if __name__=="__main__": raise SystemExit(main())
