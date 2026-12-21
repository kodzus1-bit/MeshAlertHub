import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot
from diagnostics import Diagnostics, COMMANDS, hops_and_path

class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.d=Diagnostics()
    def test_all_commands(self):
        for cmd in COMMANDS:
            self.assertEqual(bot.parse_command({"channel_idx":4,"text":"Ja: "+cmd},4),cmd)
    def test_path_formats(self):
        for size in (1,2,3,4):
            path="AB"*size+"00"*size
            self.assertEqual(hops_and_path({"path_len":2,"path_hash_mode":size-1,"path":path}),(2,["AB"*size,"00"*size]))
        self.assertEqual(hops_and_path({"path_len":255}),(0,[]))
        self.assertEqual(hops_and_path({"path_len":0}),(0,[]))
        self.assertEqual(hops_and_path({"path_len":2,"path_hash_mode":0,"path":"AB"}),(2,None))
        self.assertEqual(hops_and_path({}),(None,None))
    def test_test_report(self):
        p={"path_len":3,"path_hash_mode":0,"path":"12A48F","SNR":-2.5,"RSSI":-101}
        s=self.d.answer("!test",1,p)
        for v in ("12>A4>8F","-2.5dB","-101dBm"):
            self.assertIn(v,s)
        self.assertIn("0dB",self.d.answer("!test",1,{"SNR":0}))
        self.assertIn("brak danych",self.d.answer("!test",1,{}))
    def test_collision_and_repeater_filter(self):
        self.d.repeater("12"+"00"*31,"RepeaterA",2,True)
        self.d.repeater("12"+"11"*31,"RepeaterB",2,True)
        self.d.repeater("34"+"22"*31,"PrivatePerson",1,True)
        self.assertEqual(self.d.lookup("12"),"wiele?")
        self.assertEqual(self.d.lookup("1200"),"RepeaterA?")
        self.assertNotIn("PrivatePerson",self.d.answer("!repeater",1,{}))
    def test_raw_advert_and_expiry(self):
        with patch("diagnostics.time.monotonic",return_value=1000):
            self.d.advert({"payload_type":4,"adv_key":"ab"*32,"adv_name":"Node","adv_type":2})
            self.assertIn("Node",self.d.answer("!repeater",1,{}))
            self.d.contacts({"a":{"public_key":"ab"*32,"adv_name":"Trusted","type":2}})
            self.d.advert({"payload_type":4,"adv_key":"ab"*32,"adv_name":"Other","adv_type":2})
            self.assertEqual(self.d.lookup("AB"),"Trusted?")
            self.d.advert({"payload_type":4,"adv_key":"cd"*32,"adv_name":"Fresh","adv_type":2})
        with patch("diagnostics.time.monotonic",return_value=5000):
            self.assertNotIn("Fresh",self.d.answer("!repeater",1,{}))
            self.assertEqual(self.d.lookup("CD"),"?")
    def test_heard_channel_privacy_and_expiry(self):
        with patch("diagnostics.time.monotonic",return_value=1000):
            self.d.observe(1,{"text":"Alice: test"})
            self.d.observe(4,{"text":"Bob: test"})
            self.assertIn("Alice",self.d.answer("!heard",1,{}))
            self.assertNotIn("Bob",self.d.answer("!heard",1,{}))
        with patch("diagnostics.time.monotonic",return_value=1601):
            self.assertNotIn("Alice",self.d.answer("!heard",1,{}))
    def test_radio_stats_uptime(self):
        self.d.connected=True
        self.d.radio={"radio_freq":869.618,"radio_bw":62.5,"radio_sf":8,"radio_cr":5,"tx_power":22}
        self.assertIn("869.618MHz",self.d.answer("!radio",1,{}))
        self.d.rx[1]=7; self.d.tx[1]=4; self.d.commands[1]=3
        self.assertIn("RX 7",self.d.answer("!statystyki",1,{}))
        self.assertIn("TX 4",self.d.answer("!statystyki",1,{}))
        with patch("diagnostics.time.monotonic",return_value=self.d.started+7320.5):
            self.assertIn("2h02m",self.d.answer("!uptime",1,{}))
    def test_config(self):
        with patch.dict("os.environ",{"CMD_GAP_SECONDS":"45","TX_GAP_SECONDS":"40"},clear=True):
            c=bot.Config.from_env()
            self.assertEqual((c.cmd_gap,c.tx_gap),(45,40))
        with patch.dict("os.environ",{"CMD_GAP_SECONDS":"10"},clear=True):
            with self.assertRaises(ValueError): bot.Config.from_env()

class DiagnosticRouting(unittest.IsolatedAsyncioTestCase):
    async def test_no_emergency_origin_and_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d),multi=True,emergency=True,test_enabled=True))
            p={"channel_idx":3,"text":"Ja: !test","path_len":0,"SNR":5,"sender_timestamp":123}
            with patch("bot.time.monotonic",return_value=1000):
                await b.receive(SimpleNamespace(payload=p))
                self.assertTrue(b.queue.empty())
                p["channel_idx"]=5
                await b.receive(SimpleNamespace(payload=p))
                p["SNR"]=8
                await b.receive(SimpleNamespace(payload=p))
            self.assertEqual(b.queue.qsize(),1)
            request=b.queue.get_nowait()
            self.assertEqual(request.route.index,5)
            self.assertEqual(request.metadata["SNR"],5)
            self.assertEqual(b.diag.rx[5],2)
            self.assertEqual(b.diag.rx[3],0)
            b.store.close()
    async def test_command_loop_real_response(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d),multi=True,test_enabled=True))
            await b.receive(SimpleNamespace(payload={"channel_idx":5,"text":"Ja: !test","path_len":0,"SNR":1}))
            b.send=AsyncMock(side_effect=asyncio.CancelledError)
            with self.assertRaises(asyncio.CancelledError):
                await b.command_loop(None)
            self.assertIn("TEST OK",b.send.await_args.args[1])
            self.assertEqual(b.send.await_args.kwargs["route"].index,5)
            b.store.close()
