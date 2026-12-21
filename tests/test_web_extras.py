import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from types import SimpleNamespace
from webauth import Auth
from webprefs import Preferences,validate,public_appearance,THEMES,ACCENTS,STYLES
from bot import Bot,Config
from meshcore import EventType

class PreferencesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        self.auth=Auth(self.path/"web-auth.json","x"*32,"10.0.0.0/24,127.0.0.0/8")
    def tearDown(self):self.temp.cleanup()
    def test_private_and_vpn(self):
        for ip in ("10.199.3.4","172.30.5.1","192.168.9.9"):
            self.assertTrue(self.auth.allowed(ip))
        self.assertFalse(self.auth.allowed("8.8.8.8"))
        self.auth.update_preferences({"allow_private":False,"vpn_networks":["100.64.10.2/24"]})
        self.assertTrue(self.auth.allowed("100.64.10.99"))
        self.assertFalse(self.auth.allowed("100.64.11.99"))
        self.assertFalse(self.auth.allowed("192.168.9.9"))
        a=Auth(self.path/"web-auth.json","x"*32,"10.0.0.0/24,127.0.0.0/8")
        self.assertTrue(a.allowed("100.64.10.99"))
        for bad in ["0.0.0.0/0","8.8.8.0/24","10.0.0.0/8","abc"]:
            with self.assertRaises(ValueError):a.update_preferences({"vpn_networks":[bad]})
    def test_idle_only_explicit_activity(self):
        self.auth.update_preferences({"idle_minutes":1})
        with patch("webauth.time.monotonic",return_value=100):
            cookie=self.auth.issue().split(";")[0]
        with patch("webauth.time.monotonic",return_value=130):
            self.assertTrue(self.auth.authenticated(cookie))
            self.assertTrue(self.auth.touch(cookie))
        with patch("webauth.time.monotonic",return_value=180):
            self.assertTrue(self.auth.authenticated(cookie))
        with patch("webauth.time.monotonic",return_value=191):
            self.assertFalse(self.auth.authenticated(cookie))
    def test_stations_persist_and_validate(self):
        p=Preferences(self.path/"prefs.json")
        p.update({"stations":[{"name":"Stacja test","url":"https://example.net/live.mp3"}],"volume":0.2,"autoplay":False,"theme":"light"})
        loaded=Preferences(p.path)
        self.assertEqual(p.data,loaded.data)
        self.assertEqual(loaded.path.stat().st_mode & 0o777,0o600)
        for url in ("file:///etc/passwd","javascript:alert(1)","https://u:p@example.net","https://example.net/a b"):
            with self.assertRaises(ValueError):p.update({"stations":[{"name":"x","url":url}]})
        with self.assertRaises(ValueError):p.update({"idle_minutes":0})

    def test_appearance_migration_and_persistence(self):
        path=self.path/"prefs-old.json"
        path.write_text(json.dumps({"theme":"light","idle_minutes":22}))
        p=Preferences(path)
        self.assertEqual(public_appearance(p.data),{"theme":"light","accent":"auto","style":"classic"})
        for key,options in (("theme",THEMES),("accent",ACCENTS),("style",STYLES)):
            for value in options:
                p.update({key:value})
                self.assertEqual(Preferences(path).data[key],value)
            for invalid in ("<script>",None,False,{},[]):
                with self.assertRaises(ValueError):p.update({key:invalid})
        self.assertEqual(p.data["idle_minutes"],22)

    def test_session_policy_migrates_once(self):
        path=self.path/"prefs-v274.json"
        path.write_text(json.dumps({"theme":"forest","idle_minutes":45,"remember_idle_minutes":120}))
        p=Preferences(path)
        self.assertEqual(p.data["remember_idle_minutes"],1440)
        self.assertEqual(p.data["theme"],"forest")
        self.assertEqual(p.data["idle_minutes"],45)
        self.assertEqual(json.loads(path.read_text())["_session_policy"],2)
        self.assertNotIn("_session_policy",p.data)
        p.update({"remember_idle_minutes":90})
        self.assertEqual(Preferences(path).data["remember_idle_minutes"],90)
        self.assertEqual(Preferences(self.path/"new.json").data["remember_idle_minutes"],1440)
        for invalid in (0,1441,True,"1440"):
            with self.assertRaises(ValueError):p.update({"remember_idle_minutes":invalid})
        with self.assertRaises(ValueError):p.update({"idle_minutes":721})
        with self.assertRaises(ValueError):p.update({"_session_policy":1})

    def test_public_appearance_filters_private_and_invalid(self):
        self.assertEqual(public_appearance({"theme":"forest","accent":"red","style":"modern","password":"private","vpn_networks":["private"]}),
                         {"theme":"forest","accent":"red","style":"modern"})
        self.assertEqual(public_appearance({"theme":{},"accent":"broken","style":None}),
                         {"theme":"dark","accent":"auto","style":"classic"})
        self.assertEqual(public_appearance(None),public_appearance({}))

class Telemetry(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.bot=Bot(Config(state_dir=Path(self.tmp.name),tx_gap=0,dry=False))
        self.p=self.bot.panel;self.key="ab"*32
        self.contact={"public_key":self.key,"type":2,"adv_name":"Test RPT"}
        self.mc=SimpleNamespace(is_connected=True,self_info={},contacts={self.key:self.contact},commands=SimpleNamespace(
            send_login_sync=AsyncMock(return_value=SimpleNamespace(type=EventType.LOGIN_SUCCESS,payload={"pubkey_prefix":self.key[:12]})),
            req_status_sync=AsyncMock(return_value={"bat":3900,"uptime":20,"secret":"omit"}),
            req_telemetry_sync=AsyncMock(return_value=[{"type":"temperature","channel":2,"value":18.5},{"type":"voltage","channel":1,"value":3.9}])
        ))
        self.bot.diag.connected=True;self.p.attach(self.mc,"/dev/ttyACM0")
    async def asyncTearDown(self):
        await self.p.stop_telemetry();self.bot.store.close();self.tmp.cleanup()

    async def test_login_and_status_no_secret(self):
        await self.p.telemetry_request(dict(key=self.key,mode="status",password="test-secret",confirm=True))
        await self.p.telemetry_task
        j=self.p.telemetry_job
        self.assertTrue(j["ok"])
        self.assertEqual(j["data"],[{"name":"bat","value":3900},{"name":"uptime","value":20}])
        self.assertNotIn("test-secret",json.dumps(await self.p.snapshot()))
        self.mc.commands.send_login_sync.assert_awaited_once()
        with self.assertRaises(ValueError):await self.p.telemetry_request(dict(key=self.key,mode="status",confirm=True))
    async def test_rpt_30_second_cooldown(self):
        self.p.telemetry_last=time.monotonic()-29
        with self.assertRaisesRegex(ValueError,"30 sekund"):
            await self.p.telemetry_request(dict(key=self.key,mode="status",confirm=True))
        self.p.telemetry_last=time.monotonic()-31
        await self.p.telemetry_request(dict(key=self.key,mode="status",confirm=True))
        await self.p.telemetry_task
        self.assertTrue(self.p.telemetry_job["ok"])

    async def test_telemetry_and_invalid_contacts(self):
        with self.assertRaises(ValueError):await self.p.telemetry_request(dict(key="12"*32,mode="telemetry",confirm=True))
        await self.p.telemetry_request(dict(key=self.key,mode="telemetry",confirm=True))
        await self.p.telemetry_task
        self.assertTrue(self.p.telemetry_job["ok"])
        self.assertEqual(self.p.telemetry_job["data"][0]["value"],18.5)
        self.mc.commands.send_login_sync.assert_not_awaited()
    async def test_wrong_login_prefix_blocks_request(self):
        self.mc.commands.send_login_sync.return_value=SimpleNamespace(type=EventType.LOGIN_SUCCESS,payload={"pubkey_prefix":"ff"*6})
        await self.p.telemetry_request(dict(key=self.key,mode="status",password="x",confirm=True))
        await self.p.telemetry_task
        self.assertFalse(self.p.telemetry_job["ok"])
        self.mc.commands.req_status_sync.assert_not_awaited()

    async def test_schedule_and_both_metrics(self):
        self.bot.diag.repeater(self.key,"Test RPT",2,from_radio=True)
        for minutes in (1,1441):
            with self.assertRaises(ValueError):await self.p.schedule_request(dict(key=self.key,enabled=True,minutes=minutes,mode="both"))
        await self.p.schedule_request(dict(key=self.key,enabled=True,minutes=5,mode="both"))
        from rpt_history import Schedule
        self.assertEqual(Schedule(self.bot.cfg.state_dir).data[self.key],{"minutes":5,"mode":"both"})
        task=asyncio.create_task(self.p.auto_telemetry(self.mc))
        try:
            for i in range(50):
                await asyncio.sleep(.01)
                if self.p.telemetry_task and self.p.telemetry_task.done():break
            self.assertTrue(self.p.telemetry_job["done"])
            self.assertTrue(self.p.telemetry_job["ok"])
            self.mc.commands.req_status_sync.assert_awaited_once()
            self.mc.commands.req_telemetry_sync.assert_awaited_once()
            self.mc.commands.send_login_sync.assert_not_awaited()
            result=await self.p.history_request(self.key)
            self.assertEqual({r["category"] for r in result["series"]},{"battery","temperature","voltage"})
            self.assertEqual(next(r for r in result["series"] if r["category"]=="battery")["points"][0][1],3.9)
            await self.p.schedule_request(dict(key=self.key,enabled=False))
            self.assertEqual(self.p.rpt_schedule.data,{})
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)

class HistoryTelemetry(unittest.TestCase):
    def test_retention_and_units(self):
        from rpt_history import TelemetryHistory
        import time
        with tempfile.TemporaryDirectory() as d:
            h=TelemetryHistory(d);key="ff"*32;now=time.time()
            rows=[{"name":"bat","value":4000},{"name":"temperature / 2","value":17.4},{"name":"voltage / 1","value":3.8}]
            with patch("rpt_history.time.time",return_value=now-86401):h.record(key,"RPT",rows)
            with patch("rpt_history.time.time",return_value=now-3600):h.record(key,"RPT",rows)
            with patch("rpt_history.time.time",return_value=now):
                result=h.query(key)
                self.assertEqual(len(result["series"]),3)
                for series in result["series"]:self.assertEqual(len(series["points"]),1)
                self.assertEqual(h.path.stat().st_mode & 0o777,0o600)
            with patch("rpt_history.time.time",return_value=now+86400):
                self.assertEqual(h.query(key)["series"],[])
