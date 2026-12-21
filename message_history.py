"""Bounded local history of accepted channel TX fragments and received channel events.
No direct messages, raw packets, keys or unconfigured channels.
"""
import hashlib
import logging
import math
import os
import sqlite3
import time
from contextlib import contextmanager, closing

LOG=logging.getLogger("alertbot.history")

def metric(value):
    try:return float(value) if type(value) in (int,float) and math.isfinite(value) else None
    except (OverflowError,ValueError):return None

class MessageHistory:
    def __init__(self,state_dir,enabled=True,days=7,limit=0):
        self.path=state_dir/"messages.sqlite"
        self.enabled=enabled
        self.days=days
        self.limit=limit
        self.error=False

    @contextmanager
    def connect(self):
        # Create with restrictive permissions even when running from a manual shell.
        fd=os.open(self.path,os.O_CREAT|os.O_RDWR,0o600)
        os.close(fd)
        with closing(sqlite3.connect(self.path,timeout=0.2)) as db:
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS channel_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, received REAL NOT NULL,
                channel TEXT NOT NULL, slot INTEGER NOT NULL, direction TEXT NOT NULL,
                sender TEXT NOT NULL, text TEXT NOT NULL, rssi REAL, snr REAL,
                hops INTEGER, fingerprint TEXT, read_at REAL)""")
            if "read_at" not in {r[1] for r in db.execute("PRAGMA table_info(channel_messages)")}:
                db.execute("ALTER TABLE channel_messages ADD COLUMN read_at REAL")
            db.execute("CREATE INDEX IF NOT EXISTS message_fingerprint ON channel_messages(fingerprint,received)")
            db.execute("CREATE INDEX IF NOT EXISTS message_channel ON channel_messages(channel,id)")
            db.execute("CREATE INDEX IF NOT EXISTS message_unread ON channel_messages(direction,read_at,received)")
            with db:yield db

    def prune(self,db,now):
        db.execute("DELETE FROM channel_messages WHERE received <= ?",(now-self.days*86400,))
        if self.limit:
            db.execute("""DELETE FROM channel_messages WHERE id <=
                          (SELECT id FROM channel_messages ORDER BY id DESC LIMIT 1 OFFSET ?)""",(self.limit,))

    def insert(self,route,direction,sender,text,payload=None):
        if not self.enabled or not isinstance(text,str) or not text.strip():return
        payload=payload or {}
        now=time.time()
        # Bound untrusted text; preserve displayable Unicode; render as text in browser.
        text="".join(c for c in text[:2048] if c.isprintable() or c in "\n\t")
        sender="".join(c for c in str(sender)[:80] if c.isprintable())
        if not text.strip():return
        stamp=payload.get("sender_timestamp")
        fp=None
        if direction=="rx" and type(stamp) is int and stamp>0:
            fp=hashlib.sha256(repr((route.index,route.name,stamp,sender,text)).encode("utf-8","replace")).hexdigest()
        hops=payload.get("path_len")
        if type(hops) is not int or hops not in range(64):hops=None
        try:
            with self.connect() as db:
                if fp and db.execute("SELECT 1 FROM channel_messages WHERE fingerprint=? AND received>=? LIMIT 1",(fp,now-900)).fetchone():
                    self.error=False
                    return
                db.execute("""INSERT INTO channel_messages(received,channel,slot,direction,sender,text,rssi,snr,hops,fingerprint)
                              VALUES(?,?,?,?,?,?,?,?,?,?)""",
                           (now,route.name,route.index,direction,sender,text,metric(payload.get("RSSI")),metric(payload.get("SNR")),hops,fp))
                self.prune(db,now)
            self.error=False
        except (sqlite3.Error,OSError,UnicodeError) as e:
            self.error=True
            LOG.warning("Nie zapisano historii wiadomości (%s); bot działa dalej",type(e).__name__)

    def rx(self,route,payload):
        txt=payload.get("text")
        if not isinstance(txt,str):return
        name,sep,body=txt.partition(": ")
        if sep and name.strip() and len(name)<=80:
            self.insert(route,"rx",name,body,payload)
        else:
            self.insert(route,"rx","",txt,payload)

    def tx(self,route,fragment):
        self.insert(route,"tx","MeshAlertHub",fragment)

    def query(self,channel="",direction="",search="",before=0,limit=100,unread=False):
        if not self.enabled:
            return {"enabled":False,"items":[],"channels":[],"has_more":False,"days":self.days,"limit":self.limit,"unread_count":0}
        if type(unread) is not bool or direction not in ("","rx","tx") or not 1<=limit<=100 or not 0<=before<=9223372036854775807 or len(channel)>80 or len(search)>150:
            raise ValueError("Nieprawidłowy filtr")
        with self.connect() as db:
            self.prune(db,time.time())
            channels=[r[0] for r in db.execute("SELECT DISTINCT channel FROM channel_messages ORDER BY channel")]
            count=db.execute("SELECT COUNT(*) FROM channel_messages WHERE direction='rx' AND read_at IS NULL").fetchone()[0]
            where=[];params=[]
            if unread:where.append("direction='rx' AND read_at IS NULL")
            if channel:where.append("channel=?");params.append(channel)
            if direction:where.append("direction=?");params.append(direction)
            if search:
                where.append("(instr(lower(text),lower(?))>0 OR instr(lower(sender),lower(?))>0)")
                params.extend((search,search))
            if before:where.append("id<?");params.append(before)
            sql="SELECT id,received,channel,slot,direction,sender,text,rssi,snr,hops,read_at FROM channel_messages"
            if where:sql+=" WHERE "+" AND ".join(where)
            sql+=" ORDER BY id DESC LIMIT ?"
            rows=[dict(r) for r in db.execute(sql,(*params,limit+1))]
        return {"enabled":True,"items":rows[:limit],"channels":channels,"has_more":len(rows)>limit,
                "days":self.days,"limit":self.limit,"unread_count":count}

    def mark_read(self,ids):
        if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(type(i) is not int or not 1<=i<=9223372036854775807 for i in ids):
            raise ValueError("Wybierz 1–100 wiadomości")
        if not self.enabled or not self.path.exists():return 0
        with self.connect() as db:
            self.prune(db,time.time())
            placeholders=",".join("?" for _ in ids)
            return db.execute(f"UPDATE channel_messages SET read_at=? WHERE direction='rx' AND read_at IS NULL AND id IN ({placeholders})",(time.time(),*ids)).rowcount

    def unread_count(self):
        if not self.enabled or not self.path.exists():return 0
        try:
            with self.connect() as db:
                return db.execute("SELECT COUNT(*) FROM channel_messages WHERE direction='rx' AND read_at IS NULL AND received>?",(time.time()-self.days*86400,)).fetchone()[0]
        except (sqlite3.Error,OSError):return 0

    def maintenance(self):
        if not self.path.exists():
            return
        try:
            with self.connect() as db:self.prune(db,time.time())
        except (sqlite3.Error,OSError) as e:
            self.error=True
            LOG.warning("Nie udało się ograniczyć historii (%s)",type(e).__name__)

    def clear(self):
        if self.path.exists():
            with self.connect() as db:db.execute("DELETE FROM channel_messages")
        self.error=False
