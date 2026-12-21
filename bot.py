#!/usr/bin/env python3
"""MeshAlertHub v3.0.0 -- Python >= 3.10."""
import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from diagnostics import Diagnostics, COMMANDS, DEFAULT_TEST_LOCATION, label
from radio_usb import select_port, connect_radio, candidate_groups
from radio_ble import validate_ble,scan_ble
from radio_tcp import validate_tcp
from region_profile import Region,load_profile
from webpanel import Panel, serialize_commands
from channel_admin import load_routes,save_routes,validate_command_keys,is_public_route
from message_history import MessageHistory
from internet_public import publish
from alert_sources import SourceCatalog, get_custom

TZ = ZoneInfo("Europe/Warsaw")
AREAS = {"0663": "Lublin", "0609": "pow. lubelski", "0620": "pow. zamojski",
         "0618": "pow. tomaszowski"}
CITIES = {"lublin": ("Lublin", 51.25, 22.57), "zamosc": ("Zamość", 50.72, 23.25),
          "tomaszow": ("Tomaszów Lubelski", 50.45, 23.42)}
URLS = {"IMGW-M": "https://danepubliczne.imgw.pl/api/data/warningsmeteo",
        "IMGW-H": "https://danepubliczne.imgw.pl/api/data/warningshydro"}
IMPORT = ("RCB", "RSO")
LOG = logging.getLogger("alertbot")

def now():
    return datetime.now(TZ)

def dt(value):
    d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return d.replace(tzinfo=TZ) if d.tzinfo is None else d.astimezone(TZ)

def optional_dt(value):
    try:
        return dt(value) if value else None
    except (ValueError,TypeError,OverflowError):
        return None

def norm(s):
    s = str(s).lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))

def clean(s):
    if not isinstance(s, str):
        raise ValueError("Oczekiwano tekstu")
    return " ".join(s.split())

def digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def time_label(d):
    return "odwołania (brak daty)" if d.year == 9999 else d.strftime("%d.%m %H:%M")

def match_codes(codes,profile=None):
    if profile is not None:return profile.match(codes)
    if not isinstance(codes, list):
        raise ValueError("Kody TERYT muszą być listą")
    valid = [str(x) for x in codes]
    if any(not re.fullmatch(r"\d{2}|\d{4}|\d{7}", x) for x in valid):
        raise ValueError("Nieznany format TERYT")
    if "06" in valid:
        return "woj. lubelskie"
    return ", ".join(label for code, label in AREAS.items()
                     if any(c.startswith(code) for c in valid))

@dataclass(frozen=True)
class Alert:
    source: str
    area: str
    title: str
    start: datetime
    end: datetime
    detail: str
    test: bool = False
    level: str = ""
    published: datetime | None = None
    rso_alarm: bool = False

    @property
    def key(self):
        return digest(self.source, self.area, self.title, self.start.isoformat(),
                      self.end.isoformat(), self.detail, self.test)

    @property
    def message(self):
        prefix = "TEST (nie alert): " if self.test else ""
        return (f"{prefix}{self.source}: {self.title}; {self.area}; "
                f"od {time_label(self.start)} do {time_label(self.end)}. {self.detail}").strip()

def parse_imgw(source, rows, current=None, profile=None):
    # IMGW returns a message instead of a list when no meteo warning exists.
    if source == "IMGW-M" and rows == {"message": "Brak ostrzeżeń meteorologicznych"}:
        return []
    if not isinstance(rows, list):
        raise ValueError("API nie zwróciło listy")
    current = current or now()
    results = []
    for r in rows:
        if source == "IMGW-M":
            area = match_codes(r["teryt"],profile)
            if not area:
                continue
            start, end = dt(r["obowiazuje_od"]), dt(r["obowiazuje_do"])
            level = str(r["stopien"])
            title = f'{clean(r["nazwa_zdarzenia"])} st.{level}'
            detail = clean(r["tresc"])
        elif source == "IMGW-H":
            areas = r["obszary"]
            if not isinstance(areas, list):
                raise ValueError("Nieznana struktura obszarów hydro")
            matches = [clean(a["opis"]) for a in areas if norm(a["wojewodztwo"]) == (norm(profile.name) if profile is not None and profile.province else "lubelskie" if profile is None else "")]
            if not matches:
                continue
            area = "; ".join(sorted(set(matches)))
            start, end = dt(r["data_od"]), dt(r["data_do"])
            level = str(r["stopień"])
            title = clean(r["zdarzenie"]) + (f" st.{level}" if level in ("1", "2", "3") else "")
            detail = clean(r["przebieg"])
        else:
            raise ValueError(source)
        if end > current and end >= start:
            results.append(Alert(source, area, title, start, end, detail, level=level, published=optional_dt(r.get("opublikowano"))))
    return list({a.key: a for a in results}.values())

def parse_import(r, current=None, profile=None):
    current = current or now()
    source = str(r["source"]).upper()
    if source not in IMPORT:
        raise ValueError("Tylko RCB lub RSO")
    area = match_codes(r["teryt"],profile)
    if not area:
        return None
    if not isinstance(r.get("test", False), bool):
        raise ValueError("test musi być boolean")
    start, end = dt(r["issued"]), dt(r["expires"])
    if end <= current:
        return None
    if end < start or start > current:
        raise ValueError("Niepoprawny czas importu")
    content = clean(r["text"])
    if not content or len(content.encode()) > 1800:
        raise ValueError("Pusty lub zbyt długi komunikat")
    return Alert(source+" (przekaz)", area, "komunikat", start, end, content, r.get("test", False))

def chunks(s, limit=140):
    # Podział po spacjach; wyjątkowo długie słowo po znakach Unicode.
    parts, cur = [], ""
    for word in s.split():
        if len(word.encode()) > limit:
            if cur:
                parts.append(cur)
                cur = ""
            for char in word:
                if len((cur+char).encode()) > limit:
                    parts.append(cur)
                    cur = ""
                cur += char
        elif len((cur+" "+word).strip().encode()) <= limit:
            cur = (cur+" "+word).strip()
        else:
            parts.append(cur)
            cur = word
    if cur:
        parts.append(cur)
    return [f"{i+1}/{len(parts)} {p}" if len(parts)>1 else p for i,p in enumerate(parts)]

def fetch(url, params=None):
    if params:
        url += "?" + urlencode(params)
    with urlopen(Request(url, headers={"User-Agent":"MeshAlertHub/2.2"}), timeout=20) as r:
        raw = r.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("Odpowiedź API za duża")
    return json.loads(raw)

def weather(city, forecast=False, fetcher=fetch, profile=None):
    label, lat, lon = (profile.cities if profile is not None else CITIES)[city]
    data = fetcher("https://api.open-meteo.com/v1/forecast", {
        "latitude":lat, "longitude":lon, "timezone":profile.timezone if profile is not None else "Europe/Warsaw", "forecast_days":2,
        "current":"temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
        "daily":"temperature_2m_min,temperature_2m_max,precipitation_sum,wind_gusts_10m_max",
    })
    if forecast:
        d = data["daily"]
        i = 1
        return (f"Open-Meteo {label} {d['time'][i]}: {d['temperature_2m_min'][i]}–"
                f"{d['temperature_2m_max'][i]} C; opad {d['precipitation_sum'][i]} mm; "
                f"porywy {d['wind_gusts_10m_max'][i]} km/h.")
    c = data["current"]
    return (f"Open-Meteo {label} {c['time']}: {c['temperature_2m']} C; "
            f"wilg. {c['relative_humidity_2m']}%; wiatr {c['wind_speed_10m']} km/h; "
            f"opad {c['precipitation']} mm.")

class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY, ts INTEGER)")
        self.db.commit()
    def has(self, key):
        return self.db.execute("SELECT 1 FROM sent WHERE id=?", (key,)).fetchone() is not None
    def mark(self, key):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO sent VALUES (?,?)", (key,int(time.time())))
    def close(self):
        self.db.close()

def parse_command(payload, channel, profile=None):
    if payload.get("channel_idx") != channel:
        return None
    message = str(payload.get("text",""))
    if ":" in message:
        message = message.split(":",1)[1]
    command = norm(clean(message))
    if command == "test":
        return "!test"
    if profile is not None:
        match=re.fullmatch(r"!(pogoda|prognoza)(?: (.+))?",command)
        if match:
            city=profile.city(match[2])
            return "!"+match[1]+(" "+city if city else "") if not match[2] or city else None
    aliases = {"tomaszow lubelski":"tomaszow"}
    for old,new in aliases.items():
        if command.endswith(" "+old):
            command = command[:-len(old)]+new
    return command if re.fullmatch(r"!(ping|test|trasa|uptime|radio|statystyki|heard|repeater|status|alert|rcb|rso|imgw|pomoc|(?:pogoda|prognoza)(?: (?:lublin|zamosc|tomaszow))?)",command) else None

@dataclass
class Config:
    port: str = "auto"
    serial_number: str = ""
    channel: int = 1
    channel_name: str = "#alertylubelskie"
    state_dir: Path = Path("./state")
    poll: int = 300
    tx_gap: int = 40
    dry: bool = True
    rso: bool = True
    rcb: bool = True
    sms: bool = False
    sms_dir: Path = Path("/var/lib/mesh-alert-hub-sms")
    multi: bool = False
    local_channel: int = 4
    local_name: str = "#lublin"
    local_only: bool = True
    emergency: bool = False
    emergency_channel: int = 3
    emergency_name: str = "#emergency"
    cmd_gap: int = 45
    test_enabled: bool = False
    test_channel: int = 5
    test_location: str = DEFAULT_TEST_LOCATION
    queue_limit: int = 50
    scan_generic: bool = True
    transport: str = "usb"
    ble_address: str = ""
    ble_pin: str = field(default="",repr=False)
    history_enabled: bool = True
    history_days: int = 7
    history_limit: int = 0
    profile: Region|None = None
    tcp_host: str = ""
    tcp_port: int = 5000
    routes_enabled: bool = True

    @classmethod
    def from_env(cls):
        c = cls(os.getenv("RADIO_PORT","auto"),os.getenv("USB_SERIAL",""),
                int(os.getenv("CHANNEL","1")),os.getenv("CHANNEL_NAME","#mesh-alerts"),
                Path(os.getenv("STATE_DIR","./state")),int(os.getenv("POLL_SECONDS","300")),
                int(os.getenv("TX_GAP_SECONDS","40")),os.getenv("DRY_RUN","1")!="0",
                os.getenv("RSO_ENABLED","1")=="1",os.getenv("RCB_WEB_ENABLED","1")=="1",
                os.getenv("SMS_ENABLED","0")=="1",Path(os.getenv("SMS_DIR","/var/lib/mesh-alert-hub-sms")),
                os.getenv("MULTI_CHANNEL","0")=="1",int(os.getenv("LOCAL_CHANNEL","4")),
                os.getenv("LOCAL_CHANNEL_NAME","#local-alerts"),os.getenv("LOCAL_ONLY",os.getenv("LUBLIN_ONLY","1"))=="1",
                os.getenv("EMERGENCY_ENABLED","0")=="1",int(os.getenv("EMERGENCY_CHANNEL","3")),
                os.getenv("EMERGENCY_CHANNEL_NAME","#emergency"),int(os.getenv("CMD_GAP_SECONDS","45")),
                os.getenv("TEST_CHANNEL_ENABLED","0")=="1",int(os.getenv("TEST_CHANNEL","5")),os.getenv("TEST_LOCATION",DEFAULT_TEST_LOCATION),int(os.getenv("CMD_QUEUE_LIMIT","50")),os.getenv("RADIO_SCAN_GENERIC","1")=="1",os.getenv("RADIO_TRANSPORT","usb").strip().lower(),os.getenv("BLE_ADDRESS","").strip(),os.getenv("BLE_PIN",""),os.getenv("MESSAGE_HISTORY_ENABLED","1")=="1",int(os.getenv("MESSAGE_HISTORY_DAYS","7")),int(os.getenv("MESSAGE_HISTORY_LIMIT","0")))
        c.profile=load_profile(os.getenv("REGION_PROFILE",str(c.state_dir/"region.json")))
        c.tcp_host=os.getenv("TCP_HOST","").strip();c.tcp_port=int(os.getenv("TCP_PORT","5000"))
        c.routes_enabled=os.getenv("INITIAL_CHANNEL_ENABLED","0")=="1"
        if not 0 <= c.channel <= 39 or c.poll < 120 or c.tx_gap < 30 or c.cmd_gap < 30 or not c.channel_name:
            raise ValueError("Nieprawidłowa konfiguracja")
        if not c.test_location.strip() or len(c.test_location.encode("utf-8")) > 60 or not c.test_location.isprintable():
            raise ValueError("Niepoprawne TEST_LOCATION")
        if not 10 <= c.queue_limit <= 100:
            raise ValueError("CMD_QUEUE_LIMIT musi wynosic 10-100")
        if c.transport not in ("usb","ble","tcp"):
            raise ValueError("RADIO_TRANSPORT: usb, ble lub tcp")
        if c.transport=="ble":validate_ble(c.ble_address,c.ble_pin)
        if c.transport=="tcp":validate_tcp(c.tcp_host,c.tcp_port)
        if not 1<=c.history_days<=30 or not (c.history_limit==0 or 100<=c.history_limit<=10000):
            raise ValueError("Limit historii: 1–30 dni i 0 (bez limitu liczby) lub 100–10000 wpisów")
        c.routes()
        return c

    def routes(self):
        return load_routes(self.state_dir,self.base_routes(),Route)

    def base_routes(self):
        if self.channel_name.casefold() in ("#emergency","#test"):
            raise ValueError("#emergency i #test nie mogą być kanałami zwykłych alertów")
        routes=[Route(self.channel,self.channel_name,"all",True)] if self.routes_enabled else []
        if self.multi:
            routes.append(Route(self.local_channel,self.local_name,"local" if self.local_only else "all",True))
        if self.emergency:
            if not self.multi or self.emergency_name!="#emergency":
                raise ValueError("Kanał emergency wymaga trybu wielokanałowego")
            routes.append(Route(self.emergency_channel,self.emergency_name,"emergency",False))
        if self.test_enabled:
            routes.append(Route(self.test_channel,"#test","test",True))
        if any(not 0<=r.index<=39 or not r.name for r in routes):
            raise ValueError("Niepoprawny indeks kanału")
        if len({r.index for r in routes})!=len(routes) or len({r.name.casefold() for r in routes})!=len(routes):
            raise ValueError("Powtarzający się kanał")
        return routes

@dataclass(frozen=True)
class Route:
    index: int
    name: str
    policy: str
    commands: bool
    command_keys: tuple[str,...] | None = None

    def __post_init__(self):
        if self.command_keys is not None:
            object.__setattr__(self,"command_keys",validate_command_keys(self.command_keys))

@dataclass
class QueuedCommand:
    route: Route
    command: str
    metadata: dict
    sender: str
    response: str | None = None
    next_part: int = 0
    cancelled: bool = False

def command_allowed(route, cmd, profile=None):
    if not cmd or not route.commands or is_public_route(route) or route.policy=="emergency" or route.name.casefold()=="#emergency":
        return False
    if route.command_keys is not None:
        key=cmd.split()[0] if cmd.strip() else ""
        return key in route.command_keys and (cmd==key or (key in ("!pogoda","!prognoza") and cmd in {key+" "+city for city in (profile.cities if profile is not None else ("lublin","zamosc","tomaszow"))}))
    if cmd == "!pomoc":
        return True
    is_diagnostic = cmd in COMMANDS or cmd == "!ping"
    if is_diagnostic:
        return route.policy in ("test","all","local","manual") if profile is not None else route.name in ("#test", "#alertylubelskie")
    return route.policy != "test"

# Display and help are built from the same authorization rule used for RX.
COMMAND_CATALOG=(
    ("!pomoc","Lista komend tego kanału","!pomoc"),
    ("test / Test / !test","Test odbioru, lokalizacja, trasa, hops, RSSI i SNR","!test"),
    ("!ping","Odpowiedź PONG","!ping"),
    ("!trasa","Trasa i orientacyjne nazwy repeaterów","!trasa"),
    ("!radio","Parametry LoRa","!radio"),
    ("!uptime","Czas pracy procesu bota","!uptime"),
    ("!statystyki","Liczniki kanału i kolejka komend","!statystyki"),
    ("!heard","Ostatnio słyszani nadawcy kanału","!heard"),
    ("!repeater","Znane repeatery","!repeater"),
    ("!status","Ostatnie odczyty źródeł","!status"),
    ("!alert","Ostatnie znane alerty","!alert"),
    ("!rcb","Znane komunikaty RCB","!rcb"),
    ("!rso","Komunikaty RSO","!rso"),
    ("!imgw","Ostrzeżenia meteo i hydro","!imgw"),
    ("!pogoda [miasto]","Bieżąca pogoda; lokalizacje z profilu","!pogoda"),
    ("!prognoza [miasto]","Prognoza; lokalizacje z profilu","!prognoza"),
)

def command_catalog(route,profile=None):
    return [{"command":label,"description":description,"key":key}
            for label,description,key in COMMAND_CATALOG if command_allowed(route,key,profile)]

def in_lublin(a):
    # No guessing the county from an ambiguous basin or province-feed label.
    return a.area=="woj. lubelskie" or any(x.strip() in ("Lublin","pow. lubelski") for x in a.area.split(","))

def emergency_eligible(a,current=None):
    """Conservative opt-in. A freshness window is not official validity."""
    current=current or now()
    if getattr(a,"test",False) or a.end<=current:
        return False
    text=norm(a.title+" "+a.detail)
    if re.search(r"\b(?:cwiczeni\w*|trening\w*|test\w*|odwolano|odwolanie|brak zagrozenia|zakonczyl sie|zakonczyla sie)\b",text):
        return False
    # Require explicit emergency instructions; an alert headline alone is insufficient.
    directive=bool(re.search(r"\b(?:ewakuuj sie|nakaz ewakuacji|natychmiastowa ewakuacja|znajdz bezpieczne miejsce|udaj sie do schronu|ukryj sie)\b",text))
    if re.search(r"\bnie\s+(?:ewakuuj sie|ukrywaj sie|udawaj sie|szukaj schronienia)\b",text):
        directive=False
    if a.source in ("IMGW-M","IMGW-H"):
        stamp=getattr(a,"published",None)
        return bool(getattr(a,"level","")=="3" and stamp and 0<=(current-stamp).total_seconds()<=3600)
    if a.source=="RSO":
        stamp=getattr(a,"published",None)
        # rso_alarm is not a public severity standard; corroborate with explicit text.
        return bool(getattr(a,"rso_alarm",False) and directive and stamp and
                    0<=(current-stamp).total_seconds()<=1800 and a.start<=current)
    if a.source=="RCB gov.pl":
        return bool(getattr(a,"timed",False) and directive and 0<=(current-a.start).total_seconds()<=1800)
    return False

def route_allows(route,a,current=None,profile=None):
    if is_public_route(route):return False
    if route.policy=="all":
        return True
    if route.policy=="local":
        return profile.local(a.area) if profile is not None else in_lublin(a)
    if route.policy=="emergency":
        return emergency_eligible(a,current)
    return False

async def verify_routes(mc,cfg):
    from meshcore import EventType
    for route in cfg.routes():
        ch=await asyncio.wait_for(mc.commands.get_channel(route.index),15)
        if ch.type!=EventType.CHANNEL_INFO or ch.payload.get("channel_name")!=route.name:
            raise RuntimeError(f"Niezgodny kanał {route.index}; oczekiwano {route.name}. Nie nadano nic.")
        LOG.info("Kanał %d %s: OK (%s)",route.index,route.name,route.policy)

class Bot:
    def __init__(self, cfg):
        self.cfg = cfg
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        self.inbox = cfg.state_dir/"inbox"
        self.inbox.mkdir(exist_ok=True)
        self.store = Store(cfg.state_dir/"alerts.sqlite")
        self.messages=MessageHistory(cfg.state_dir,cfg.history_enabled,cfg.history_days,cfg.history_limit)
        self.snap = {}
        self.updated = {}
        self.failed_sources = set()
        self.source_catalog=SourceCatalog(cfg)
        self.source_revisions={}
        self.source_wake=asyncio.Event()
        self.routes = cfg.routes()
        self.public_route = None
        self.queue = asyncio.Queue(maxsize=cfg.queue_limit)
        self.active_command = None
        self.seen_commands = OrderedDict()
        self.last_cmd = 0
        self.diag = Diagnostics(cfg.test_location)
        self.radio_identity = None
        self.last_tx = time.monotonic()  # odczekaj także po restarcie
        self.lock = asyncio.Lock()
        self.tx_lock = asyncio.Lock()
        self.panel = Panel(self)

    def update_routes(self,routes):
        save_routes(self.cfg.state_dir,routes,self.cfg.base_routes())
        removed=[r for r in self.routes if r not in routes]
        self.routes=routes
        if self.active_command and self.active_command.route in removed:
            self.active_command.cancelled=True
        keep=[]
        while not self.queue.empty():
            item=self.queue.get_nowait()
            self.queue.task_done()
            if item.route not in removed:keep.append(item)
        for item in keep:self.queue.put_nowait(item)
        self.panel.cancel_removed(removed)

    def import_files(self):
        out = []
        for p in sorted(self.inbox.glob("*.json")):
            try:
                if p.stat().st_size > 8192:
                    raise ValueError("Za duży plik")
                a = parse_import(json.loads(p.read_text(encoding="utf-8")),profile=self.cfg.profile)
                if a:
                    out.append(a)
            except Exception:
                LOG.warning("Niepoprawny import: %s",p.name)
        return list({a.key:a for a in out}.values())

    def sms_files(self):
        from sources import Bulletin
        directory=self.cfg.sms_dir
        status=json.loads((directory/"status.json").read_text())
        checked=dt(status["checked"])
        if not 0 <= (now()-checked).total_seconds() <= 300:
            raise RuntimeError("Importer SMS nie ma świeżego odczytu")
        records=[]
        for p in directory.glob("*.json"):
            if p.name=="status.json":
                continue
            r=json.loads(p.read_text())
            if r.get("source")!="RCB SMS (niezweryfikowany)":
                continue
            a=Bulletin(r["source"],r["area"],r["title"],dt(r["start"]),dt(r["end"]),clean(r["detail"]))
            if a.start<=now()<a.end:
                records.append(a)
        return records

    def change_source(self,req):
        key=self.source_catalog.change(req)
        self.source_revisions[key]=self.source_revisions.get(key,0)+1
        self.snap.pop(key,None)
        self.updated.pop(key,None)
        self.failed_sources.discard(key)
        self.source_wake.set()
        LOG.info("Zmieniono konfigurację źródła %s",key)
        return key

    async def wait_source_poll(self):
        try:await asyncio.wait_for(self.source_wake.wait(),self.cfg.poll)
        except asyncio.TimeoutError:pass

    async def refresh(self):
        from sources import get_rso,get_rcb
        self.source_wake.clear()
        catalog={k:v.copy() for k,v in self.source_catalog.data.items()}
        async def update(label,fn,revision):
            def still_current():
                return self.source_catalog.enabled(label) and self.source_revisions.get(label,0)==revision
            try:
                result=await asyncio.to_thread(fn)
                if not still_current():return
                if label=="RSO":
                    result,fmt=result
                    LOG.info("RSO: format %s",fmt)
                self.snap[label]=result
                self.updated[label]=now()
                self.failed_sources.discard(label)
                LOG.info("%s: %d pasujących",label,len(result))
            except Exception as e:
                if still_current():
                    self.failed_sources.add(label)
                    if label.startswith("custom-"):
                        self.snap.pop(label,None)
                    LOG.warning("%s: błąd źródła (%s)",label,type(e).__name__)
        fns={source:lambda source=source,url=url:parse_imgw(source,fetch(url),profile=self.cfg.profile) for source,url in URLS.items()}
        fns.update({"RSO":get_rso if self.cfg.profile is None else lambda:get_rso(profile=self.cfg.profile),"RCB-web":get_rcb if self.cfg.profile is None else lambda:get_rcb(profile=self.cfg.profile),"SMS":self.sms_files,"import":self.import_files})
        for key,spec in catalog.items():
            if key.startswith("custom-"):
                fns[key]=lambda spec=spec:get_custom(spec,profile=self.cfg.profile)
        await asyncio.gather(*(update(key,fns[key],self.source_revisions.get(key,0)) for key,spec in catalog.items() if spec["enabled"]))

    def known(self):
        cutoff = max(900,self.cfg.poll*3)
        records = [a for src,rows in self.snap.items()
                if self.source_catalog.enabled(src) and src in self.updated and (now()-self.updated[src]).total_seconds() <= cutoff
                for a in rows if a.end > now()]
        return list({a.key:a for a in records}.values())

    def eligible(self,route,a):
        if not route_allows(route,a,profile=self.cfg.profile):
            return False
        if route.policy=="emergency":
            source="RCB-web" if a.source=="RCB gov.pl" else a.source
            stamp=self.updated.get(source)
            if source in self.failed_sources or stamp is None or not 0<=(now()-stamp).total_seconds()<=min(600,self.cfg.poll+60):
                return False
        return True

    async def send(self, mc, message, key=None, expires=None, require_current=False, route=None, max_parts=None, start_part=0, guard=None):
        from meshcore import EventType
        route=route or (self.routes[0] if self.routes else None)
        if route not in self.routes or is_public_route(route):
            return 0
        # No direct replies, test or unclassified send to emergency.
        if route.policy=="emergency" and not (key and require_current):
            return
        if route.policy in ("test","manual") and (key or require_current):
            return
        sent_parts=0
        async with self.tx_lock:
            for i,part in enumerate(chunks(message)):
                if i < start_part:
                    continue
                ident = digest(route.name,key,i,part) if key else None
                if ident and self.store.has(ident):
                    continue
                await asyncio.sleep(max(0,self.cfg.tx_gap-(time.monotonic()-self.last_tx)))
                # Configuration can acquire the radio during the TX gap.
                async with self.lock:
                    if self.panel.reconnect_requested or route not in self.routes or (guard is not None and not guard()):
                        return sent_parts
                    if expires and expires <= now():
                        return
                    if require_current and not any(a.key==key and self.eligible(route,a) for a in self.known()):
                        return
                    self.last_tx = time.monotonic()
                    result = await asyncio.wait_for(mc.commands.send_chan_msg(route.index,part),25)
                    if result.type != EventType.OK:
                        raise RuntimeError("Radio nie zaakceptowało wiadomości")
                    self.diag.tx[route.index] += 1
                    if ident:
                        self.store.mark(ident)
                    self.messages.tx(route,part)
                    LOG.info("Radio przyjęło: kanał %d %s, fragment %d",route.index,route.name,i+1)
                    sent_parts+=1
                    if max_parts and sent_parts>=max_parts:
                        return sent_parts
        return sent_parts

    async def poll_loop(self, mc):
        # Refresh independently of radio delivery; queued fragments must still
        # exist in the latest fresh snapshot before transmission.
        while True:
            await self.refresh()
            await self.wait_source_poll()

    def pending(self,a,route=None):
        route=route or self.routes[0]
        return any(not self.store.has(digest(route.name,a.key,i,part))
                   for i,part in enumerate(chunks(a.message)))

    async def delivery_loop(self,mc):
        while True:
            if self.panel.reconnect_requested:
                await asyncio.sleep(1)
                continue
            alerts=sorted(self.known(),key=lambda a:(not a.source.startswith("RCB"),-a.start.timestamp()))
            routes=sorted(self.routes,key=lambda r:r.policy!="emergency")
            pair=next(((r,a) for r in routes for a in alerts if self.eligible(r,a) and self.pending(a,r)),None)
            if pair:
                route,a=pair
                await self.send(mc,a.message,a.key,a.end,require_current=True,route=route,max_parts=1)
                # Re-evaluate the queue after each fragment, including urgent sources.
                await asyncio.sleep(0)
            else:
                await asyncio.sleep(3)

    def status(self):
        return " ".join(f"{spec.get('name',s)}: {self.updated[s]:%d.%m %H:%M}" if s in self.updated else f"{spec.get('name',s)}: brak odczytu"
                        for s,spec in self.source_catalog.data.items() if self.source_catalog.enabled(s))

    async def reply(self, request, route=None):
        if request == "!ping":
            return "PONG MeshAlertHub"
        if request == "!pomoc":
            route=route or Route(1,"#alertylubelskie","all",True)
            rows=command_catalog(route,self.cfg.profile)
            return " ".join("test/Test/!test" if row["key"]=="!test" else row["command"] for row in rows) or "Komendy wyłączone."
        if request == "!status":
            return "Bot online. Ostatnie poprawne odczyty: "+self.status()+". RCB web i SMS: publikacje/odbiór, nie status zagrożenia."
        if request in ("!alert","!rcb","!rso","!imgw"):
            a=self.known()
            if route and route.policy=="local":
                a=[x for x in a if self.eligible(route,x)]
            if request!="!alert":
                a=[x for x in a if x.source.startswith(request[1:].upper())]
            a=sorted(a,key=lambda x:x.start,reverse=True)
            if not a:
                return "Brak znanych świeżych komunikatów (nie dowód bezpieczeństwa). "+self.status()
            summaries=[f"{x.source} {x.start:%d.%m %H:%M}: {x.title}" for x in a[:3]]
            return f"Znane wpisy: {len(a)}. "+ "; ".join(summaries)+". Sprawdź oficjalne źródła."
        words = request.split(maxsplit=1)
        try:
            if self.cfg.profile is None:
                return await asyncio.to_thread(weather,words[1] if len(words)>1 else "lublin",words[0]=="!prognoza")
            city=self.cfg.profile.city(words[1] if len(words)>1 else None)
            if city is None:return "Ustaw lokalizacje pogodowe w profilu stacji."
            return await asyncio.to_thread(weather,city,words[0]=="!prognoza",profile=self.cfg.profile)
        except Exception:
            return "Open-Meteo: dane chwilowo niedostępne."

    def queue_depth(self):
        return self.queue.qsize() + int(self.active_command is not None)

    async def receive(self,event):
        from meshcore import EventType
        if getattr(event,"type",EventType.CHANNEL_MSG_RECV)!=EventType.CHANNEL_MSG_RECV:return
        payload=event.payload or {}
        route=next((r for r in self.routes if r.index==payload.get("channel_idx")),None)
        if payload.get("channel_idx")==0:
            if self.public_route is not None:
                self.messages.rx(self.public_route,payload)
            return
        if route is None:
            return
        if is_public_route(route):
            self.messages.rx(route,payload)
            return
        if route.policy!="emergency":
            self.diag.observe(route.index,payload)
        self.messages.rx(route,payload)
        cmd=parse_command(payload,route.index,self.cfg.profile)
        if not command_allowed(route,cmd,self.cfg.profile):
            return
        stamp=payload.get("sender_timestamp")
        text=payload.get("text","")
        # A channel packet may be received via different repeaters.
        # Dedup only if the device supplies the sender timestamp; without it do not guess.
        fingerprint=digest(route.index,stamp,text) if type(stamp) is int and stamp>0 else None
        clock=time.monotonic()
        while self.seen_commands and next(iter(self.seen_commands.values())) <= clock-900:
            self.seen_commands.popitem(last=False)
        if fingerprint is not None and fingerprint in self.seen_commands:
            LOG.info("Pominieto powtorzony pakiet komendy %s na %s",cmd,route.name)
            return
        if self.queue_depth() >= self.cfg.queue_limit:
            LOG.warning("Kolejka pelna (%s); nie przyjeto %s na %s",self.cfg.queue_limit,cmd,route.name)
            return
        if fingerprint is not None:
            self.seen_commands[fingerprint]=clock
            while len(self.seen_commands)>1024:
                self.seen_commands.popitem(last=False)
        sender=label(text.split(":",1)[0],24) if isinstance(text,str) and ":" in text else ""
        metadata={k:payload[k] for k in ("path_len","path_hash_mode","path","SNR","RSSI") if k in payload}
        self.queue.put_nowait(QueuedCommand(route,cmd,metadata,sender))
        self.diag.commands[route.index] += 1
        LOG.info("Komenda %s na %s; kolejka %s/%s",cmd,route.name,self.queue_depth(),self.cfg.queue_limit)

    async def command_loop(self,mc):
        while True:
            if self.active_command is None:
                self.active_command=await self.queue.get()
            item=self.active_command
            # Cooldown is applied to replies, not the incoming requests.
            await asyncio.sleep(max(0,self.cfg.cmd_gap-(time.monotonic()-self.last_cmd)))
            if item.cancelled or item.route not in self.routes:
                self.queue.task_done(); self.active_command=None; continue
            if item.response is None:
                answer = self.diag.answer(item.command,item.route.index,item.metadata) if item.command in COMMANDS else await self.reply(item.command,item.route)
                if item.command=="!statystyki":
                    answer += f" Kolejka: {self.queue_depth()}/{self.cfg.queue_limit}."
                item.response=(f"@{item.sender} | " if item.sender else "")+answer
            # Send one fragment per lock acquisition, so alert delivery can interleave.
            while not item.cancelled and item.route in self.routes and item.next_part < len(chunks(item.response)):
                sent=await self.send(mc,item.response,route=item.route,max_parts=1,start_part=item.next_part,guard=lambda:not item.cancelled)
                if item.cancelled or item.route not in self.routes:break
                if sent!=1:
                    if self.panel.reconnect_requested:
                        await asyncio.sleep(3)
                        continue
                    raise RuntimeError("Nie nadano fragmentu odpowiedzi")
                item.next_part+=1
                await asyncio.sleep(0)
            self.last_cmd=time.monotonic()
            self.queue.task_done()
            self.active_command=None
            if not item.cancelled:LOG.info("Odpowiedz przyjeta przez radio; pozostalo w kolejce %s",self.queue.qsize())

    async def verify_public(self,mc):
        self.public_route=None
        from meshcore import EventType
        try:
            result=await asyncio.wait_for(mc.commands.get_channel(0),6)
            if result.type==EventType.CHANNEL_INFO and result.payload.get("channel_idx")==0 and result.payload.get("channel_name","").casefold()=="public":
                self.public_route=Route(0,"Public","manual",False,())
                LOG.info("Public: odbiór aktywny, nadawanie zablokowane")
            else:LOG.warning("Public: slot 0 nie jest potwierdzonym kanałem Public")
        except Exception:
            LOG.warning("Public: nie udało się potwierdzić slotu 0; pozostałe kanały działają")

    async def session(self):
        from meshcore import EventType
        mc,port = await connect_radio(self.cfg)
        tasks = []
        try:
            await verify_routes(mc,self.cfg)
            await self.verify_public(mc)
            identity = mc.self_info.get("public_key")
            if self.radio_identity is not None and self.radio_identity != identity:
                raise RuntimeError("Inna tozsamosc radia po reconnect; sprawdz port i zrestartuj usluge")
            if identity:
                self.radio_identity = identity
            if self.panel.enabled:
                serialize_commands(mc)
            mc.set_decrypt_channel_logs(True)
            self.diag.radio = {k:mc.self_info.get(k) for k in ("radio_freq","radio_bw","radio_sf","radio_cr","tx_power")}
            self.diag.connected = True
            mc.subscribe(EventType.NEW_CONTACT,lambda e: self.panel.note_contact_change(e.payload or {}))
            mc.subscribe(EventType.ADVERTISEMENT,lambda e: self.panel.note_saved_advert(mc,e.payload or {}))
            mc.subscribe(EventType.RX_LOG_DATA,lambda e: self.diag.advert(e.payload or {}))
            try:
                contacts = await asyncio.wait_for(mc.commands.get_contacts(),12)
                if contacts.type == EventType.CONTACTS:
                    self.panel.contact_admin.adopt(mc,contacts.payload)
                    self.diag.contacts(mc.contacts,complete=True)
                else:
                    LOG.warning("Brak listy kontaktow; diagnostyka uzupełni sie z ogloszen")
            except Exception:
                LOG.warning("Nie pobrano kontaktow; bot dziala dalej")
            mc.subscribe(EventType.CHANNEL_MSG_RECV,self.receive)
            await asyncio.wait_for(mc.start_auto_message_fetching(),30)
            tasks = [asyncio.create_task(self.poll_loop(mc)),asyncio.create_task(self.delivery_loop(mc)),asyncio.create_task(self.command_loop(mc))]
            if self.panel.enabled:
                self.panel.attach(mc,port)
                tasks.append(asyncio.create_task(self.panel.monitor(mc)))
                tasks.append(asyncio.create_task(self.panel.manual_loop(mc)))
                tasks.append(asyncio.create_task(self.panel.auto_telemetry(mc)))
            while mc.is_connected and (self.cfg.transport!="usb" or Path(port).exists()):
                await asyncio.sleep(3)
                if self.panel.reconnect_requested:
                    # Wait until any current TX / radio config has completed. New TX is blocked.
                    async with self.lock:
                        raise RuntimeError("Reconnect Companion na żądanie operatora")
                for t in tasks:
                    if t.done():
                        t.result()
                        raise RuntimeError("Zadanie zakończone")
            raise RuntimeError("Połączenie Companion rozłączone")
        finally:
            self.diag.connected = False
            self.diag.contacts({},complete=True)
            self.public_route=None
            self.panel.detach()
            await self.panel.stop_telemetry()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            try:
                await asyncio.wait_for(mc.disconnect(),10)
            except Exception:
                LOG.warning("Błąd zamknięcia połączenia Companion")

    async def maintain_messages(self):
        while True:
            self.messages.maintenance()
            try:self.panel.rpt_history.maintenance()
            except Exception:pass
            await asyncio.sleep(600)

    async def run(self):
        if self.cfg.dry:
            LOG.info("DRY_RUN: tylko podgląd, nic nie nadaje ani nie zapisuje jako wysłane")
            while True:
                await self.refresh()
                for a in self.known():
                    for route in self.routes:
                        if self.eligible(route,a):
                            LOG.info("Podgląd [%s]: %s",route.name,a.message)
                await self.wait_source_poll()
        delay = 5
        while True:
            start = time.monotonic()
            try:
                await self.session()
            except Exception as e:
                LOG.warning("Sesja zakończona: %s; ponowna próba za %ss",e,delay)
                self.panel.note_failure(e,delay)
                if time.monotonic()-start > 120:
                    delay=5
                await asyncio.sleep(delay)
                delay=min(delay*2,60)

async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--check-api",action="store_true",help="Sprawdź API bez radia")
    parser.add_argument("--list-usb",action="store_true")
    parser.add_argument("--list-ble",action="store_true",help="Tylko skan BLE; najpierw zatrzymaj bota")
    parser.add_argument("--check-radio",action="store_true",help="Tylko sprawdź nazwy kanałów, nie nadaj")
    args=parser.parse_args()
    if args.list_ble:
        for r in await scan_ble():
            print(r["address"],r["name"],r["rssi"],"kandydat Companion/NUS (niezweryfikowany)" if r["candidate"] else "inne urządzenie")
        return
    if args.list_usb:
        from serial.tools import list_ports
        ports=list(list_ports.comports())
        branded,generic,_=candidate_groups(ports)
        for p in ports:
            kind="LoRa-kandydat" if p.device in branded else "ogolny mostek USB" if p.device in generic else "nie skanuje"
            print(p.device,p.description,p.manufacturer,p.serial_number,kind)
        return
    cfg=Config.from_env()
    if args.check_radio:
        mc,port=await connect_radio(cfg)
        try:
            await verify_routes(mc,cfg)
            print("Wszystkie aktywne kanały potwierdzone. Nie nadano nic.")
        finally:
            await mc.disconnect()
        return
    bot=Bot(cfg)
    maintenance=None
    public_task=None
    try:
        if args.check_api:
            await bot.refresh()
            print(bot.status())
            for a in bot.known():
                print(a.message)
            if cfg.profile and cfg.profile.default_city:
                print(await asyncio.to_thread(weather,cfg.profile.default_city,False,profile=cfg.profile))
                print(await asyncio.to_thread(weather,cfg.profile.default_city,True,profile=cfg.profile))
            if any(s not in bot.updated for s,v in bot.source_catalog.data.items() if v["enabled"]):
                raise SystemExit(1)
        else:
            bot.panel.start()
            maintenance=asyncio.create_task(bot.maintain_messages())
            public_task=asyncio.create_task(publish(bot.panel))
            await bot.run()
    finally:
        if public_task:
            public_task.cancel()
            await asyncio.gather(public_task,return_exceptions=True)
        if maintenance:
            maintenance.cancel()
            await asyncio.gather(maintenance,return_exceptions=True)
        await bot.panel.close()
        bot.store.close()

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main())
