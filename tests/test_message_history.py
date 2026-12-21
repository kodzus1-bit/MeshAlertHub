import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,AsyncMock
from meshcore import EventType
from bot import Bot,Config,Route
from message_history import MessageHistory
from html.parser import HTMLParser

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        self.h=MessageHistory(self.path,days=7,limit=3)
        self.r=Route(1,"#alertylubelskie","all",True)
    def tearDown(self):self.temp.cleanup()
    def test_rx_and_tx_metadata_and_permissions(self):
        self.h.rx(self.r,{"text":"Ola: Cześć","sender_timestamp":1234,"RSSI":-90,"SNR":5.5,"path_len":2})
        self.h.tx(self.r,"[INFO operatora] test")
        result=self.h.query()
        self.assertEqual(len(result["items"]),2)
        rx=result["items"][1]
        self.assertEqual((rx["sender"],rx["text"],rx["rssi"],rx["snr"],rx["hops"]),("Ola","Cześć",-90,5.5,2))
        self.assertEqual(result["items"][0]["direction"],"tx")
        self.assertEqual(os.stat(self.h.path).st_mode & 0o777,0o600)
    def test_fingerprint_dedup_without_timestamp_not_guessed(self):
        p={"text":"Ola: test","sender_timestamp":321}
        self.h.rx(self.r,p);self.h.rx(self.r,p)
        self.assertEqual(len(self.h.query()["items"]),1)
        self.h.rx(self.r,{"text":"Ola: test"});self.h.rx(self.r,{"text":"Ola: test"})
        self.assertEqual(len(self.h.query()["items"]),3)
    def test_retention_and_cap(self):
        now=time.time()
        with patch("message_history.time.time",return_value=now-8*86400):self.h.tx(self.r,"old")
        self.h.maintenance()
        self.assertEqual(self.h.query()["items"],[])
        for i in range(7):self.h.tx(self.r,str(i))
        self.assertEqual([x["text"] for x in self.h.query()["items"]],["6","5","4"])
    def test_query_filters_and_older_pages(self):
        self.h.tx(self.r,"test 100%")
        self.h.rx(self.r,{"text":"Ola: cześć"})
        self.h.rx(Route(4,"#lublin","local",True),{"text":"Jan: test"})
        self.assertEqual(len(self.h.query(direction="rx")["items"]),2)
        self.assertEqual(len(self.h.query(channel="#lublin")["items"]),1)
        self.assertEqual(len(self.h.query(search="100%")["items"]),1)
        self.assertEqual(len(self.h.query(search="' OR 1=1 --")["items"]),0)
        page=self.h.query(limit=1)
        self.assertTrue(page["has_more"])
        self.assertEqual(len(self.h.query(before=page["items"][0]["id"])["items"]),2)
    def test_disabled_and_clear(self):
        h=MessageHistory(self.path,enabled=False)
        h.tx(self.r,"not saved");self.assertFalse(h.path.exists())
        self.h.tx(self.r,"saved")
        h.clear()
        self.assertEqual(self.h.query()["items"],[])
    def test_sql_error_not_fatal(self):
        self.h.path.mkdir()
        self.h.rx(self.r,{"text":"test"})
        self.assertTrue(self.h.error)

class ReceiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_manual_receive_no_commands_and_no_dm(self):
        with tempfile.TemporaryDirectory() as d:
            b=Bot(Config(state_dir=Path(d)))
            try:
                b.update_routes([Route(6,"#manual","manual",False)])
                for kind,idx,txt in [(EventType.CHANNEL_MSG_RECV,6,"Ola: test"),(EventType.CHANNEL_MSG_RECV,7,"nieaktywne"),(EventType.CONTACT_MSG_RECV,6,"prywatne")]:
                    await b.receive(SimpleNamespace(type=kind,payload={"channel_idx":idx,"text":txt,"sender_timestamp":1}))
                self.assertEqual(b.queue_depth(),0)
                data=b.messages.query()
                self.assertEqual(len(data["items"]),1)
                self.assertEqual(data["items"][0]["text"],"test")
            finally:b.store.close()
    async def test_accepted_tx_only(self):
        with tempfile.TemporaryDirectory() as d:
            b=Bot(Config(state_dir=Path(d),dry=False))
            try:
                b.last_tx=-99999
                mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock(return_value=SimpleNamespace(type=EventType.OK))))
                await b.send(mc,"hello")
                b.last_tx=-99999
                mc.commands.send_chan_msg.return_value=SimpleNamespace(type=EventType.ERROR)
                with self.assertRaises(RuntimeError):await b.send(mc,"failed")
                self.assertEqual([r["text"] for r in b.messages.query()["items"]],["hello"])
            finally:b.store.close()

class HTMLTests(unittest.TestCase):
    def test_routes_unique_and_existing_controls(self):
        class Parser(HTMLParser):
            def __init__(self):super().__init__();self.ids=[];self.views=[];self.nav=[]
            def handle_starttag(self,tag,attrs):
                a=dict(attrs)
                if "id" in a:self.ids.append(a["id"])
                if "data-view" in a:self.views.append(a["data-view"])
                if "data-page" in a:self.nav.append(a["data-page"])
        p=Parser();p.feed((Path(__file__).parent.parent/"panel.html").read_text())
        self.assertEqual(set(p.views),{"/admin","/logi","/radio","/kanaly","/wiadomosci","/historia","/odtwarzacz","/kontakty","/mapa","/telemetria","/komendy","/alerty","/ustawienia"})
        self.assertEqual(set(p.views),set(p.nav))
        self.assertEqual(len(p.ids),len(set(p.ids)))
        for x in ("message-list","history-channel","manual-form","scan-slots","command-channel","old-password","rpt-zoom-dialog","rpt-chart-zoom","rpt-zoom-temperature","rpt-detail-battery","rpt-line-voltage"):self.assertIn(x,p.ids)
