import os,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch,AsyncMock
from types import SimpleNamespace
from region_profile import parse_profile,PROVINCES
from radio_tcp import validate_tcp,connect_tcp
from bot import Config,match_codes,parse_command,command_allowed,Route,parse_imgw,weather
from sources import get_rso
from meshcore import EventType
class Universal(unittest.TestCase):
    def setUp(self):
        self.p=parse_profile({"province":"14","counties":{"1465":{"name":"Warszawa","aliases":["Warszawa","Warszawie"]}},"local_codes":["1465"],"weather":{"centrum":["Warszawa",52.23,21.01],"nowy jork":["Nowy Jork",40.71,-74.00]},"default_city":"centrum"})
    def test_teryt(self):
        self.assertEqual(len(PROVINCES),16)
        self.assertEqual(match_codes(["1465011"],self.p),"Warszawa")
        self.assertEqual(match_codes(["06","0663"],self.p),"")
        self.assertEqual(match_codes(["14"],self.p),"woj. mazowieckie")
        self.assertEqual(self.p.scope(["woj. mazowieckie: powiaty: Warszawa"]),["1465"])
        self.assertEqual(self.p.scope(["powiaty: Warszawa"]),[])
        self.assertEqual(self.p.scope(["woj. lubelskie i woj. mazowieckie: powiaty: Warszawa"]),[])
    def test_weather_alias(self):
        c=parse_command({"channel_idx":1,"text":"radio: !pogoda Nowy Jork"},1,self.p)
        self.assertEqual(c,"!pogoda nowy jork")
        self.assertTrue(command_allowed(Route(1,"#moj-kanal","manual",True,("!pogoda",)),c,self.p))
        self.assertIsNone(parse_command({"channel_idx":1,"text":"!pogoda Bielsko"},1,self.p))
        def fake(url,params):
            self.assertEqual(params["latitude"],40.71)
            return {"current":{"time":"test", "temperature_2m":12,"relative_humidity_2m":50,"wind_speed_10m":2,"precipitation":0}}
        self.assertIn("Nowy Jork",weather("nowy jork",fetcher=fake,profile=self.p))
    def test_empty_neutral(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"STATE_DIR":d},clear=True):
            c=Config.from_env()
            self.assertTrue(c.dry);self.assertEqual(c.routes(),[]);self.assertIsNone(c.profile.province)
        self.assertEqual(get_rso(profile=parse_profile({})),([],"brak profilu"))
    def test_bounds(self):
        for x in ({"province":"99"},{"province":"14","counties":{"0663":{"name":"Lublin"}}},{"weather":{"a":["x",100,1]}}):
            with self.assertRaises(ValueError):parse_profile(x)
        for host in ("8.8.8.8","example.org","169.254.169.254"):
            with self.assertRaises(ValueError):validate_tcp(host,5000)
        validate_tcp("192.168.1.40",5000)
class TCP(unittest.IsolatedAsyncioTestCase):
    async def test_protocol(self):
        cfg=SimpleNamespace(tcp_host="192.168.1.40",tcp_port=5000)
        mc=SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_name":"Public"}))),disconnect=AsyncMock())
        with patch("meshcore.MeshCore.create_tcp",new=AsyncMock(return_value=mc)) as connect:
            got,endpoint=await connect_tcp(cfg)
            self.assertIs(got,mc);self.assertEqual(endpoint,"192.168.1.40:5000")
            connect.assert_awaited_once_with("192.168.1.40",5000,auto_reconnect=False)
            mc.commands.get_channel.return_value=SimpleNamespace(type=EventType.ERROR,payload={})
            with self.assertRaises(RuntimeError):await connect_tcp(cfg)
            mc.disconnect.assert_awaited_once()
