"""Bounded in-memory MeshCore diagnostics. No private message capture."""
import math
import re
import time
from collections import Counter, OrderedDict

DEFAULT_TEST_LOCATION = "Moja stacja MeshCore"

COMMANDS = frozenset(("!test", "!trasa", "!uptime", "!radio", "!statystyki", "!heard", "!repeater"))

def label(value, limit=14):
    # Sender names and advert names are untrusted public text.
    result = "".join(c for c in str(value or "") if c.isprintable() and c not in ":>|")
    return " ".join(result.split())[:limit] or "?"

def metric(value, unit):
    if type(value) not in (int, float) or not math.isfinite(value):
        return "brak"
    return f"{value:g}{unit}"

def hops_and_path(p):
    n, mode, raw = p.get("path_len"), p.get("path_hash_mode"), p.get("path")
    if n in (0, 255):
        return 0, []
    if type(n) is not int or not 1 <= n <= 63:
        return None, None
    if type(mode) is not int or not 0 <= mode <= 3:
        return n, None
    width = 2 * (mode + 1)
    if not isinstance(raw, str) or len(raw) != n * width or not re.fullmatch(r"[a-fA-F0-9]+", raw):
        return n, None
    return n, [raw[i:i+width].upper() for i in range(0, len(raw), width)]

def age(seconds):
    m = max(0, int(seconds)) // 60
    return f"{m}m" if m < 60 else f"{m//60}h{m%60:02}m"

class Diagnostics:
    def __init__(self, location=DEFAULT_TEST_LOCATION):
        self.location = location
        self.started = time.monotonic()
        self.rx = Counter()
        self.tx = Counter()
        self.commands = Counter()
        self.heard = {}
        self.repeaters = OrderedDict()
        self.radio = {}
        self.connected = False

    def observe(self, route, payload):
        self.rx[route] += 1
        text = payload.get("text")
        if not isinstance(text, str) or ": " not in text:
            return
        name = label(text.split(": ", 1)[0])
        if name == "?":
            return
        bucket = self.heard.setdefault(route, OrderedDict())
        bucket[name] = time.monotonic()
        bucket.move_to_end(name)
        while len(bucket) > 40:
            bucket.popitem(last=False)

    def repeater(self, key, name, kind, from_radio=False, heard=False):
        if kind != 2 or not isinstance(key, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", key):
            return
        key = key.upper()
        old = self.repeaters.get(key, {})
        # Never replace the name supplied by the radio's contact table with raw advert text.
        if old.get("contact") and not from_radio:
            name = old["name"]
        self.repeaters[key] = {"name": label(name), "contact": from_radio or old.get("contact", False),
                               "seen": time.monotonic() if heard else old.get("seen")}
        self.repeaters.move_to_end(key)
        while len(self.repeaters) > 500:
            self.repeaters.popitem(last=False)

    def contacts(self, rows, complete=False):
        if isinstance(rows, dict):
            if complete:
                saved={r["public_key"].upper() for r in rows.values() if isinstance(r,dict) and r.get("type")==2 and isinstance(r.get("public_key"),str)}
                for k,r in list(self.repeaters.items()):
                    if k not in saved:
                        if r["seen"] is None:del self.repeaters[k]
                        else:r["contact"]=False
            for row in rows.values():
                if isinstance(row, dict):
                    self.repeater(row.get("public_key"), row.get("adv_name"), row.get("type"), from_radio=True)

    def new_contact(self, payload):
        self.repeater(payload.get("public_key"), payload.get("adv_name"), payload.get("type"), heard=True)

    def advert(self, payload):
        # Only public repeater advertisements; do not retain raw packet, signature, location or other nodes.
        if payload.get("payload_type") == 4:
            self.repeater(payload.get("adv_key"), payload.get("adv_name"), payload.get("adv_type"), heard=True)

    def lookup(self, hop):
        t = time.monotonic()
        matches = [r for key, r in self.repeaters.items() if key.startswith(hop) and
                   (r["contact"] or (r["seen"] is not None and 0 <= t-r["seen"] <= 3600))]
        if len(matches) == 1:
            return label(matches[0]["name"], 10) + "?"
        return "wiele?" if matches else "?"

    def answer(self, cmd, route, payload):
        payload = payload or {}
        if cmd in ("!test", "!trasa"):
            n, path = hops_and_path(payload)
            count = "?" if n is None else str(n)
            if path is None:
                desc = "brak danych"
            elif not path:
                desc = "bez repeaterow"
            else:
                max_hops = 4 if cmd == "!trasa" else 6
                desc = ">".join(h+("="+self.lookup(h) if cmd=="!trasa" else "") for h in path[:max_hops])
                if len(path)>max_hops:
                    desc += ">..."
            if cmd == "!trasa":
                return f"Trasa RX ({count}): {desc}. Nazwy orientacyjne."
            return (f"TEST OK | {self.location} | Hops: {count} | Trasa: {desc} | "
                    f"SNR: {metric(payload.get('SNR'),'dB')} | RSSI: {metric(payload.get('RSSI'),'dBm')}")
        if cmd == "!uptime":
            return f"Bot v3.0.0 online od {age(time.monotonic()-self.started)} (od startu procesu)."
        if cmd == "!radio":
            if not self.connected:
                return "Radio: brak aktywnej sesji."
            r = self.radio
            return (f"Radio (odczyt przy polaczeniu): {metric(r.get('radio_freq'),'MHz')} "
                    f"BW {metric(r.get('radio_bw'),'kHz')} SF {metric(r.get('radio_sf'),'')} "
                    f"CR {metric(r.get('radio_cr'),'')} TX {metric(r.get('tx_power'),'dBm')}")
        if cmd == "!statystyki":
            return (f"Od startu, kanal: RX {self.rx[route]} zdarzen, TX {self.tx[route]} "
                    f"fragm. przyjetych przez radio, komend {self.commands[route]}.")
        if cmd == "!heard":
            t=time.monotonic()
            rows=[f"{name} {age(t-stamp)}" for name,stamp in reversed(self.heard.get(route,{}).items()) if 0<=t-stamp<=600][:4]
            return "Nadawcy tego kanalu (10 min): "+(", ".join(rows) if rows else "brak")
        if cmd == "!repeater":
            t=time.monotonic()
            rows=[(k,r) for k,r in reversed(self.repeaters.items()) if r["contact"] or (r["seen"] is not None and 0<=t-r["seen"]<=3600)]
            # Prefer recently observed, then cached radio entries. Names and prefixes are not unique.
            rows.sort(key=lambda kv: (kv[1]["seen"] is not None, kv[1]["seen"] or 0),reverse=True)
            selected=[f"{label(r['name'],12)}({k[:4]}{'?' if not r['contact'] else ''})" for k,r in rows[:4]]
            return f"Repeatery znane: {len(rows)}; "+(", ".join(selected) if selected else "brak")+". ?=ogloszenie"
        return "Nieznana komenda."
