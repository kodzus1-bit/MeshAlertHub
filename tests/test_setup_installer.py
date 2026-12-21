import asyncio
import hashlib
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
import zipfile

import setup_wizard as w
from setup_radio import check_slots
from meshcore import EventType

ROOT=pathlib.Path(__file__).resolve().parents[1]
def ev(name,key=None):
    return SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_name":name,"channel_secret":key})
def route(name="#demo",idx=1):
    return SimpleNamespace(index=idx,name=name,policy="manual")
class Wizard(unittest.TestCase):
    def test_region_none(self):
        with patch("builtins.input",side_effect=["0","",""]):
            self.assertIsNone(w.region()["province"])
    def test_region_county_weather(self):
        with patch("builtins.input",side_effect=["14","n","0663","1465","Warszawa","Warszawie|Warszawa","t","","centrum","Warszawa","52.23","21.01","",""]):
            p=w.region()
        self.assertEqual(p["province"],"14")
        self.assertEqual(p["local_codes"],["1465"])
        self.assertEqual(p["weather"]["centrum"],["Warszawa",52.23,21.01])
    def test_env_render_no_injection(self):
        rendered=w.render_env("DRY_RUN=0\nKEEP=1\n",{"DRY_RUN":"1","TEST_LOCATION":"Moja stacja"})
        self.assertEqual(rendered.count("DRY_RUN="),1)
        self.assertIn('DRY_RUN="1"',rendered)
        self.assertIn('TEST_LOCATION="Moja stacja"',rendered)
        self.assertIn("KEEP=1",rendered)
        for value in ("$(touch /tmp/x)","abc`x`",'a"b',"a\nb","a\\b"):
            with self.assertRaises(ValueError):w.env_value(value)
    def test_private_panel_network(self):
        for addr in ("10.0.0.17","192.168.10.17","172.16.0.17"):
            self.assertTrue(w.private_addr(addr))
        for addr in ("8.8.8.8","127.0.0.1","169.254.1.1","foo"):
            self.assertFalse(w.private_addr(addr))
    def test_initial_routes_manual(self):
        with patch("builtins.input",side_effect=["t","1","#demo","manual","n","n"]):
            rows=w.routes({"local_codes":[],"province":"14"})
        self.assertEqual(rows,[{"index":1,"name":"#demo","policy":"manual","commands":False,"command_keys":[]}])

class Radio(unittest.IsolatedAsyncioTestCase):
    async def test_empty_slot_not_written_without_consent(self):
        c=SimpleNamespace(get_channel=AsyncMock(return_value=ev("")),set_channel=AsyncMock())
        with self.assertRaises(RuntimeError):await check_slots(SimpleNamespace(commands=c),[route()])
        c.set_channel.assert_not_awaited()
    async def test_refuse_occupied_slot(self):
        c=SimpleNamespace(get_channel=AsyncMock(return_value=ev("#other",b"0"*16)),set_channel=AsyncMock())
        with self.assertRaises(RuntimeError):await check_slots(SimpleNamespace(commands=c),[route()],True)
        c.set_channel.assert_not_awaited()
    async def test_empty_with_exact_readback(self):
        key=hashlib.sha256(b"#demo").digest()[:16]
        c=SimpleNamespace(get_channel=AsyncMock(side_effect=[ev(""),ev("#demo",key)]),
                          set_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.OK)))
        await check_slots(SimpleNamespace(commands=c),[route()],True)
        c.set_channel.assert_awaited_once_with(1,"#demo")
    async def test_wrong_key(self):
        c=SimpleNamespace(get_channel=AsyncMock(return_value=ev("#demo",b"0"*16)),set_channel=AsyncMock())
        with self.assertRaises(RuntimeError):await check_slots(SimpleNamespace(commands=c),[route()],True)
        c.set_channel.assert_not_awaited()

class Release(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.d=pathlib.Path(self.temp.name)
        s=(ROOT/"install-online.sh").read_text()
        self.extract=s.split("<<'PY'\n",1)[1].split("\nPY\n",1)[0]
    def tearDown(self): self.temp.cleanup()
    def prepare(self,wrong_hash=False,extra=None,version="v3.0.0"):
        a=self.d/"MeshAlertHub-v3.0.0.zip"
        with zipfile.ZipFile(a,"w") as z:
            z.writestr("MeshAlertHub-v3.0.0/VERSION",version)
            z.writestr("MeshAlertHub-v3.0.0/setup.sh","# test only\n")
            if extra:z.writestr(extra,"invalid")
        digest="0"*64 if wrong_hash else hashlib.sha256(a.read_bytes()).hexdigest()
        (self.d/"SHA256SUMS.txt").write_text(f"{digest}  {a.name}\n")
    def verify(self):
        return subprocess.run([sys.executable,"-c",self.extract,str(self.d),"v3.0.0"],capture_output=True,text=True)
    def test_verified_extract(self):
        self.prepare()
        self.assertEqual(self.verify().returncode,0)
        self.assertTrue((self.d/"MeshAlertHub-v3.0.0/setup.sh").is_file())
    def test_checksum_error(self):
        self.prepare(wrong_hash=True)
        self.assertNotEqual(self.verify().returncode,0)
        self.assertFalse((self.d/"MeshAlertHub-v3.0.0").exists())
    def test_path_escape(self):
        self.prepare(extra="MeshAlertHub-v3.0.0/../evil")
        self.assertNotEqual(self.verify().returncode,0)
        self.assertFalse((self.d/"evil").exists())
    def test_wrong_version(self):
        self.prepare(version="v3.9.9")
        self.assertNotEqual(self.verify().returncode,0)
    def test_parameter_rejection(self):
        for repo in ["https://evil.example/","../x","owner/.."]:
            p=subprocess.run(["bash",str(ROOT/"install-online.sh"),"--repo",repo,"--verify-only"],capture_output=True)
            self.assertEqual(p.returncode,2)
if __name__=="__main__":unittest.main()
