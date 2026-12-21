import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from meshcore import EventType
from bot import Bot,Config,Route,command_allowed,route_allows
from channel_admin import add_spec
from message_history import MessageHistory

class Archive(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        self.h=MessageHistory(self.path,days=7,limit=0)
        self.r=Route(0,"Public","manual",False)
    def tearDown(self):self.temp.cleanup()
    def test_read_keeps_archive_and_seven_day_expiry(self):
        stamp=time.time()
        with patch("message_history.time.time",return_value=stamp):
            self.h.rx(self.r,{"text":"Ola: 1"})
            self.h.rx(self.r,{"text":"Ola: 2"})
        rows=self.h.query(unread=True)["items"]
        self.assertEqual(len(rows),2)
        self.assertEqual(self.h.unread_count(),2)
        self.assertEqual(self.h.mark_read([rows[0]["id"]]),1)
        self.assertEqual(self.h.unread_count(),1)
        self.assertEqual(len(self.h.query()["items"]),2)
        with patch("message_history.time.time",return_value=stamp+7*86400):
            self.h.maintenance()
            self.assertEqual(self.h.query()["items"],[])
    def test_migration_old_db(self):
        with sqlite3.connect(self.h.path) as db:
            db.execute("CREATE TABLE channel_messages(id INTEGER PRIMARY KEY AUTOINCREMENT, received REAL NOT NULL, channel TEXT NOT NULL, slot INTEGER NOT NULL, direction TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL, rssi REAL,snr REAL,hops INTEGER,fingerprint TEXT)")
            db.execute("INSERT INTO channel_messages(received,channel,slot,direction,sender,text) VALUES(?,?,?,?,?,?)",(time.time(),"Public",0,"rx","Ola","old"))
        self.assertEqual(self.h.unread_count(),1)
        item=self.h.query(unread=True)["items"][0]
        self.assertEqual(item["text"],"old")
        self.h.mark_read([item["id"]])
        self.assertEqual(self.h.unread_count(),0)
        self.assertEqual(len(self.h.query()["items"]),1)
    def test_read_validation_and_no_cap_default(self):
        self.assertEqual(self.h.limit,0)
        for bad in ([],[True],[0],["1"],[{}],None,[1]*101):
            with self.assertRaises(ValueError):self.h.mark_read(bad)
        self.h.rx(self.r,{"text":"1"})
        self.h.tx(self.r,"local fixture")
        self.assertEqual(self.h.unread_count(),1)
        self.assertEqual(len(self.h.query(unread=True)["items"]),1)
        self.assertEqual(self.h.mark_read([x["id"] for x in self.h.query()["items"]]),1)
        self.assertEqual(len(self.h.query()["items"]),2)

class PublicRX(unittest.IsolatedAsyncioTestCase):
    async def test_only_verified_public_and_no_tx_even_legacy_route(self):
        with tempfile.TemporaryDirectory() as d:
            b=Bot(Config(state_dir=Path(d),dry=False))
            try:
                mc=SimpleNamespace(is_connected=True,self_info={},commands=SimpleNamespace(
                    get_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_idx":0,"channel_name":"Public"})),
                    send_chan_msg=AsyncMock()))
                pkt=SimpleNamespace(type=EventType.CHANNEL_MSG_RECV,payload={"channel_idx":0,"text":"Ola: !test","sender_timestamp":1})
                await b.receive(pkt)
                self.assertEqual(b.messages.query()["items"],[])
                await b.verify_public(mc)
                await b.receive(pkt)
                self.assertEqual(b.messages.query(channel="Public")["items"][0]["text"],"!test")
                self.assertEqual(b.queue_depth(),0)
                # Even a legacy explicit Public route is forced RX-only at every layer.
                r=Route(0,"Public","all",True,("!test",))
                b.routes.append(r)
                b.diag.connected=True;b.panel.attach(mc,"/dev/ttyACM0")
                self.assertFalse(command_allowed(r,"!test"))
                self.assertFalse(route_allows(r,None))
                self.assertEqual(await b.send(mc,"no",route=r),0)
                mc.commands.send_chan_msg.assert_not_awaited()
                with self.assertRaises(ValueError):await b.panel.manual_request(dict(index=0,text="no",confirm=True))
                with self.assertRaises(ValueError):await b.panel.channel_request(dict(kind="edit",index=0,name="Public",policy="all",commands=True,command_keys=["!test"],confirm=True))
                s=await b.panel.snapshot()
                self.assertTrue(s["public_rx"])
                self.assertEqual(s["unread_count"],1)
                self.assertTrue(s["channels"][-1]["read_only"])
                self.assertEqual(s["channels"][-1]["available_commands"],[])
                self.assertEqual((await b.panel.message_read({"ids":[b.messages.query()["items"][0]["id"]]}))["marked"],1)
                self.assertEqual(b.messages.unread_count(),0)
            finally:b.store.close()

    async def test_unknown_slot_and_attempt_add(self):
        with tempfile.TemporaryDirectory() as d:
            b=Bot(Config(state_dir=Path(d)))
            try:
                mc=SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_idx":0,"channel_name":"#inne"}))))
                await b.verify_public(mc)
                self.assertIsNone(b.public_route)
                await b.receive(SimpleNamespace(payload={"channel_idx":0,"text":"a"}))
                self.assertEqual(b.messages.query()["items"],[])
                for i,name in ((0,"#inne"),(1,"Public")):
                    with self.assertRaises(ValueError):
                        add_spec(dict(index=i,name=name,policy="all",commands=True,command_keys=["!test"],confirm=True))
            finally:b.store.close()
