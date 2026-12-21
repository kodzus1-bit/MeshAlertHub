import asyncio
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot

NOW = bot.dt("2026-12-19T13:00:00+01:00")
METEO = {"id":"test-001","nazwa_zdarzenia":"Test burzy","stopien":"2",
         "obowiazuje_od":"2026-12-19 20:00:00","obowiazuje_do":"2026-12-20 10:00:00",
         "tresc":"TEST, nie prawdziwy alert","teryt":["0663","0609","0620","0618","0201"]}
HYDRO = {"stopień":"-1","data_od":"2026-05-20 08:31:45","data_do":"9999-12-31 23:59:59",
         "zdarzenie":"Test suszy","przebieg":"TEST, nie prawdziwy alert",
         "obszary":[{"wojewodztwo":"lubelskie","opis":"lubelskie, zlewnia Wieprza","kod_zlewni":["test"]},
                    {"wojewodztwo":"łódzkie","opis":"łódzkie, Warta","kod_zlewni":["test"]}]}
IMPORT = {"source":"RCB","teryt":["06"],"issued":"2026-12-19T12:00:00+01:00",
          "expires":"2026-12-19T18:00:00+01:00","text":"TEST","test":True}

class Parsing(unittest.TestCase):
    def test_exact_and_gmina(self):
        for code in bot.AREAS:
            self.assertEqual(bot.match_codes([code]),bot.AREAS[code])
        self.assertEqual(bot.match_codes(["0609011"]),"pow. lubelski")
        self.assertEqual(bot.match_codes(["06"]),"woj. lubelskie")
        self.assertEqual(bot.match_codes(["0619","0664","1409"]),"")
    def test_invalid_teryt(self):
        with self.assertRaises(ValueError): bot.match_codes(["060"])
    def test_meteo(self):
        a,=bot.parse_imgw("IMGW-M",[METEO],NOW)
        self.assertIn("pow. tomaszowski",a.area)
        self.assertGreater(a.start,NOW)
    def test_meteo_official_no_warnings(self):
        import json
        reply=json.loads(r'{"message":"Brak ostrze\u017ce\u0144 meteorologicznych"}')
        self.assertEqual(bot.parse_imgw("IMGW-M",reply,NOW),[])
        self.assertEqual(bot.parse_imgw("IMGW-M",[],NOW),[])
    def test_unknown_messages_are_not_no_warnings(self):
        for source,reply in (
            ("IMGW-M",{"message":"Błąd serwera"}),
            ("IMGW-M",{"message":"Brak ostrzeżeń meteorologicznych","error":True}),
            ("IMGW-H",{"message":"Brak ostrzeżeń meteorologicznych"}),
        ):
            with self.subTest(source=source,reply=reply),self.assertRaises(ValueError):
                bot.parse_imgw(source,reply,NOW)
    def test_expired_and_unrelated(self):
        self.assertEqual(bot.parse_imgw("IMGW-M",[{**METEO,"teryt":["1401"]}],NOW),[])
        self.assertEqual(bot.parse_imgw("IMGW-M",[{**METEO,"obowiazuje_do":"2026-12-19 12:00:00"}],NOW),[])
    def test_hydro(self):
        a,=bot.parse_imgw("IMGW-H",[HYDRO],NOW)
        self.assertIn("Wieprza",a.area)
        self.assertNotIn("Warta",a.area)
        self.assertNotIn("st.-1",a.title)
        self.assertEqual(a.end.year,9999)
    def test_unknown_api(self):
        with self.assertRaises(ValueError): bot.parse_imgw("IMGW-M",{},NOW)
        with self.assertRaises(KeyError): bot.parse_imgw("IMGW-H",[{}],NOW)
    def test_import(self):
        x=bot.parse_import(IMPORT,NOW)
        self.assertIn("TEST",x.message)
        self.assertIsNone(bot.parse_import({**IMPORT,"teryt":["1409"]},NOW))
        self.assertIsNone(bot.parse_import({**IMPORT,"expires":"2026-12-19 12:30:00"},NOW))
        with self.assertRaises(ValueError): bot.parse_import({**IMPORT,"source":"FAKE"},NOW)
    def test_revisions(self):
        a,=bot.parse_imgw("IMGW-M",[METEO,METEO],NOW)
        b,=bot.parse_imgw("IMGW-M",[{**METEO,"tresc":"Aktualizacja"}],NOW)
        self.assertNotEqual(a.key,b.key)
        c,=bot.parse_imgw("IMGW-M",[{**METEO,"teryt":list(reversed(METEO["teryt"]))}],NOW)
        self.assertEqual(a.key,c.key)
    def test_chunks_utf8(self):
        msg="Zażółć gęślą jaźń "*30
        parts=bot.chunks(msg)
        self.assertTrue(all(len(p.encode())<=150 for p in parts))
        self.assertEqual(" ".join(p.split(" ",1)[1] for p in parts),msg.strip())
        self.assertTrue(all(len(p.encode())<=150 for p in bot.chunks("ą"*500)))
    def test_commands(self):
        def p(text,channel=1):return bot.parse_command({"channel_idx":channel,"text":text},1)
        self.assertEqual(p("Ja: !pogoda Zamość"),"!pogoda zamosc")
        self.assertEqual(p("Ja: !prognoza Tomaszów Lubelski"),"!prognoza tomaszow")
        self.assertIsNone(p("Ja: !ping",2))
        self.assertIsNone(p("Ja: abc !ping"))
    def test_usb_selection(self):
        def port(device,product,vid=0,serial=""):return SimpleNamespace(device=device,product=product,manufacturer="",description="",vid=vid,serial_number=serial)
        a=port("/dev/ttyACM0","XIAO",serial="ABC")
        b=port("/dev/ttyACM1","Modem")
        self.assertEqual(bot.select_port([a,b]),a.device)
        self.assertEqual(bot.select_port([a,b],"ABC"),a.device)
        with self.assertRaises(RuntimeError): bot.select_port([b])
        with self.assertRaises(RuntimeError): bot.select_port([a,port("/dev/ttyACM2","Seeed")])
    def test_weather(self):
        f=lambda *args: {"current":{"temperature_2m":4,"relative_humidity_2m":80,"wind_speed_10m":10,
                                   "precipitation":0,"time":"2026-12-19T13:00"},
                         "daily":{"time":["2026-12-19","2026-12-20"],"temperature_2m_min":[0,1],
                                  "temperature_2m_max":[4,5],"precipitation_sum":[0,1],"wind_gusts_10m_max":[10,20]}}
        self.assertIn("Zamość",bot.weather("zamosc",fetcher=f))
        self.assertIn("2026-12-20",bot.weather("lublin",True,fetcher=f))
    def test_db_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"db"
            s=bot.Store(p);s.mark("id");s.close()
            s=bot.Store(p);self.assertTrue(s.has("id"));s.close()

class RadioTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_and_retry(self):
        with tempfile.TemporaryDirectory() as d:
            cfg=bot.Config(state_dir=Path(d),tx_gap=0)
            b=bot.Bot(cfg)
            events=SimpleNamespace(OK="ok")
            mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock(return_value=SimpleNamespace(type="ok"))))
            with patch.dict(sys.modules,{"meshcore":SimpleNamespace(EventType=events)}):
                await b.send(mc,"Test","key")
                await b.send(mc,"Test","key")
                self.assertEqual(mc.commands.send_chan_msg.await_count,1)
                mc.commands.send_chan_msg.return_value=SimpleNamespace(type="error")
                with self.assertRaises(RuntimeError):await b.send(mc,"Test","key2")
                mc.commands.send_chan_msg.return_value=SimpleNamespace(type="ok")
                await b.send(mc,"Test","key2")
                self.assertEqual(mc.commands.send_chan_msg.await_count,3)
            b.store.close()

    async def test_channel_mismatch_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            cfg=bot.Config(port=d,state_dir=Path(d))
            b=bot.Bot(cfg)
            events=SimpleNamespace(CHANNEL_INFO="info",CHANNEL_MSG_RECV="recv")
            mc=SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(return_value=SimpleNamespace(type="info",payload={"channel_name":"Public"}))),disconnect=AsyncMock())
            fake=SimpleNamespace(EventType=events,MeshCore=SimpleNamespace(create_serial=AsyncMock(return_value=mc)))
            with patch.dict(sys.modules,{"meshcore":fake}),patch("bot.connect_radio",new=AsyncMock(return_value=(mc,d))):
                with self.assertRaisesRegex(RuntimeError,"Niezgodny kanał"):await b.session()
            mc.disconnect.assert_awaited_once()
            b.store.close()

    async def test_reconnect_loop(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d),dry=False))
            b.session=AsyncMock(side_effect=[RuntimeError("USB gone"),asyncio.CancelledError()])
            with patch("bot.asyncio.sleep",new=AsyncMock()):
                with self.assertRaises(asyncio.CancelledError):await b.run()
            self.assertEqual(b.session.await_count,2)
            b.store.close()

    async def test_receive_dedup_without_arrival_rate_limit(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d)))
            event=SimpleNamespace(payload={"channel_idx":1,"text":"Ja: !ping","sender_timestamp":123})
            with patch("bot.time.monotonic",return_value=1000):
                await b.receive(event);await b.receive(event)
            self.assertEqual(b.queue.qsize(),1)
            b.store.close()

class LibraryContract(unittest.IsolatedAsyncioTestCase):
    async def test_real_library_send(self):
        try:
            from meshcore import EventType
            from meshcore.commands.messaging import MessagingCommands
        except ImportError:
            self.skipTest("Zainstaluj requirements.txt")
        dummy=SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(type=EventType.OK)))
        result=await MessagingCommands.send_chan_msg(dummy,1,"TEST ż",timestamp=1)
        self.assertEqual(result.type,EventType.OK)
        args=dummy.send.await_args.args
        self.assertEqual(args[0],b"\x03\x00\x01"+(1).to_bytes(4,"little")+"TEST ż".encode())
        self.assertIn(EventType.OK,args[1])
    async def test_real_library_set_path_hash_mode(self):
        from meshcore import EventType
        from meshcore.commands.device import DeviceCommands
        for mode in (0,1,2):
            dummy=SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(type=EventType.OK)))
            await DeviceCommands.set_path_hash_mode(dummy,mode)
            args=dummy.send.await_args.args
            self.assertEqual(args[0],bytes((0x3d,0,mode)))
            self.assertIn(EventType.OK,args[1])
    async def test_real_library_get_channel(self):
        try:
            from meshcore import EventType
            from meshcore.commands.device import DeviceCommands
        except ImportError:
            self.skipTest("Zainstaluj requirements.txt")
        dummy=SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(type=EventType.CHANNEL_INFO)))
        result=await DeviceCommands.get_channel(dummy,1)
        self.assertEqual(result.type,EventType.CHANNEL_INFO)
        self.assertEqual(dummy.send.await_args.args[0],b"\x1f\x01")

if __name__=="__main__":unittest.main()
