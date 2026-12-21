"""Local, authenticated HTTP dashboard. The bot remains the only owner of USB."""
import asyncio
from collections import deque
import secrets
import ssl
import hmac
import ipaddress
import re
import copy
import json
import logging
import math
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit, parse_qs
from webauth import Auth
from webprefs import public_appearance
from contacts_admin import ContactAdmin
from diagnostics import label
from tvheadend_relay import TVHRelay
from iptv import IPTVStore, MAX_BODY as IPTV_MAX_BODY
from gateway_security import Security, identity, REMOTE, TRUST, cookie, digest, cookie_value
from channel_admin import add_spec, secret_matches, parse_command_selection, POLICIES, is_public_route
from radio_usb import describe_usb
from radio_ble import adapters
from rpt_admin import RepeaterAdmin
from rpt_history import Schedule,TelemetryHistory,valid_key
from alert_sources import BUILTIN
from journal_reader import read_snapshot

LOG = logging.getLogger("alertbot.web")
RADIO_FIELDS = ("name","radio_freq","radio_bw","radio_sf","radio_cr","tx_power","max_tx_power")
STAT_FIELDS = {
    "device": ("model","ver","fw_build","fw ver","max_channels","max_contacts","path_hash_mode"),
    "core": ("battery_mv","uptime_secs","errors","queue_len"),
    "radio": ("noise_floor","last_rssi","last_snr","tx_air_secs","rx_air_secs"),
    "packets": ("recv","sent","flood_tx","direct_tx","flood_rx","direct_rx","recv_errors"),
    "battery": ("level","used_kb","total_kb"),
}
ASSETS = {"assets/panel.css": ("panel.css","text/css"), "assets/panel.js":("panel.js","application/javascript"),
          "":("panel.html","text/html")}

def finite(v):
    return type(v) in (float,int) and math.isfinite(v)

def fields(payload, keys):
    return {k:v for k in keys if (v:=payload.get(k)) is None or finite(v) or isinstance(v,str)}

def path_hash_mode(payload):
    # DEVICE_INFO explicitly reports the mode on compatible firmware.
    # Do NOT use get_path_hash_mode(): meshcore 2.3.25 returns 0 even
    # when the response is missing/error, which would fake support.
    mode=payload.get("path_hash_mode") if isinstance(payload,dict) else None
    return mode if type(mode) is int and mode in (0,1,2) else None

def device_fields(payload):
    if not isinstance(payload,dict):return None
    result=fields(payload,STAT_FIELDS["device"])
    result["path_hash_mode"]=path_hash_mode(payload)
    return result

def temperatures(payload, identity):
    # Local response must match this companion's six-byte key prefix.
    if not isinstance(identity,str) or len(identity)<12 or str(payload.get("pubkey_pre","")).lower()!=identity[:12].lower():
        return []
    readings=payload.get("lpp")
    if not isinstance(readings,list): return []
    return [{"channel":r.get("channel"),"celsius":r["value"]} for r in readings
            if isinstance(r,dict) and r.get("type")=="temperature" and finite(r.get("value"))
            and type(r.get("channel")) is int and -100<=r["value"]<=200][:16]

def validate_change(data, current):
    if not isinstance(data,dict) or data.get("confirm") is not True:
        raise ValueError("Potwierdź zmianę parametrów.")
    kind=data.get("kind")
    if kind=="name" and set(data)=={"kind","confirm","name"}:
        value=data["name"]
        if not isinstance(value,str) or not value.strip() or not value.isprintable() or len(value.encode())>31:
            raise ValueError("Nazwa: 1–31 bajtów UTF-8, bez znaków sterujących.")
        return kind,(value,),{"name":value}
    if kind=="power" and set(data)=={"kind","confirm","power"}:
        value=data["power"]
        maxpower=current.get("max_tx_power")
        if type(value) is not int or type(maxpower) is not int or not 0<=value<=min(22,maxpower):
            raise ValueError("Moc poza zakresem panelu lub urządzenia.")
        return kind,(value,),{"tx_power":value}
    if kind=="path_hash" and set(data)=={"kind","confirm","bytes"}:
        value=data["bytes"]
        if type(value) is not int or value not in (1,2,3):
            raise ValueError("Wielkość identyfikatora: 1, 2 albo 3 bajty.")
        if path_hash_mode(current) is None:
            raise ValueError("Firmware nie potwierdził obsługi Path Hash Size.")
        return kind,(value-1,),{"path_hash_mode":value-1}
    if kind=="radio" and set(data)=={"kind","confirm","freq","bw","sf","cr"}:
        freq,bw,sf,cr=(data[k] for k in ("freq","bw","sf","cr"))
        if not finite(freq) or not finite(bw) or bw not in (62.5,125,250) or type(sf) is not int or not 7<=sf<=12 or type(cr) is not int or not 5<=cr<=8:
            raise ValueError("Nieprawidłowe BW, SF, CR lub częstotliwość.")
        if abs(freq*1000-round(freq*1000))>0.00001 or freq-bw/2000<869.4-1e-8 or freq+bw/2000>869.65+1e-8:
            raise ValueError("Panel ogranicza całe pasmo sygnału do 869,400–869,650 MHz, krok 1 kHz.")
        return kind,(freq,bw,sf,cr),dict(zip(("radio_freq","radio_bw","radio_sf","radio_cr"),(freq,bw,sf,cr)))
    raise ValueError("Nieznany rodzaj zmiany.")

def same_value(a,b):
    return abs(a-b)<0.0005 if finite(a) and finite(b) else a==b

class TLSHTTPServer(HTTPServer):
    def __init__(self,address,handler,context):
        self.tls_context=context
        super().__init__(address,handler)
    def get_request(self):
        sock,addr=super().get_request()
        try:
            sock.settimeout(5)
            return self.tls_context.wrap_socket(sock,server_side=True),addr
        except BaseException:
            sock.close()
            raise

def tls_context_from_env():
    enabled=os.getenv("WEB_TLS_ENABLED","0")
    if enabled not in ("0","1"):raise ValueError("WEB_TLS_ENABLED musi być 0 lub 1")
    if enabled=="0":return None
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(os.getenv("WEB_TLS_CERT","/etc/mesh-alert-hub-tls/server.crt"),
                        os.getenv("WEB_TLS_KEY","/etc/mesh-alert-hub-tls/server.key"))
    return ctx

class Panel:
    def __init__(self,bot):
        self.bot=bot
        self.contact_admin=ContactAdmin()
        self.contact_refresh_needed=False
        self.iptv=IPTVStore(bot.cfg.state_dir/'iptv.json')
        self.tvh=TVHRelay()
        self.mc=None
        self.port=None
        self.info={}
        self.stats={}
        self.temps=[]
        self.temperature_status="brak odczytu"
        self.last_poll=None
        self.job=None
        self.port_switch=None
        self.port_error=None
        self.pending=None
        self.reconnects=0
        self.history=[]
        self.server=None
        self.thread=None
        self.loop=None
        self.enabled=False
        self.tls_context=None
        self.public_status_enabled=True
        self.auth=None
        self.gateway_ip=None
        self.gateway_token=None
        self.gateway_security=None
        self.slots=[]
        self.manual_queue=deque()
        self.manual_history=deque(maxlen=50)
        self.manual_active=None
        self.telemetry_task=None
        self.telemetry_job=None
        self.telemetry_last=-1e9
        self.rpt_admin=RepeaterAdmin(self)
        self.rpt_schedule=Schedule(self.bot.cfg.state_dir)
        self.rpt_history=TelemetryHistory(self.bot.cfg.state_dir)
        self.rpt_due={}
        self.reconnect_requested=False
        self.usb_status="oczekiwanie na połączenie"
        self.last_usb_error=None
        self.usb_since=None
        self.usb_ports=[]
        self.usb_scan_at=0

    def attach(self,mc,port):
        self.mc,self.port=mc,port
        if self.contact_admin.read_at is None:self.contact_refresh_needed=True
        self.reconnect_requested=False
        self.usb_status="połączono i zweryfikowano Companion "+{"usb":"USB","ble":"Bluetooth","tcp":"TCP"}[self.bot.cfg.transport]
        self.last_usb_error=None
        self.usb_since=time.monotonic()
        self.info=fields(mc.self_info,RADIO_FIELDS)
        self.stats={}
        self.temps=[]
        self.temperature_status="brak odczytu"
        self.last_poll=None
        self.slots=[]

    def detach(self):
        self.rpt_admin.detach()
        self.contact_admin.detach()
        self.contact_refresh_needed=False
        if self.telemetry_task and not self.telemetry_task.done():
            self.telemetry_task.cancel()
            if self.telemetry_job and not self.telemetry_job["done"]:self.telemetry_job.update(done=True,ok=False,state="przerwano: rozłączenie")
        if self.mc is not None:
            self.reconnects+=1
        self.mc=None
        self.reconnect_requested=False
        self.usb_since=None
        self.usb_status="rozłączono; oczekiwanie na reconnect"
        self.slots=[]
        for item in self.manual_queue:
            item["state"]="anulowano: połączenie rozłączone"
        self.manual_queue.clear()
        if self.manual_active:
            self.manual_active["state"]="przerwano: ostatni fragment mógł zostać nadany"
        if self.job and self.job["state"] in ("oczekuje","wykonywanie"):
            self.finish_job("przerwano; sprawdź ustawienia po reconnect",False)
        self.pending=None
        self.info={}
        self.stats={}
        self.temps=[]
        self.temperature_status="radio odłączone"
        self.last_poll=None

    def note_failure(self,error,delay):
        self.last_usb_error=type(error).__name__
        self.usb_status=f"oczekiwanie na ponowną próbę ({delay}s); szczegóły w logach"

    async def usb_request(self,data):
        if data.get("kind")=="scan":
            await self.refresh_usb()
            return {"status":"odczytano metadane portów; bez otwierania USB"}
        if data.get("kind")!="reconnect" or data.get("confirm") is not True:
            raise ValueError("Potwierdź ponowne połączenie")
        if not self.mc or not self.bot.diag.connected or self.bot.cfg.dry:
            raise ValueError("Radio offline lub tryb podglądu; reconnect jest automatyczny")
        if self.reconnect_requested or self.pending is not None or (self.job and self.job["state"]=="wykonywanie"):
            raise ValueError("Inna operacja trwa")
        self.reconnect_requested=True
        self.usb_status="oczekuje na zakończenie nadawania / rozłączenie"
        return {"status":self.usb_status}

    async def refresh_usb(self):
        try:
            self.usb_ports=await asyncio.wait_for(asyncio.to_thread(describe_usb,self.bot.cfg),3)
        except Exception:
            self.usb_ports=[]
        self.usb_scan_at=time.time()

    async def public_snapshot(self):
        """Strict allowlist, independent of administrative snapshot."""
        b=self.bot
        connected=bool(self.mc and b.diag.connected)
        core=self.stats.get("core") or {}
        battery=self.stats.get("battery") or {}
        mv=core.get("battery_mv")
        if mv is None:mv=battery.get("level")
        # No device/node identifiers, topology, message or alert text, addresses,
        # settings, custom URLs, credentials or per-channel counters.
        sources=[]
        for key,label in (("IMGW-M","IMGW meteorologiczne"),("IMGW-H","IMGW hydrologiczne"),("RSO","RSO regionalne"),("RCB-web","RCB gov.pl")):
            enabled=b.source_catalog.enabled(key)
            stamp=b.updated.get(key)
            fresh=enabled and key not in b.failed_sources and stamp is not None and 0<=(time.time()-stamp.timestamp())<=max(900,b.cfg.poll*3)
            count=len([row for row in b.snap.get(key,[]) if row.end.timestamp()>time.time()]) if fresh else None
            sources.append({"label":label,"state":"off" if not enabled else "ok" if fresh else "error" if key in b.failed_sources else "waiting","count":count})
        return {"radio":"preview" if b.cfg.dry else "online" if connected else "offline",
                "uptime":int(time.monotonic()-b.diag.started),
                "temperature":next((r["celsius"] for r in self.temps if finite(r.get("celsius"))),None) if connected else None,
                "battery_v":round(mv/1000,3) if connected and finite(mv) and mv>0 else None,
                "sources":sources,"updated_at":time.time(),
                "appearance":public_appearance(self.auth.preferences.data if self.auth else {})}

    def repeater_rows(self):
        """Select only confirmed stored contacts; keep heard adverts as informational."""
        now=time.monotonic()
        known={}
        for k,r in self.bot.diag.repeaters.items():
            if valid_key(k):
                known[k.lower()]={"key":k.lower(),"name":r["name"],"contact":False,
                    "seen_seconds":max(0,int(now-r["seen"])) if r["seen"] is not None else None}
        contacts=getattr(self.mc,"contacts",{}) if self.mc and self.bot.diag.connected else {}
        if isinstance(contacts,dict):
            for r in contacts.values():
                if not isinstance(r,dict) or r.get("type")!=2 or not valid_key(r.get("public_key")):continue
                k=r["public_key"].lower()
                known[k]={"key":k,"name":label(r.get("adv_name"),80),"contact":True,
                    "seen_seconds":known.get(k,{}).get("seen_seconds")}
        return sorted(known.values(),key=lambda r:(not r["contact"],r["name"].casefold(),r["key"]))

    def note_contact_change(self,payload):
        self.bot.diag.new_contact(payload)
        # NEW_CONTACT can describe an unaccepted advert; confirm by a local full read.
        if payload.get("type")==2:self.contact_refresh_needed=True

    def note_saved_advert(self,mc,payload):
        # Firmware can announce an auto-added contact with ADVERTISEMENT, not NEW_CONTACT.
        k=payload.get("public_key")
        if valid_key(k) and not any(str(existing).lower()==k.lower() for existing in getattr(mc,"contacts",{})):
            self.contact_refresh_needed=True

    async def snapshot(self):
        from bot import command_catalog, COMMAND_CATALOG
        b=self.bot
        if time.time()-self.usb_scan_at>=15:
            await self.refresh_usb()
        sources=[]
        for key,spec in b.source_catalog.data.items():
            name,url=BUILTIN.get(key,(spec.get("name"),spec.get("url")))
            sources.append({"id":key,"name":key if key in BUILTIN else name,"label":name,"url":url,
                "custom":key not in BUILTIN,"format":spec.get("format"),"enabled":spec["enabled"],
                "failed":key in b.failed_sources,"updated":b.updated[key].isoformat() if key in b.updated else None,
                "count":len(b.snap[key]) if key in b.snap else None})
        try:rpt_nodes=self.rpt_history.nodes()
        except Exception:rpt_nodes=[]
        return copy.deepcopy({"version":"3.0.0","region":b.cfg.profile.detail if b.cfg.profile else "Profil zgodności","command_options":[{"command":label,"description":desc,"key":key} for label,desc,key in COMMAND_CATALOG],"connected":bool(self.mc and b.diag.connected),"dry_run":b.cfg.dry,
                "https":self.tls_context is not None,"gateway_enabled":bool(self.gateway_token),"public_status_enabled":self.public_status_enabled,"web_port":self.server.server_port if self.server else None,"web_port_error":self.port_error,"port":self.port,"info":self.info,"stats":self.stats,"temperatures":self.temps,
                "temperature_status":self.temperature_status,"last_poll":self.last_poll,
                "uptime":int(time.monotonic()-b.diag.started),"reconnects":self.reconnects,
                "queue":b.queue_depth(),"limit":b.cfg.queue_limit,
                "tx_gap":b.cfg.tx_gap,"cmd_gap":b.cfg.cmd_gap,"poll":b.cfg.poll,
                "repeaters":self.repeater_rows(),
                "rpt_contacts":{"read_at":self.contact_admin.read_at,"job":self.contact_admin.job},
                "telemetry_job":self.telemetry_job,"rpt_schedule":self.rpt_schedule.data,"rpt_nodes":rpt_nodes,"public_rx":bool(b.public_route and b.diag.connected),"unread_count":b.messages.unread_count(),
                "channels":[{"read_only":is_public_route(r),"name":r.name,"index":r.index,"policy":r.policy,"commands_enabled":r.commands,
                    "rx":b.diag.rx[r.index],"tx":b.diag.tx[r.index],"commands":b.diag.commands[r.index],
                    "available_commands":command_catalog(r,b.cfg.profile)} for r in b.routes],
                "usb":{"protocol":"MeshCore Companion "+{"usb":"USB","ble":"Bluetooth","tcp":"TCP"}[b.cfg.transport],
                    "transport":b.cfg.transport,"baud":115200 if b.cfg.transport=="usb" else None,
                    "selection":b.cfg.port if b.cfg.transport=="usb" else b.cfg.ble_address if b.cfg.transport=="ble" else f"{b.cfg.tcp_host}:{b.cfg.tcp_port}",
                    "serial_filter":b.cfg.serial_number,"scan_generic":b.cfg.scan_generic,"ports":self.usb_ports,
                    "ble_address":b.cfg.ble_address if b.cfg.transport=="ble" else None,"pairing_pin_configured":bool(b.cfg.ble_pin) if b.cfg.transport=="ble" else False,
                    "adapters":adapters(),
                    "scan_at":self.usb_scan_at,"state":self.usb_status,"last_error":self.last_usb_error,
                    "connected_seconds":int(time.monotonic()-self.usb_since) if self.usb_since is not None else None,
                    "reconnect_requested":self.reconnect_requested},
                "sources":sources,"job":self.job,"history":self.history[-40:],
                "slots":self.slots,"manual_pending":len(self.manual_queue)+int(self.manual_active is not None),
                "manual_messages":[{k:v for k,v in m.items() if k not in ("route","message")} for m in self.manual_history]})

    async def source_request(self,data):
        key=self.bot.change_source(data)
        return {"ok":True,"id":key,"enabled":self.bot.source_catalog.enabled(key)}

    async def message_list(self,query):
        allowed={"channel","direction","search","before","unread"}
        if not set(query)<=allowed or any(len(v)!=1 for v in query.values()):
            raise ValueError("Nieprawidłowy filtr")
        val=lambda k,default="":query.get(k,[default])[0]
        unread=val("unread","0")
        if unread not in ("0","1"):raise ValueError("Nieprawidłowy filtr odczytu")
        result=self.bot.messages.query(val("channel"),val("direction"),val("search"),int(val("before","0")),unread=unread=="1")
        result["channels"]=sorted(set(result["channels"])|{r.name for r in self.bot.routes})
        if self.bot.public_route:result["channels"]=sorted(set(result["channels"])|{"Public"})
        result["write_error"]=self.bot.messages.error
        return result

    async def message_read(self,data):
        return {"marked":self.bot.messages.mark_read(data.get("ids"))}

    async def message_clear(self,data):
        if data.get("confirm") is not True:raise ValueError("Potwierdź usunięcie historii")
        self.bot.messages.clear()
        return {"ok":True}

    def cancel_removed(self,removed):
        for item in list(self.manual_queue):
            if item["route"] in removed:
                item["state"]="anulowano: kanał wyłączony"
                self.manual_queue.remove(item)
        if self.manual_active and self.manual_active["route"] in removed:
            self.manual_active["state"]="anulowano: kanał wyłączony (fragment w toku mógł zostać nadany)"

    def start_job(self,kind):
        self.job={"id":secrets.token_hex(8),"state":"oczekuje","kind":kind,
                  "time":time.time(),"progress":10,"detail":"Oczekiwanie na radio","done":False,"ok":None}

    def job_step(self,progress,detail):
        self.job.update(progress=progress,detail=detail)

    def finish_job(self,state,ok):
        self.job.update(state=state,detail=state,progress=100,done=True,ok=ok)

    async def channel_request(self,data):
        from bot import Route
        if data.get("confirm") is not True:
            raise ValueError("Potwierdź operację")
        if self.pending is not None or (self.job and self.job["state"]=="wykonywanie"):
            raise ValueError("Inna zmiana czeka na wykonanie")
        kind=data.get("kind")
        if kind=="remove":
            idx=data.get("index")
            route=next((r for r in self.bot.routes if r.index==idx),None) if type(idx) is int else None
            if not route:raise ValueError("Kanał nie jest aktywny")
            # No hardware writes; even offline a misconfigured route can be disabled.
            self.bot.update_routes([r for r in self.bot.routes if r!=route])
            self.start_job("channel_remove")
            self.finish_job("Wyłączono z nadawania: "+route.name,True)
            return dict(self.job)
        if kind=="edit":
            idx=data.get("index")
            old=next((r for r in self.bot.routes if r.index==idx),None) if type(idx) is int else None
            if old is None or data.get("name")!=old.name:
                raise ValueError("Kanał zmienił się — odśwież listę")
            if is_public_route(old):raise ValueError("Public / slot 0 jest tylko do odbioru")
            if old.policy=="emergency" or old.name.casefold()=="#emergency":
                raise ValueError("#emergency wymaga jawnej konfiguracji poza panelem")
            policy=data.get("policy")
            if not isinstance(policy,str) or policy not in POLICIES-{"emergency"}:
                raise ValueError("Nieprawidłowy tryb nadawania")
            keys=parse_command_selection(data)
            if keys is None:
                raise ValueError("Wybierz listę komend")
            route=Route(old.index,old.name,policy,bool(keys),keys)
            self.bot.update_routes([route if r==old else r for r in self.bot.routes])
            self.start_job("channel_edit")
            self.finish_job("Zapisano ustawienia: "+old.name,True)
            LOG.info("Panel: edytowano kanał %s (slot %s)",old.name,idx)
            return dict(self.job)
        if self.reconnect_requested or not self.mc or not self.bot.diag.connected or self.bot.cfg.dry:
            raise ValueError("Radio nie jest gotowe")
        if kind=="add":
            idx,name,policy,commands,keys=add_spec(data)
            route=Route(idx,name,policy,commands,keys)
            if any(r.index==idx or r.name.casefold()==name.casefold() for r in self.bot.routes):
                raise ValueError("Slot lub nazwa już aktywne; najpierw wyłącz poprzednią trasę")
            spec=("channel_add",(route,),{})
        elif kind=="scan":
            spec=("channel_scan",(),{})
        else:raise ValueError("Nieznana operacja kanału")
        self.start_job(spec[0])
        self.pending=(self.mc,spec,time.monotonic()+120)
        return dict(self.job)

    async def read_slot(self,mc,index):
        from meshcore import EventType
        result=await asyncio.wait_for(mc.commands.get_channel(index),6)
        payload=result.payload or {}
        if result.type!=EventType.CHANNEL_INFO or payload.get("channel_idx")!=index or not isinstance(payload.get("channel_name"),str):
            raise RuntimeError(f"Nie można potwierdzić slotu {index}")
        return payload

    async def scan_slots(self,mc):
        from meshcore import EventType
        data=await self.query(mc,"send_device_query",EventType.DEVICE_INFO)
        n=(data or {}).get("max_channels")
        # No guessing that unsupported slot is empty.
        n=min(n,40) if type(n) is int and n>0 else 40
        self.slots=[]
        for index in range(n):
            self.job_step(15+int(80*index/n),f"Odczyt slotu {index+1} z {n}")
            try:
                payload=await self.read_slot(mc,index)
                self.slots.append({"index":index,"name":payload["channel_name"]})
            except Exception:
                self.slots.append({"index":index,"name":None})
                if not data or not data.get("max_channels"):break
            await asyncio.sleep(.05)
        if not any(s["name"] is not None for s in self.slots):
            raise RuntimeError("Radio nie udostępniło listy slotów")

    async def add_channel(self,mc,route):
        from meshcore import EventType
        if any(r.index==route.index or r.name.casefold()==route.name.casefold() for r in self.bot.routes):
            raise RuntimeError("Kanał już aktywny")
        self.job_step(35,f"Sprawdzanie slotu {route.index}")
        payload=await self.read_slot(mc,route.index)
        existing=payload["channel_name"]
        if existing and existing!=route.name:
            raise RuntimeError("Slot zajęty: nie nadpisuję istniejącego kanału")
        if not existing:
            if not route.name.startswith("#"):raise RuntimeError("Nowy pusty slot: tylko hashtag; prywatny kanał skonfiguruj w aplikacji MeshCore")
            self.job_step(55,"Zapisywanie kanału w radiu")
            r=await asyncio.wait_for(mc.commands.set_channel(route.index,route.name),12)
            if r.type!=EventType.OK:raise RuntimeError("Radio nie potwierdziło utworzenia")
            self.job_step(75,"Potwierdzanie nazwy i klucza kanału")
            payload=await self.read_slot(mc,route.index)
        if payload["channel_name"]!=route.name or not secret_matches(payload,route.name):
            raise RuntimeError("Nazwa lub klucz hashtag nie zgadza się po odczycie")
        self.job_step(90,"Zapisywanie konfiguracji bota")
        self.bot.update_routes([*self.bot.routes,route])
        self.slots=[s for s in self.slots if s["index"]!=route.index]+[{"index":route.index,"name":route.name}]
        self.slots.sort(key=lambda s:s["index"])

    async def telemetry_request(self,data):
        if self.rpt_admin.reserved():raise ValueError("Trwa sesja administracyjna RPT")
        if not self.mc or not self.bot.diag.connected or self.reconnect_requested or self.bot.cfg.dry:
            raise ValueError("Radio nie jest gotowe")
        if data.get("confirm") is not True:raise ValueError("Potwierdź jednorazowe zapytanie")
        key,mode,password=data.get("key"),data.get("mode"),data.get("password","")
        if not isinstance(key,str) or not re.fullmatch(r"[a-fA-F0-9]{64}",key) or mode not in ("status","telemetry","both"):
            raise ValueError("Wybierz zapisany repeater i rodzaj odczytu")
        if not isinstance(password,str) or len(password.encode())>64 or not password.isprintable() and password!="":
            raise ValueError("Nieprawidłowe hasło repeatera")
        if self.telemetry_task and not self.telemetry_task.done():raise ValueError("Trwa poprzednie zapytanie")
        if time.monotonic()-self.telemetry_last<30:raise ValueError("Odczekaj 30 sekund między zapytaniami")
        contacts=getattr(self.mc,"contacts",{})
        contact=next((r for r in contacts.values() if isinstance(r,dict) and str(r.get("public_key","")).lower()==key.lower() and r.get("type")==2),None)
        if contact is None:raise ValueError("Repeater musi być zapisanym kontaktem Companion")
        self.telemetry_last=time.monotonic()
        self.telemetry_job={"id":secrets.token_hex(8),"key":key.lower(),"name":str(contact.get("adv_name","Repeater"))[:80],
                            "state":"oczekuje na odstęp TX","done":False,"ok":None,"time":time.time(),"mode":mode,"data":[]}
        self.telemetry_task=asyncio.create_task(self.run_telemetry(self.mc,dict(contact),mode,password,self.telemetry_job))
        return {"id":self.telemetry_job["id"],"state":self.telemetry_job["state"]}

    async def remote_tx(self,mc,job,state,fn,*args):
        # Shared TX spacing, including remote queries. No automatic retries.
        job["state"]="oczekuje na wolne radio: "+state
        async with self.bot.tx_lock:
            await asyncio.sleep(max(0,self.bot.cfg.tx_gap-(time.monotonic()-self.bot.last_tx)))
            async with self.bot.lock:
                if self.mc is not mc or not mc.is_connected or self.reconnect_requested:
                    raise RuntimeError("Radio rozłączone")
                job["state"]=state
                self.bot.last_tx=time.monotonic()
                return await asyncio.wait_for(fn(*args,timeout=25),33)

    async def run_telemetry(self,mc,contact,mode,password,job):
        from meshcore import EventType
        try:
            if password:
                login=await self.remote_tx(mc,job,"logowanie do repeatera",mc.commands.send_login_sync,contact,password)
                if not login or login.type!=EventType.LOGIN_SUCCESS or str(login.payload.get("pubkey_prefix","")).lower()!=job["key"][:12]:
                    raise RuntimeError("Brak potwierdzenia logowania właściwego repeatera")
            password="" # not retained in any state file or response
            rows=[];fail=[]
            for kind in (("status","telemetry") if mode=="both" else (mode,)):
                if kind=="status":
                    result=await self.remote_tx(mc,job,"oczekuje na status",mc.commands.req_status_sync,contact)
                    if not isinstance(result,dict):
                        fail.append("status");continue
                    keys=("bat","uptime","last_rssi","last_snr","noise_floor","nb_recv","nb_sent","tx_queue_len","airtime","rx_airtime","recv_errors")
                    rows.extend({"name":k,"value":result[k]} for k in keys if finite(result.get(k)))
                else:
                    result=await self.remote_tx(mc,job,"oczekuje na telemetrię",mc.commands.req_telemetry_sync,contact)
                    if not isinstance(result,list):
                        fail.append("telemetria");continue
                    rows.extend({"name":str(r.get("type","czujnik"))[:50]+" / "+str(r.get("channel","?"))[:8],"value":r["value"]}
                                for r in result[:64] if isinstance(r,dict) and finite(r.get("value")))
            if rows:
                try:self.rpt_history.record(job["key"],job["name"],rows)
                except Exception:LOG.warning("Nie zapisano historii telemetrii")
            state="odczyt zakończony" if rows else "odpowiedź bez obsługiwanych pomiarów"
            if fail:state="Brak odpowiedzi: "+", ".join(fail)+"; sprawdź zasięg i uprawnienia"
            job.update(state=state,ok=not fail or bool(rows),data=rows,done=True,time=time.time())
            LOG.info("Telemetria: zakończono odczyt %s %s",mode,job["key"][:12])
        except asyncio.CancelledError:
            job.update(state="przerwano: rozłączenie",ok=False,done=True)
            raise
        except RuntimeError as e:
            # Protocol library exceptions may carry packet contents; only give own safe messages.
            safe=("Radio rozłączone","Brak potwierdzenia logowania właściwego repeatera","Brak odpowiedzi statusu; sprawdź zasięg i uprawnienia","Brak odpowiedzi telemetrii; sprawdź zasięg i uprawnienia")
            job.update(state=str(e) if str(e) in safe else "Błąd odczytu",ok=False,done=True)
        except Exception:
            job.update(state="Brak odpowiedzi lub błąd protokołu",ok=False,done=True)

    async def schedule_request(self,data):
        key=data.get("key")
        if not valid_key(key):raise ValueError("Wybierz repeater")
        key=key.lower();new=dict(self.rpt_schedule.data)
        if data.get("enabled") is False:
            new.pop(key,None)
        elif data.get("enabled") is True:
            if not any(r["key"]==key and r["contact"] for r in self.repeater_rows()):
                raise ValueError("Najpierw zapisz kontakt repeatera")
            new[key]={"minutes":data.get("minutes"),"mode":data.get("mode")}
        else:raise ValueError("Włącz lub wyłącz monitorowanie")
        self.rpt_schedule.save(new)
        self.rpt_due[key]=time.monotonic() if key in new else float("inf")
        return {"ok":True}

    async def auto_telemetry(self,mc):
        next_clean=0
        while self.mc is mc:
            now=time.monotonic()
            if now>=next_clean:
                try:self.rpt_history.maintenance()
                except Exception:pass
                next_clean=now+600
            if (not self.reconnect_requested and self.pending is None and not self.bot.queue_depth()
                and not self.manual_queue and not self.manual_active
                and (self.telemetry_task is None or self.telemetry_task.done())
                and now-self.telemetry_last>=30 and not self.rpt_admin.reserved()):
                due=sorted((self.rpt_due.get(k,0),k,v) for k,v in self.rpt_schedule.data.items() if self.rpt_due.get(k,0)<=now)
                if due:
                    _,key,v=due[0]
                    self.rpt_due[key]=now+v["minutes"]*60
                    try:await self.telemetry_request({"key":key,"mode":v["mode"],"confirm":True})
                    except ValueError as e:LOG.info("Auto RPT %s: %s",key[:12],e)
            await asyncio.sleep(5)

    async def history_request(self,key):
        return self.rpt_history.query(key)

    async def stop_telemetry(self):
        await self.rpt_admin.stop()
        if self.telemetry_task:
            self.telemetry_task.cancel()
            await asyncio.gather(self.telemetry_task,return_exceptions=True)

    async def manual_request(self,data):
        if self.reconnect_requested or not self.mc or not self.bot.diag.connected or self.bot.cfg.dry:raise ValueError("Radio offline, reconnect lub tryb podglądu")
        if data.get("confirm") is not True:raise ValueError("Potwierdź nadanie")
        idx,text=data.get("index"),data.get("text")
        route=next((r for r in self.bot.routes if r.index==idx),None) if type(idx) is int else None
        if route is None or is_public_route(route) or route.policy=="emergency" or route.name.casefold()=="#emergency":
            raise ValueError("Wybierz aktywny kanał inny niż #emergency")
        if not isinstance(text,str) or not text.strip() or not text.isprintable() or len(text.encode())>350:
            raise ValueError("Wiadomość 1–350 bajtów UTF-8, jeden wiersz")
        if len(self.manual_queue)+int(self.manual_active is not None)>=20:raise ValueError("Kolejka ręczna pełna")
        job={"id":secrets.token_hex(8),"route":route,"channel":route.name,"message":"[INFO operatora] "+text.strip(),
             "state":"oczekuje","sent":0,"time":time.time()}
        self.manual_queue.append(job);self.manual_history.append(job)
        LOG.info("Panel: wiadomość w kolejce %s kanał %s",job["id"],route.name)
        return {"id":job["id"],"state":job["state"]}

    async def manual_loop(self,mc):
        from bot import chunks
        while self.mc is mc:
            if self.reconnect_requested or not self.manual_queue:
                await asyncio.sleep(.5);continue
            item=self.manual_queue.popleft();self.manual_active=item
            item["state"]="nadawanie"
            try:
                parts=chunks(item["message"])
                for i in range(len(parts)):
                    if item["state"]!="nadawanie" or item["route"] not in self.bot.routes:break
                    n=await self.bot.send(mc,item["message"],route=item["route"],start_part=i,max_parts=1,
                                          guard=lambda:item["state"]=="nadawanie")
                    if n:item["sent"]+=n
                    if not n:break
                if item["state"]=="nadawanie":
                    item["state"]="radio przyjęło" if item["sent"]==len(parts) else "przerwano"
            except asyncio.CancelledError:
                item["state"]="przerwano: ostatni fragment mógł zostać nadany"
                raise
            except Exception:
                item["state"]="niepotwierdzone: sprawdź odbiór; nie ponawiam automatycznie"
                LOG.warning("Panel: niepotwierdzone nadanie %s",item["id"])
            finally:
                self.manual_active=None

    async def request_change(self,data):
        if self.reconnect_requested or not self.mc or not self.bot.diag.connected or self.bot.cfg.dry:
            raise ValueError("Radio nie jest gotowe do konfiguracji.")
        if self.pending is not None or (self.job and self.job["state"]=="wykonywanie"):
            raise ValueError("Inna zmiana czeka na wykonanie.")
        spec=validate_change(data,{**self.info,"path_hash_mode":path_hash_mode(self.stats.get("device"))})
        if spec[0]=="path_hash" and self.rpt_remote_active():
            raise ValueError("Zakończ administrację RPT lub poczekaj na zakończenie telemetrii.")
        self.start_job(spec[0])
        self.pending=(self.mc,spec,time.monotonic()+120)
        return dict(self.job)

    def rpt_remote_active(self):
        return self.rpt_admin.reserved() or bool(self.telemetry_task and not self.telemetry_task.done())

    async def change_path_hash(self,mc,mode):
        from meshcore import EventType
        if self.rpt_remote_active():
            raise RuntimeError("Trwa sesja administracyjna lub odczyt telemetrii RPT")
        self.job_step(35,"Sprawdzanie obsługi Path Hash Size")
        before=await self.query(mc,"send_device_query",EventType.DEVICE_INFO)
        if self.mc is not mc or not mc.is_connected or self.reconnect_requested:
            raise RuntimeError("Radio rozłączone")
        self.stats["device"]=device_fields(before)
        previous=path_hash_mode(before)
        if previous is None:
            raise RuntimeError("Brak potwierdzonej obsługi Path Hash Size")
        if previous==mode:
            self.finish_job("aktualna wielkość już wynosi "+str(mode+1)+" B",True)
            return
        if self.rpt_remote_active():
            raise RuntimeError("Trwa sesja administracyjna lub odczyt telemetrii RPT")
        self.job_step(55,"Ustawianie wielkości identyfikatora ścieżki")
        self.stats["device"]["path_hash_mode"]=None
        result=await asyncio.wait_for(mc.commands.set_path_hash_mode(mode),12)
        self.job_step(80,"Ponowny odczyt DEVICE_INFO z radia")
        after=await self.query(mc,"send_device_query",EventType.DEVICE_INFO)
        if self.mc is not mc or not mc.is_connected or self.reconnect_requested:
            raise RuntimeError("Radio rozłączone; sprawdź po reconnect")
        self.stats["device"]=device_fields(after)
        if not result or result.type!=EventType.OK or path_hash_mode(after)!=mode:
            raise RuntimeError("Radio odrzuciło zmianę lub odczyt jest inny")
        self.finish_job("potwierdzono odczytem: "+str(mode+1)+" B",True)
        LOG.info("Panel: ustawiono Path Hash Size %s B (potwierdzono odczytem)",mode+1)

    async def change(self,mc):
        from meshcore import EventType
        if self.pending is None:
            return
        expected,spec,deadline=self.pending
        self.pending=None
        self.job["state"]="wykonywanie"
        try:
            if spec[0]=="channel_scan":
                if expected is not mc or mc is not self.mc or time.monotonic()>deadline or not mc.is_connected:
                    raise RuntimeError("Radio rozłączone")
                await self.scan_slots(mc)
                self.finish_job("lista slotów odczytana",True)
                return
            self.job_step(20,"Oczekiwanie na zakończenie bieżącej operacji radia")
            async with self.bot.lock: # do not change between application TX and its response
                if expected is not mc or mc is not self.mc or time.monotonic()>deadline or not mc.is_connected:
                    raise RuntimeError("Radio zmienione, rozłączone lub upłynął czas oczekiwania")
                kind,args,wanted=spec
                if kind=="channel_add":
                    await self.add_channel(mc,args[0])
                    self.finish_job("kanał aktywny, potwierdzono odczytem",True)
                    LOG.info("Panel: dodano kanał %s (slot %s)",args[0].name,args[0].index)
                    return
                if kind=="path_hash":
                    await self.change_path_hash(mc,args[0])
                    return
                # Check power against live cached hardware max again.
                if kind=="power" and args[0]>min(22,self.info.get("max_tx_power") or 0):
                    raise RuntimeError("Zmienił się limit mocy")
                fn={"name":mc.commands.set_name,"power":mc.commands.set_tx_power,"radio":mc.commands.set_radio}[kind]
                # Invalidate the old readback before attempting mutation.
                self.info={k:v for k,v in self.info.items() if k not in wanted}
                result=await asyncio.wait_for(fn(*args),12)
                confirmed=result.type==EventType.OK
                readback=await asyncio.wait_for(mc.commands.send_appstart(),12)
                if readback.type!=EventType.SELF_INFO or (self.bot.radio_identity and readback.payload.get("public_key")!=self.bot.radio_identity):
                    raise RuntimeError("Brak potwierdzonego odczytu po zmianie")
                self.info=fields(readback.payload,RADIO_FIELDS)
                self.bot.diag.radio={k:self.info.get(k) for k in ("radio_freq","radio_bw","radio_sf","radio_cr","tx_power")}
                if not confirmed or not all(same_value(self.info.get(k),v) for k,v in wanted.items()):
                    raise RuntimeError("Radio odrzuciło zmianę lub odczyt jest inny")
            self.finish_job("potwierdzono odczytem",True)
            LOG.info("Panel: ustawienia urządzenia zmienione (%s)",kind)
        except Exception as e:
            self.finish_job("niepotwierdzona: "+(str(e) or type(e).__name__)[:150],False)
            LOG.warning("Panel: zmiana niepotwierdzona (%s): %s",type(e).__name__,self.job["state"])

    async def query(self,mc,method,eventtype):
        try:
            result=await asyncio.wait_for(getattr(mc.commands,method)(),8)
            if result.type==eventtype and isinstance(result.payload,dict):
                return result.payload
        except Exception:
            pass
        return None

    async def collect(self,mc):
        from meshcore import EventType
        for group,method,etype in (
            ("core","get_stats_core",EventType.STATS_CORE),("radio","get_stats_radio",EventType.STATS_RADIO),
            ("packets","get_stats_packets",EventType.STATS_PACKETS),("battery","get_bat",EventType.BATTERY),
            ("device","send_device_query",EventType.DEVICE_INFO)):
            if self.pending is not None:
                await self.change(mc)
            data=await self.query(mc,method,etype)
            self.stats[group]=device_fields(data) if group=="device" else (fields(data,STAT_FIELDS[group]) if data is not None else None)
        if self.pending is not None:
            await self.change(mc)
        payload=await self.query(mc,"get_self_telemetry",EventType.TELEMETRY_RESPONSE)
        self.temps=temperatures(payload or {},mc.self_info.get("public_key"))
        self.temperature_status="odczyt czujnika lokalnego" if self.temps else "brak danych z własnego czujnika"
        self.last_poll=time.time()
        radio=self.stats.get("radio") or {}
        self.history.append({"time":self.last_poll,"rssi":radio.get("last_rssi"),"snr":radio.get("last_snr"),
                             "queue":self.bot.queue_depth()})
        self.history=self.history[-40:]

    async def contact_action(self,data):
        if not self.mc or not self.bot.diag.connected or self.reconnect_requested or self.bot.cfg.dry:raise ValueError("Radio offline lub tryb podglądu")
        if data.get("kind")=="refresh" and data.get("if_stale") is True:
            # Browser navigation must not queue repeated reads or collide with edits.
            admin=self.contact_admin
            if admin.job and not admin.job["done"]:return admin.job
            if time.monotonic()-admin.last_attempt<30:
                return admin.job or {"done":True,"ok":True,"message":"Aktualna lista z radia","progress":100}
        return self.contact_admin.start(self.mc,data)

    async def contact_snapshot(self):
        return copy.deepcopy(self.contact_admin.snapshot((self.stats.get("device") or {}).get("max_contacts")))

    async def monitor(self,mc):
        next_poll=0
        while self.mc is mc:
            admin=self.contact_admin
            if (self.contact_refresh_needed and admin.pending is None
                and (admin.job is None or admin.job["done"])
                and time.monotonic()-admin.last_attempt>=30
                and not self.reconnect_requested and not self.bot.cfg.dry
                and (self.telemetry_task is None or self.telemetry_task.done())):
                self.contact_refresh_needed=False
                admin.start(mc,{"kind":"refresh"})
            if admin.pending is not None:
                # Any full read also satisfies a pending advert-triggered refresh.
                if admin.pending[1] in ("refresh","add","remove"):self.contact_refresh_needed=False
                await admin.run(mc,self.bot,lambda:self.mc is mc and mc.is_connected and not self.reconnect_requested)
                if self.mc is mc and admin.read_at is not None:
                    self.bot.diag.contacts(getattr(mc,"contacts",{}),complete=True)
            if self.pending is not None:
                await self.change(mc)
            if time.monotonic()>=next_poll:
                await self.collect(mc)
                next_poll=time.monotonic()+60
            await asyncio.sleep(1)

    @property
    def port_file(self):
        return self.bot.cfg.state_dir/"web-port"

    def new_server(self,host,port,auth):
        handler=make_handler(self,auth)
        server=TLSHTTPServer((host,port),handler,self.tls_context) if self.tls_context else HTTPServer((host,port),handler)
        server.timeout=1
        return server

    def change_port(self,data,auth,old):
        # Runs in the single HTTP thread. Bind before writing state or stopping old.
        if self.gateway_token:
            raise ValueError("Najpierw wyłącz konfigurację bramy internetowej; port zaplecza jest stały")
        if data.get("confirm") is not True:
            raise ValueError("Potwierdź zmianę portu")
        port=data.get("port")
        if type(port) is not int or not 1024<=port<=65535:
            raise ValueError("Port musi być liczbą z zakresu 1024–65535")
        if old is not self.server or (self.port_switch and self.port_switch.is_alive()):
            raise ValueError("Zmiana portu już trwa")
        if port in {2049,3659,4045,5060,5061,6000,6566,6665,6666,6667,6668,6669,6697,10080}:
            raise ValueError("Port blokowany przez typowe przeglądarki; wybierz np. 8081 lub 8090")
        same=port==old.server_port
        try:
            new=None if same else self.new_server(old.server_address[0],port,auth)
        except OSError:
            raise ValueError("Nie można otworzyć portu — zajęty lub niedostępny")
        tmp=None
        try:
            with NamedTemporaryFile(mode="w",dir=self.port_file.parent,prefix=".web-port-",delete=False) as f:
                tmp=Path(f.name)
                os.fchmod(f.fileno(),0o600)
                f.write(str(port)+"\n")
                f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.port_file)
        except OSError:
            if new:new.server_close()
            raise ValueError("Nie udało się zapisać portu; pozostawiono stary")
        finally:
            if tmp and tmp.exists():tmp.unlink()
        if same:
            self.port_error=None
            return {"port":port,"changed":False}
        def switch():
            # No concurrent auth handlers: finish the current HTTP response first.
            old.shutdown();old.server_close()
            self.server=new
            self.port_error=None
            self.thread=threading.Thread(target=new.serve_forever,daemon=True)
            self.thread.start()
            LOG.info("Panel WWW: zmieniono port na %s",port)
        self.port_switch=threading.Thread(target=switch,daemon=True)
        self.port_switch.start()
        return {"port":port,"changed":True}

    def start(self):
        if os.getenv("WEB_ENABLED","0")!="1":
            return
        host=os.getenv("WEB_BIND","0.0.0.0")
        if host not in ("127.0.0.1","0.0.0.0"):
            LOG.error("Panel wyłączony: WEB_BIND musi być 127.0.0.1 lub 0.0.0.0")
            return
        self.loop=asyncio.get_running_loop()
        try:
            self.tls_context=tls_context_from_env()
            if os.getenv("WEB_GATEWAY_ENABLED","0")=="1":
                ip=ipaddress.IPv4Address(os.getenv("WEB_GATEWAY_IP",""))
                token=os.getenv("WEB_GATEWAY_TOKEN","")
                if not ip.is_global or ip.is_multicast or not re.fullmatch(r"[a-f0-9]{64}",token):raise ValueError("Nieprawidłowa brama internetowa")
                self.gateway_ip=str(ip);self.gateway_token=token
            self.public_status_enabled=os.getenv("WEB_PUBLIC_STATUS","1")=="1"
            auth=Auth(self.bot.cfg.state_dir/"web-auth.json",os.getenv("WEB_SETUP_CODE",""),
                      os.getenv("WEB_ALLOWED_NETWORKS","10.0.0.0/24,127.0.0.0/8"),secure=self.tls_context is not None)
            self.auth=auth
            if self.gateway_token and os.getenv("WEB_GATEWAY_2FA","0")=="1":
                self.gateway_security=Security(self.bot.cfg.state_dir/"web-security.sqlite3")
            fallback=int(os.getenv("WEB_PORT","8080"))
            port=fallback
            if self.port_file.exists():
                try:
                    port=int(self.port_file.read_text().strip())
                    if not 1024<=port<=65535:raise ValueError()
                except (OSError,ValueError):
                    port=fallback
                    self.port_error="Nieprawidłowy zapis portu; użyto WEB_PORT"
            try:
                self.server=self.new_server(host,port,auth)
            except OSError:
                if port==fallback:raise
                self.port_error=f"Port {port} niedostępny; użyto WEB_PORT ({fallback})"
                LOG.warning("Panel WWW: %s",self.port_error)
                self.server=self.new_server(host,fallback,auth)
            self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
            self.thread.start()
            self.enabled=True
            LOG.info("Panel WWW: %s://%s:%s (LAN; nie wystawiaj publicznie)","https" if self.tls_context else "http",host,self.server.server_port)
        except (OSError,ValueError,KeyError,TypeError) as e:
            LOG.error("Panel WWW nie wystartował: %s",e)

    async def close(self):
        await self.stop_telemetry()
        await asyncio.to_thread(self.tvh.stop_all,True)
        if self.port_switch:
            await asyncio.to_thread(self.port_switch.join)
        if self.server:
            await asyncio.to_thread(self.server.shutdown)
            self.server.server_close()
            self.enabled=False

def make_handler(panel,auth):
    denied={}
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(8)
        def log_message(self,*args):
            pass
        def respond(self,status,body,mime="application/json",extra=None):
            self.send_response(status)
            self.send_header("Content-Type",mime if mime.startswith(("image/","video/","audio/")) else mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' https: http:; media-src 'self' https: http: blob:; frame-src https://analyzer.marwoj.net; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            if extra:
                for k,v in extra.items():
                    for value in (v if isinstance(v,list) else [v]):self.send_header(k,value)
            self.end_headers()
            self.wfile.write(body)
        def json(self,status,data,extra=None):
            self.respond(status,json.dumps(data,ensure_ascii=False,allow_nan=False).encode(),extra=extra)
        def gateway(self):
            token=self.headers.get("X-Alertbot-Gateway","")
            return bool(panel.gateway_token and self.client_address[0]=="127.0.0.1" and
                        hmac.compare_digest(token.encode(),panel.gateway_token.encode()) and
                        self.headers.get("Host")==panel.gateway_ip)
        def secure_request(self):
            return auth.secure or self.gateway()
        def access(self):
            if self.gateway():
                if self.headers.get("X-Alertbot-MFA")=="1" and not panel.gateway_security:
                    self.json(503,{"error":"Brama 2FA niegotowa"});return False
                return True
            if panel.gateway_ip and (self.headers.get("Host")==panel.gateway_ip or self.headers.get("X-Alertbot-Gateway")):
                self.json(403,{"error":"Niedozwolona brama"})
                return False
            if auth.allowed(self.client_address[0]) and auth.host_allowed(self.headers.get("Host",""),self.server.server_port):
                return True
            ip=self.client_address[0];now=time.monotonic()
            if now-denied.get(ip,-10000)>60:
                if len(denied)>=128:denied.clear()
                denied[ip]=now;LOG.warning("Panel WWW: odrzucono IP %s (ACL lub Host)",ip)
            self.json(403,{"error":"Dostęp tylko z dozwolonej sieci i przez adres IP panelu. Jeśli używasz WireGuard, dodaj podsieć tunelu z LAN."})
            return False
        def internet_mfa(self):
            return bool(self.gateway() and panel.gateway_security)
        def client_ip(self):
            return identity(self.headers.get("X-Alertbot-IP","")) if self.gateway() else self.client_address[0]
        def legacy_fp(self):
            if self.headers.get("X-Alertbot-Verify")=="SUCCESS" and self.headers.get("X-Alertbot-Client")=="1":
                return self.headers.get("X-Alertbot-Fingerprint","").lower()
            return ""
        def authenticated(self):
            if self.internet_mfa():return bool(panel.gateway_security.current(auth,self.headers.get("Cookie",""),legacy_fp=self.legacy_fp()))
            return auth.authenticated(self.headers.get("Cookie",""))
        def touch(self):
            if self.internet_mfa():return bool(panel.gateway_security.current(auth,self.headers.get("Cookie",""),True,legacy_fp=self.legacy_fp()))
            return auth.touch(self.headers.get("Cookie",""))

        def tvh_owner(self):
            if not self.secure_request() or not self.authenticated():return None
            header=self.headers.get("Cookie","")
            if self.internet_mfa():
                return "remote:"+panel.gateway_security.epoch(auth)+":"+digest(cookie_value(header,REMOTE))
            key=auth.key(header)
            if key is not None:return "lan:"+digest((auth.digest or b"").hex())+":"+key.hex()
            return None

        def enrollment_owner(self):
            if not panel.gateway_security or not self.secure_request() or not self.authenticated():
                return None
            header=self.headers.get("Cookie","")
            if self.internet_mfa():
                key=digest(cookie_value(header,REMOTE))
                prefix="remote:"
            else:
                local_key=auth.key(header)
                if local_key is None:return None
                key=local_key.hex();prefix="lan:"
            return prefix+panel.gateway_security.epoch(auth)+":"+key

        def require_auth(self):
            if self.authenticated():return True
            self.json(401,{"error":"Zaloguj się do panelu."})
            return False
        def asset(self,filename,mime):
            self.respond(200,(Path(__file__).parent/filename).read_bytes(),mime)
        def submit(self,coro):
            future=asyncio.run_coroutine_threadsafe(coro,panel.loop)
            try:
                return future.result(timeout=5)
            except Exception:
                future.cancel()
                raise
        def do_GET(self):
            if not self.access():return
            path=urlsplit(self.path).path
            if path=="/iptv" or path.startswith("/api/iptv") or path in ("/assets/iptv.js","/assets/hls.min.js","/assets/mpegts.js"):
                self.json(404,{"error":"IPTV wyłączone"});return
            if path=="/login":
                if self.authenticated():
                    self.respond(303,b"","text/plain",{"Location":"/admin"})
                else:self.asset("login.html","text/html")
                return
            if path=="/status":
                if panel.public_status_enabled:self.asset("public.html","text/html")
                else:self.respond(303,b"","text/plain",{"Location":"/"})
                return
            if path=="/":
                if self.authenticated():self.asset("panel.html","text/html")
                elif panel.public_status_enabled:self.asset("public.html","text/html")
                else:self.asset("login.html","text/html")
                return
            if path in ("/admin","/logi","/radio","/kanaly","/wiadomosci","/historia","/odtwarzacz","/iptv","/kontakty","/mapa","/telemetria","/komendy","/alerty","/ustawienia"):
                self.asset("panel.html" if self.authenticated() else "login.html","text/html")
                return
            if path=="/assets/public.js":
                self.asset("public.js","application/javascript")
                return
            if path=="/api/public-status":
                if not panel.public_status_enabled:
                    self.json(404,{"error":"Widok ogólny wyłączony"})
                    return
                try:self.json(200,self.submit(panel.public_snapshot()))
                except Exception:self.json(503,{"error":"Status chwilowo niedostępny"})
                return
            if path=="/assets/panel.css":
                self.asset("panel.css","text/css")
                return
            if path=="/assets/clock.js":
                self.asset("clock.js","application/javascript")
                return
            if path=="/assets/prefs.js":
                if self.require_auth():self.asset("prefs.js","application/javascript")
                return
            if path=="/assets/login.js":
                self.asset("login.js","application/javascript")
                return
            if path=="/api/auth":
                self.json(200,{"configured":auth.configured,"authenticated":self.authenticated(),"https":self.secure_request(),"mfa":self.internet_mfa(),"appearance":public_appearance(auth.preferences.data)})
                return
            if not self.require_auth():return
            if path in ("/assets/contacts.js","/assets/iptv.js","/assets/hls.min.js","/assets/mpegts.js"):
                self.asset(path.rsplit("/",1)[1],"application/javascript");return
            if path=="/api/contacts":
                self.json(200,self.submit(panel.contact_snapshot()));return
            if path in ("/api/iptv/tvh/state","/api/iptv/tvh/manifest","/api/iptv/tvh/segment"):
                owner=self.tvh_owner()
                if not owner:self.json(403,{"error":"Odtwarzanie Tvheadend wymaga zalogowanego HTTPS"});return
                try:
                    query=parse_qs(urlsplit(self.path).query,max_num_fields=2)
                    token=query.get("token",[""])[0]
                    if path=="/api/iptv/tvh/state":self.json(200,panel.tvh.state(owner,token))
                    else:
                        filename="index.m3u8" if path.endswith("/manifest") else query.get("file",[""])[0]
                        mime,body=panel.tvh.media(owner,token,filename)
                        self.respond(200,body,mime,{"Cross-Origin-Resource-Policy":"same-origin"})
                except PermissionError:self.json(403,{"error":"Brak dostępu do sesji TV"})
                except FileNotFoundError:self.json(404,{"error":"Segment nie jest dostępny"})
                except (ValueError,OSError) as exc:self.json(400,{"error":"Nieprawidłowe żądanie Tvheadend"})
                return
            if path=="/api/iptv":
                try:self.json(200,panel.iptv.get())
                except ValueError as ex:self.json(400,{"error":str(ex)})
                return
            if path=="/assets/security.js":
                self.asset("security.js","application/javascript");return
            if path=="/api/security":
                result=panel.gateway_security.status(auth,self.headers.get("Cookie","") if self.internet_mfa() else "") if panel.gateway_security else {"enabled":False}
                result["can_enroll"]=bool(self.enrollment_owner())
                self.json(200,result);return
            if path=="/api/security/totp/qr":
                owner=self.enrollment_owner()
                if not owner:self.json(403,{"error":"Wymagany uwierzytelniony HTTPS i aktywne 2FA"});return
                try:self.respond(200,panel.gateway_security.enrollment_qr(owner),"image/png",{"Cross-Origin-Resource-Policy":"same-origin"})
                except ValueError as ex:self.json(404,{"error":str(ex)})
                return
            if path=="/api/journal":
                self.json(200,read_snapshot())
                return
            if path=="/api/rpt-history":
                try:
                    q=parse_qs(urlsplit(self.path).query,max_num_fields=1)
                    self.json(200,self.submit(panel.history_request(q.get("key",[""])[0])))
                except ValueError as e:self.json(400,{"error":str(e)})
                except Exception:self.json(503,{"error":"Historia telemetrii niedostępna"})
                return
            if path=="/api/preferences":
                self.json(200,{**auth.preferences.data,"base_networks":[str(n) for n in auth.base_networks],"client_ip":self.client_ip()})
                return
            if path=="/api/messages":
                try:
                    query=parse_qs(urlsplit(self.path).query,keep_blank_values=True,max_num_fields=5)
                    self.json(200,self.submit(panel.message_list(query)))
                except ValueError as e:self.json(400,{"error":str(e)[:160]})
                except Exception:self.json(503,{"error":"Historia chwilowo niedostępna"})
                return
            if path=="/api/status":
                try:self.json(200,self.submit(panel.snapshot()))
                except Exception:self.json(503,{"error":"Bot chwilowo niedostępny"})
                return
            if path=="/assets/panel.js":
                self.asset("panel.js","application/javascript")
                return
            self.json(404,{"error":"Nie znaleziono"})
        def do_POST(self):
            if not self.access():return
            path=self.path
            if path=="/iptv" or path.startswith("/api/iptv") or path in ("/assets/iptv.js","/assets/hls.min.js","/assets/mpegts.js"):
                self.json(404,{"error":"IPTV wyłączone"});return
            if path not in ("/api/setup","/api/login","/api/logout","/api/password","/api/change","/api/channel","/api/message","/api/usb","/api/messages/clear","/api/messages/read","/api/web-port","/api/preferences","/api/activity","/api/telemetry","/api/rpt-schedule","/api/alert-sources","/api/security/revoke","/api/security/certificate","/api/security/totp/start","/api/security/totp/confirm","/api/security/totp/cancel","/api/security/totp/revoke","/api/iptv/import","/api/iptv/clear","/api/contacts/action","/api/iptv/tvh/start","/api/iptv/tvh/stop"):
                self.json(404,{"error":"Nie znaleziono"})
                return
            if self.headers.get("X-Panel-Request")!="1" or self.headers.get_content_type()!="application/json":
                self.json(403,{"error":"Niedozwolone żądanie"})
                return
            origin=self.headers.get("Origin")
            if origin and origin!=("https://" if self.secure_request() else "http://")+self.headers.get("Host",""):
                self.json(403,{"error":"Niedozwolone źródło"})
                return
            if path not in ("/api/setup","/api/login") and not self.require_auth():return
            if path in ("/api/setup","/api/login","/api/password") and not (path=="/api/login" and self.internet_mfa()) and not auth.limit(self.client_ip()):
                self.json(429,{"error":"Za dużo prób. Odczekaj minutę."},{"Retry-After":"60"})
                return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=(IPTV_MAX_BODY if path=="/api/iptv/import" else 32768 if path=="/api/preferences" else 4096):raise ValueError("Nieprawidłowy rozmiar")
                payload=json.loads(self.rfile.read(length))
                if not isinstance(payload,dict):raise ValueError("Nieprawidłowe dane")
                if path not in ("/api/setup","/api/login") and not (path=="/api/telemetry" and payload.get("admin_action")=="status"):self.touch()
                if path=="/api/setup":
                    if self.gateway():
                        self.json(403,{"error":"Pierwsza konfiguracja hasła tylko z LAN/VPN"})
                        return
                    auth.setup(payload.get("code"),payload.get("password"),payload.get("confirm"))
                    self.json(200,{"ok":True},{"Set-Cookie":auth.issue(secure=self.secure_request(),stay_signed_in=payload.get("stay_signed_in") is True)})
                elif path=="/api/login":
                    if self.internet_mfa():
                        verified=self.headers.get("X-Alertbot-Verify")=="SUCCESS"
                        fp=self.headers.get("X-Alertbot-Fingerprint","").lower() if verified else ""
                        status,result,cookies=panel.gateway_security.login(auth,self.headers.get("Cookie",""),self.client_ip(),self.headers.get("User-Agent",""),payload,fp,verified and self.headers.get("X-Alertbot-Client")=="1")
                        self.json(status,result,{"Set-Cookie":cookies} if cookies else None);return
                    if not auth.verify(payload.get("password")):
                        self.json(401,{"error":"Nieprawidłowe hasło."})
                        return
                    self.json(200,{"ok":True},{"Set-Cookie":auth.issue(secure=self.secure_request(),stay_signed_in=payload.get("stay_signed_in") is True)})
                elif path=="/api/logout":
                    owner=self.tvh_owner()
                    if owner:
                        panel.tvh.stop_owner(owner)
                        self.submit(panel.rpt_admin.drop_owner(owner))
                    value=panel.gateway_security.logout(self.headers.get("Cookie","")) if self.internet_mfa() else auth.logout(self.headers.get("Cookie",""),secure=self.secure_request())
                    self.json(200,{"ok":True},{"Set-Cookie":value})
                elif path=="/api/contacts/action":
                    self.json(202,self.submit(panel.contact_action(payload)))
                elif path=="/api/iptv/tvh/start":
                    owner=self.tvh_owner()
                    if not owner:self.json(403,{"error":"Odtwarzanie Tvheadend wymaga zalogowanego HTTPS"});return
                    path_tvh=panel.iptv.tvh_path(payload.get("id"))
                    self.json(200,panel.tvh.start(owner,path_tvh,payload.get("mode","copy")))
                elif path=="/api/iptv/tvh/stop":
                    owner=self.tvh_owner()
                    if not owner:self.json(403,{"error":"Brak dostępu"});return
                    try:panel.tvh.stop(owner,payload.get("token"))
                    except PermissionError:self.json(403,{"error":"Brak dostępu do sesji TV"});return
                    self.json(200,{"ok":True})
                elif path=="/api/iptv/import":
                    result=panel.iptv.import_list(payload,(panel.gateway_ip,))
                    panel.tvh.stop_all();self.json(200,result)
                elif path=="/api/iptv/clear":
                    result=panel.iptv.clear();panel.tvh.stop_all();self.json(200,result)
                elif path.startswith("/api/security/totp/"):
                    owner=self.enrollment_owner()
                    if not owner:self.json(403,{"error":"Wymagany uwierzytelniony HTTPS i aktywne 2FA"});return
                    ip=self.client_ip();ua=self.headers.get("User-Agent","");security=panel.gateway_security
                    if path=="/api/security/totp/start":
                        self.json(200,security.start_enrollment(auth,owner,payload,ip,ua))
                    elif path=="/api/security/totp/confirm":
                        self.json(200,security.confirm_enrollment(owner,payload,ip,ua))
                    elif path=="/api/security/totp/cancel":
                        security.cancel_enrollment(owner);self.json(200,{"ok":True})
                    elif path=="/api/security/totp/revoke":
                        security.revoke_authenticator(auth,payload,ip,ua);self.json(200,{"ok":True})
                elif path=="/api/security/revoke":
                    if not panel.gateway_security:raise ValueError("2FA nieaktywne")
                    panel.gateway_security.revoke(auth,payload.get("id"))
                    self.json(200,{"ok":True})
                elif path=="/api/security/certificate":
                    if not self.internet_mfa():
                        self.json(403,{"error":"Certyfikat wydawany tylko w publicznej sesji HTTPS po 2FA"});return
                    self.json(200,panel.gateway_security.issue_certificate(auth,self.headers.get("Cookie",""),payload,self.client_ip(),self.headers.get("User-Agent","")))

                elif path=="/api/password":
                    if self.internet_mfa() and panel.gateway_security.consume(payload.get("otp"),False)!="totp":
                        self.json(401,{"error":"Zmiana hasła wymaga aktualnego kodu 2FA."});return
                    auth.change_password(payload.get("old"),payload.get("password"),payload.get("confirm"))
                    if self.internet_mfa():
                        self.json(200,{"ok":True,"reauth":True},{"Set-Cookie":[cookie(REMOTE,"",0),cookie(TRUST,"",0)]})
                    else:self.json(200,{"ok":True},{"Set-Cookie":auth.issue(secure=self.secure_request())})
                elif path=="/api/activity":
                    if self.touch():self.json(200,{"ok":True})
                    else:self.json(401,{"error":"Sesja wygasła"})
                elif path=="/api/preferences":
                    self.json(200,auth.update_preferences(payload))
                    self.touch()
                elif path=="/api/alert-sources":
                    self.json(200,self.submit(panel.source_request(payload)))
                elif path=="/api/rpt-schedule":
                    self.json(200,self.submit(panel.schedule_request(payload)))
                elif path=="/api/telemetry":
                    if "admin_action" in payload:
                        owner=self.tvh_owner()
                        if not owner:
                            self.json(403,{"error":"Administracja RPT wymaga zalogowanego HTTPS"});return
                        self.json(200 if payload.get("admin_action") in ("status","logout") else 202,
                                  self.submit(panel.rpt_admin.request(owner,payload)))
                    else:self.json(202,self.submit(panel.telemetry_request(payload)))
                elif path=="/api/web-port":
                    self.json(200,panel.change_port(payload,auth,self.server))
                elif path=="/api/usb":
                    self.json(202,self.submit(panel.usb_request(payload)))
                elif path=="/api/channel":
                    self.json(202,self.submit(panel.channel_request(payload)))
                elif path=="/api/message":
                    self.json(202,self.submit(panel.manual_request(payload)))
                elif path=="/api/messages/read":
                    self.json(200,self.submit(panel.message_read(payload)))
                elif path=="/api/messages/clear":
                    self.json(200,self.submit(panel.message_clear(payload)))
                else:
                    self.json(202,self.submit(panel.request_change(payload)))
            except (ValueError,TypeError) as e:
                self.json(400,{"error":str(e)[:160]})
            except Exception:
                self.json(503,{"error":"Nie udało się potwierdzić żądania; sprawdź stan"})
    return Handler

def serialize_commands(mc):
    """Serialize protocol requests, including library auto-fetch, to avoid shared ERROR responses."""
    original=mc.commands.send
    lock=asyncio.Lock()
    async def serial_send(*args,**kwargs):
        async with lock:
            return await original(*args,**kwargs)
    mc.commands.send=serial_send
