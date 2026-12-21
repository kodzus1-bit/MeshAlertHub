"""Authenticated local Companion contact maintenance, no over-air commands."""
import asyncio
import re
import time
from meshcore import EventType

def key(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-fA-F0-9]{64}",value):raise ValueError("Podaj pełny klucz publiczny: 64 znaki HEX")
    return value.lower()

def spec(data):
    kind=data.get("kind")
    if kind=="refresh":return kind,None
    if kind=="remove":
        keys=data.get("keys")
        if not isinstance(keys,list) or not 1<=len(keys)<=20 or data.get("confirm") is not True:raise ValueError("Potwierdź usunięcie 1–20 kontaktów")
        return kind,list(dict.fromkeys(key(k) for k in keys))
    if kind=="add":
        name=data.get("name")
        if not isinstance(name,str) or not name.strip() or not name.isprintable() or len(name.strip().encode())>31:raise ValueError("Nazwa: 1–31 bajtów UTF-8")
        typ=data.get("type")
        if type(typ) is not int or typ not in (1,2,3):raise ValueError("Wybierz Companion, Repeater lub Room")
        return kind,{"public_key":key(data.get("key")),"adv_name":name.strip(),"type":typ,"flags":0,"out_path":"","out_path_len":-1,"out_path_hash_mode":-1,"last_advert":0,"adv_lat":0.0,"adv_lon":0.0}
    if kind=="hops":
        limit=data.get("limit")
        if type(limit) is not int or not 0<=limit<=64:raise ValueError("Limit: 0–64")
        return kind,limit
    raise ValueError("Nieznana operacja kontaktów")

class ContactAdmin:
    def __init__(self):
        self.rows=[];self.read_at=None;self.max_hops=None;self.job=None;self.pending=None;self.last_attempt=-1e9
    def detach(self):
        self.rows=[];self.read_at=None;self.max_hops=None;self.pending=None;self.last_attempt=-1e9
        if self.job and not self.job["done"]:self.job.update(done=True,ok=False,message="Przerwano: rozłączenie. Odczytaj listę ponownie.")
    def snapshot(self,capacity=None):
        return {"contacts":self.rows,"read_at":self.read_at,"max_hops":self.max_hops,"capacity":capacity,"job":self.job}
    def start(self,mc,data):
        if self.job and not self.job["done"]:raise ValueError("Trwa operacja kontaktów")
        self.pending=(mc,*spec(data));self.last_attempt=time.monotonic()
        self.job={"done":False,"ok":None,"message":"Oczekuje na radio","progress":0}
        return self.job
    async def read(self,mc):
        event=await asyncio.wait_for(mc.commands.get_contacts(lastmod=0),35)
        if event.type!=EventType.CONTACTS or not isinstance(event.payload,dict):raise RuntimeError("Radio nie potwierdziło pełnej listy kontaktów")
        return self.adopt(mc,event.payload)
    def adopt(self,mc,rows):
        """Apply a confirmed complete contact list, including an empty reply."""
        if not isinstance(rows,dict):raise ValueError("Nieprawidłowa lista kontaktów")
        records={key(c["public_key"]):dict(c) for c in rows.values()}
        # MeshCore 2.3.25 merges contact replies; a full read must prune removed keys.
        mc.contacts.clear();mc.contacts.update(records)
        self.rows=[{k:c.get(k) for k in ("public_key","adv_name","type","last_advert","out_path_len","adv_lat","adv_lon")} for c in records.values()]
        self.read_at=int(time.time());self.last_attempt=time.monotonic()
        if self.job and self.job["done"]:self.job=None
        return records
    async def config(self,mc):
        try:
            event=await asyncio.wait_for(mc.commands.get_autoadd_config(),4)
            if event.type==EventType.AUTOADD_CONFIG and type(event.payload.get("max_hops")) is int:return event.payload
        except Exception:pass
        return None
    async def run(self,mc,bot,connected):
        expected,kind,arg=self.pending;self.pending=None
        job=self.job
        def verify():
            if expected is not mc or not connected():raise RuntimeError("Radio rozłączone")
        try:
            async with bot.lock:
                verify();job.update(message="Odczyt kontaktów",progress=10)
                if kind=="hops":
                    cfg=await self.config(mc)
                    if cfg is None:raise RuntimeError("Firmware nie obsługuje limitu przeskoków")
                    verify()
                    ans=await asyncio.wait_for(mc.commands.set_autoadd_config(cfg["config"],arg),5)
                    check=await self.config(mc)
                    if ans.type!=EventType.OK or check is None or check.get("max_hops")!=arg or check.get("config")!=cfg["config"]:raise RuntimeError("Nie potwierdzono ustawienia")
                    self.max_hops=arg
                else:
                    before=await self.read(mc);verify()
                    if kind=="remove":
                        if any(k not in before for k in arg):raise RuntimeError("Lista zmieniła się. Odśwież i zaznacz ponownie.")
                        self.read_at=None
                        for i,k in enumerate(arg):
                            verify();job.update(progress=20+int(60*i/len(arg)),message=f"Usuwanie {i+1}/{len(arg)}")
                            res=await asyncio.wait_for(mc.commands.remove_contact(k),5)
                            if res.type!=EventType.OK:raise RuntimeError(f"Radio odrzuciło kontakt {i+1}; możliwe częściowe usunięcie")
                        after=await self.read(mc)
                        if any(k in after for k in arg):raise RuntimeError("Niektóre kontakty nadal są na liście (mogły zostać dodane ponownie)")
                    elif kind=="add":
                        if arg["public_key"] in before or arg["public_key"]==bot.radio_identity:raise RuntimeError("Kontakt już istnieje lub jest własnym kluczem")
                        self.read_at=None
                        result=await asyncio.wait_for(mc.commands.add_contact(arg),5)
                        after=await self.read(mc)
                        item=after.get(arg["public_key"])
                        if result.type!=EventType.OK or not item or item.get("adv_name")!=arg["adv_name"] or item.get("type")!=arg["type"]:raise RuntimeError("Nie potwierdzono dodania (pamięć może być pełna)")
                    cfg=await self.config(mc);self.max_hops=cfg.get("max_hops") if cfg else None
                verify()
                job.update(done=True,ok=True,progress=100,message="Potwierdzono odczytem radia")
        except asyncio.CancelledError:
            job.update(done=True,ok=False,message="Przerwano; odczytaj listę ponownie");raise
        except Exception as exc:
            self.read_at=None
            job.update(done=True,ok=False,message=str(exc)[:160] or "Brak potwierdzenia; odśwież listę")
