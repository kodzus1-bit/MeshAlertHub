import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from bot import Bot,Config
from meshcore import EventType
from webpanel import Panel,validate_change,temperatures,serialize_commands

def event(kind,payload=None):
    return SimpleNamespace(type=kind,payload=payload or {})

class Validation(unittest.TestCase):
    def test_radio_valid_known_profile(self):
        spec=validate_change(dict(kind="radio",confirm=True,freq=869.618,bw=62.5,sf=8,cr=5),{})
        self.assertEqual(spec[1],(869.618,62.5,8,5))
    def test_invalid_radio(self):
        for params in ({"freq":868},{"freq":869.618,"bw":125},{"freq":float("nan")},{"sf":True},{"sf":13},{"cr":4},{"freq":869.6182},{"bw":500}):
            with self.subTest(params=params),self.assertRaises(ValueError):
                validate_change(dict(dict(kind="radio",confirm=True,freq=869.618,bw=62.5,sf=8,cr=5),**params),{})
    def test_power_and_name(self):
        self.assertEqual(validate_change(dict(kind="power",confirm=True,power=20),{"max_tx_power":22})[1],(20,))
        for data in (dict(kind="power",confirm=True,power=23),dict(kind="power",confirm=True,power=True),dict(kind="power",confirm=False,power=10),dict(kind="name",confirm=True,name="x"*32),dict(kind="name",confirm=True,name="a\nb"),dict(kind="name",confirm=True,name="")):
            with self.assertRaises(ValueError):validate_change(data,{"max_tx_power":22})
    def test_path_hash_validates_bytes_and_capability(self):
        for size in (1,2,3):
            self.assertEqual(validate_change({"kind":"path_hash","confirm":True,"bytes":size},{"path_hash_mode":0}),
                             ("path_hash",(size-1,),{"path_hash_mode":size-1}))
        for invalid in (False,True,0,4,"2",2.0,None):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                validate_change({"kind":"path_hash","confirm":True,"bytes":invalid},{"path_hash_mode":0})
        for mode in (None,False,3,"0"):
            with self.subTest(mode=mode),self.assertRaises(ValueError):
                validate_change({"kind":"path_hash","confirm":True,"bytes":2},{"path_hash_mode":mode})
        with self.assertRaises(ValueError):
            validate_change({"kind":"path_hash","confirm":False,"bytes":2},{"path_hash_mode":0})
    def test_temperature_own_radio_only(self):
        p={"pubkey_pre":"abcdef123456","lpp":[{"type":"temperature","channel":2,"value":22.3},{"type":"voltage","channel":1,"value":3.3}]}
        self.assertEqual(temperatures(p,"abcdef123456"+"00"*26),[{"channel":2,"celsius":22.3}])
        self.assertEqual(temperatures(p,"000000000000"+"00"*26),[])
        self.assertEqual(temperatures({"lpp":p["lpp"]},"abcdef123456"),[])
    def test_real_library_contract(self):
        from meshcore.commands import CommandHandler
        for n in ("get_stats_core","get_stats_radio","get_stats_packets","get_bat","send_device_query","get_self_telemetry","set_radio","set_tx_power","set_name","send_appstart","set_path_hash_mode","send"):
            self.assertTrue(callable(getattr(CommandHandler,n)))

class PanelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.d=tempfile.TemporaryDirectory()
        self.bot=Bot(Config(state_dir=Path(self.d.name),dry=False))
        self.panel=self.bot.panel
        self.mc=SimpleNamespace(is_connected=True,self_info={"name":"Test","public_key":"abcdef123456"+"00"*26,"max_tx_power":22,"tx_power":10},
               commands=SimpleNamespace(set_name=AsyncMock(return_value=event(EventType.OK)),set_tx_power=AsyncMock(return_value=event(EventType.OK)),set_radio=AsyncMock(return_value=event(EventType.OK)),send_appstart=AsyncMock(return_value=event(EventType.SELF_INFO,{"name":"Test","max_tx_power":22,"tx_power":15}))))
        self.panel.attach(self.mc,"/dev/ttyACM0")
        self.bot.diag.connected=True
    async def asyncTearDown(self):
        await self.panel.close()
        self.bot.store.close()
        self.d.cleanup()
    async def test_change_with_readback(self):
        r=await self.panel.request_change({"kind":"power","confirm":True,"power":15})
        self.assertEqual(r["state"],"oczekuje")
        with self.assertRaises(ValueError):await self.panel.request_change({"kind":"power","confirm":True,"power":15})
        await self.panel.change(self.mc)
        self.mc.commands.set_tx_power.assert_awaited_once_with(15)
        self.assertEqual(self.panel.job["state"],"potwierdzono odczytem")
        self.assertEqual(self.panel.info["tx_power"],15)
    def path_radio(self,before,after,ok=EventType.OK):
        self.panel.stats["device"]={"path_hash_mode":0}
        self.mc.commands.send_device_query=AsyncMock(side_effect=[before,after])
        self.mc.commands.set_path_hash_mode=AsyncMock(return_value=event(ok))
    async def test_path_hash_change_verified(self):
        self.path_radio(event(EventType.DEVICE_INFO,{"path_hash_mode":0,"ble_pin":123456}),
                        event(EventType.DEVICE_INFO,{"path_hash_mode":2,"ble_pin":123456}))
        await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":3})
        await self.panel.change(self.mc)
        self.mc.commands.set_path_hash_mode.assert_awaited_once_with(2)
        self.assertEqual(self.mc.commands.send_device_query.await_count,2)
        self.assertTrue(self.panel.job["ok"])
        self.assertEqual(self.panel.stats["device"]["path_hash_mode"],2)
        self.assertNotIn("ble_pin",self.panel.stats["device"])
        self.mc.commands.send_appstart.assert_not_awaited()
    async def test_path_hash_no_write_if_current_matches(self):
        self.path_radio(event(EventType.DEVICE_INFO,{"path_hash_mode":1}),None)
        await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":2})
        await self.panel.change(self.mc)
        self.mc.commands.set_path_hash_mode.assert_not_awaited()
        self.assertTrue(self.panel.job["ok"])
    async def test_path_hash_old_firmware_live_read_blocks(self):
        self.path_radio(event(EventType.DEVICE_INFO,{"fw ver":9}),None)
        await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":2})
        await self.panel.change(self.mc)
        self.mc.commands.set_path_hash_mode.assert_not_awaited()
        self.assertFalse(self.panel.job["ok"])
        self.assertIsNone(self.panel.stats["device"]["path_hash_mode"])
    async def test_path_hash_rejects_mismatch_and_missing_readback(self):
        for after in (event(EventType.DEVICE_INFO,{"path_hash_mode":0}),event(EventType.ERROR)):
            self.path_radio(event(EventType.DEVICE_INFO,{"path_hash_mode":0}),after)
            await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":2})
            await self.panel.change(self.mc)
            self.mc.commands.set_path_hash_mode.assert_awaited_once_with(1)
            self.assertFalse(self.panel.job["ok"])
    async def test_path_hash_error_ack_not_success(self):
        self.path_radio(event(EventType.DEVICE_INFO,{"path_hash_mode":0}),
                        event(EventType.DEVICE_INFO,{"path_hash_mode":1}),EventType.ERROR)
        await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":2})
        await self.panel.change(self.mc)
        self.assertFalse(self.panel.job["ok"])
        self.assertEqual(self.panel.stats["device"]["path_hash_mode"],1)
    async def test_path_hash_unknown_and_active_rpt_block(self):
        with self.assertRaises(ValueError):
            await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":2})
        self.panel.stats["device"]={"path_hash_mode":0}
        self.panel.telemetry_task=asyncio.create_task(asyncio.sleep(100))
        try:
            with self.assertRaises(ValueError):
                await self.panel.request_change({"kind":"path_hash","confirm":True,"bytes":2})
        finally:
            self.panel.telemetry_task.cancel()
            await asyncio.gather(self.panel.telemetry_task,return_exceptions=True)
    async def test_mismatch_and_error(self):
        await self.panel.request_change({"kind":"power","confirm":True,"power":10})
        await self.panel.change(self.mc)
        self.assertTrue(self.panel.job["state"].startswith("niepotwierdzona"))
        self.assertEqual(self.panel.info["tx_power"],15)
    async def test_detach_drops_pending(self):
        await self.panel.request_change({"kind":"power","confirm":True,"power":15})
        self.panel.detach()
        await self.panel.change(self.mc)
        self.mc.commands.set_tx_power.assert_not_awaited()
        self.assertFalse((await self.panel.snapshot())["connected"])
        with self.assertRaises(ValueError):await self.panel.request_change({"kind":"power","confirm":True,"power":15})
    async def test_dry_mode_blocks_changes(self):
        self.bot.cfg.dry=True
        with self.assertRaises(ValueError): await self.panel.request_change({"kind":"power","confirm":True,"power":15})
    async def test_stats_and_no_private_fields(self):
        for name,kind,p in [
          ("get_stats_core",EventType.STATS_CORE,{"uptime_secs":100,"battery_mv":3900}),
          ("get_stats_radio",EventType.STATS_RADIO,{"last_rssi":-82,"last_snr":7.5}),
          ("get_stats_packets",EventType.STATS_PACKETS,{"recv":13}),
          ("get_bat",EventType.BATTERY,{"level":3900}),
          ("send_device_query",EventType.DEVICE_INFO,{"model":"XIAO","ble_pin":123456,"path_hash_mode":1}),
          ("get_self_telemetry",EventType.TELEMETRY_RESPONSE,{"pubkey_pre":"abcdef123456","lpp":[{"channel":1,"type":"temperature","value":20.5}]})]:
            setattr(self.mc.commands,name,AsyncMock(return_value=event(kind,p)))
        await self.panel.collect(self.mc)
        s=await self.panel.snapshot()
        self.assertEqual(s["stats"]["core"]["uptime_secs"],100)
        self.assertEqual(s["stats"]["device"]["path_hash_mode"],1)
        self.assertEqual(s["temperatures"][0]["celsius"],20.5)
        self.assertNotIn("ble_pin",json.dumps(s))
        self.assertNotIn("public_key",json.dumps(s))
        self.mc.commands.get_stats_core.return_value=event(EventType.ERROR)
        await self.panel.collect(self.mc)
        self.assertIsNone(self.panel.stats["core"])
    async def test_serialized_commands(self):
        active=0
        async def send():
            nonlocal active
            active+=1
            self.assertEqual(active,1)
            await asyncio.sleep(.01)
            active-=1
        self.mc.commands.send=send
        serialize_commands(self.mc)
        await asyncio.gather(*(self.mc.commands.send() for _ in range(5)))
    async def test_http_auth_csrf_and_change(self):
        code="a"*32
        password="mocne_haslo_testowe"
        with patch.dict("os.environ",{"WEB_ENABLED":"1","WEB_SETUP_CODE":code,"WEB_PORT":"0","WEB_BIND":"127.0.0.1","WEB_ALLOWED_NETWORKS":"127.0.0.0/8"}):
            self.panel.start()
        self.assertTrue(self.panel.enabled)
        url="http://127.0.0.1:"+str(self.panel.server.server_port)
        def req(path,headers=None,data=None):
            try:
                with urlopen(Request(url+path,data=data,headers=headers or {}),timeout=4) as r:
                    return r.status,r.read(),r.headers
            except HTTPError as e:return e.code,e.read(),e.headers
        async def call(*args):return await asyncio.to_thread(req,*args)
        h={"Content-Type":"application/json","X-Panel-Request":"1"}
        async def post(path,data,headers=h):return await call(path,headers,json.dumps(data).encode())
        self.assertEqual((await call("/api/status"))[0],401)
        self.assertIn(b"public-radio",(await call("/"))[1])
        self.assertIn(b'href="/login"',(await call("/"))[1])
        self.assertNotIn(b"auth-form",(await call("/"))[1])
        self.assertIn(b"auth-form",(await call("/login"))[1])
        self.assertIn(b"auth-form",(await call("/telemetria"))[1])
        self.assertNotIn(b"rpt-form",(await call("/telemetria"))[1])
        self.assertEqual((await call("/assets/panel.js"))[0],401)
        self.assertEqual((await call("/assets/prefs.js"))[0],401)
        self.assertEqual((await call("/assets/public.js"))[0],200)
        public=json.loads((await call("/api/public-status"))[1])
        self.assertEqual(set(public),{"radio","uptime","temperature","battery_v","sources","updated_at","appearance"})
        self.assertEqual(len(public["sources"]),4)
        for source in public["sources"]:self.assertEqual(set(source),{"label","state","count"})
        self.assertNotIn("abcdef123456",json.dumps(public))
        self.assertEqual((await call("/api/public-status",{"Host":"evil.example"}))[0],403)
        self.assertEqual((await call("/api/auth"))[0],200)
        self.assertEqual((await post("/api/setup",dict(code="wrong",password=password,confirm=password)))[0],400)
        self.assertEqual((await post("/api/setup",dict(code=code,password=password,confirm=password),dict(h,Origin="http://evil.example")))[0],403)
        status,body,headers=await post("/api/setup",dict(code=code,password=password,confirm=password))
        self.assertEqual(status,200)
        cookie=headers["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly",headers["Set-Cookie"])
        self.assertNotIn("; Secure",headers["Set-Cookie"])
        self.assertIn("SameSite=Strict",headers["Set-Cookie"])
        self.assertEqual((await post("/api/setup",dict(code=code,password=password,confirm=password)))[0],400)
        auth={"Cookie":cookie}
        self.assertEqual((await call("/api/status",auth))[0],200)
        self.assertEqual((await post("/api/telemetry",{"admin_action":"status"},dict(h,**auth)))[0],403)
        toggle={"kind":"toggle","id":"IMGW-M","enabled":False}
        self.assertEqual((await post("/api/alert-sources",toggle))[0],401)
        self.assertEqual((await post("/api/alert-sources",toggle,dict(h,**auth,Origin="http://evil.example")))[0],403)
        self.assertEqual((await post("/api/alert-sources",toggle,dict(h,**auth)))[0],200)
        self.assertFalse(next(x for x in json.loads((await call("/api/status",auth))[1])["sources"] if x["id"]=="IMGW-M")["enabled"])
        self.assertEqual((await post("/api/alert-sources",{"kind":"add","name":"Moje","url":"https://127.0.0.1","format":"json"},dict(h,**auth)))[0],400)
        self.assertEqual((await call("/api/preferences"))[0],401)
        self.assertEqual((await call("/api/preferences",auth))[0],200)
        appearance={"theme":"violet","accent":"rose","style":"modern"}
        self.assertEqual((await post("/api/preferences",appearance))[0],401)
        self.assertEqual((await post("/api/preferences",{"style":"<script>"},dict(h,**auth)))[0],400)
        self.assertEqual((await post("/api/preferences",appearance,dict(h,**auth)))[0],200)
        for endpoint in ("/api/auth","/api/public-status"):
            self.assertEqual(json.loads((await call(endpoint))[1])["appearance"],appearance)
        self.assertEqual((await post("/api/preferences",{"idle_minutes":0},dict(h,**auth)))[0],400)
        self.assertEqual((await post("/api/preferences",{"idle_minutes":15},dict(h,**auth)))[0],200)
        self.assertEqual(json.loads((await call("/api/preferences",auth))[1])["idle_minutes"],15)
        self.assertEqual((await post("/api/activity",{},dict(h,**auth)))[0],200)
        self.assertEqual((await call("/api/rpt-history?key="+"ab"*32,auth))[0],200)
        self.assertEqual((await call("/api/rpt-history?key="+"ab"*32))[0],401)
        self.assertEqual((await post("/api/rpt-schedule",{"key":"ab"*32,"enabled":False}))[0],401)
        self.assertEqual((await call("/odtwarzacz",auth))[0],200)
        self.assertEqual((await call("/mapa",auth))[0],200)
        self.assertEqual((await call("/telemetria",auth))[0],200)
        # Match every menu entry against an authenticated direct HTTP GET.
        from html.parser import HTMLParser
        class Menu(HTMLParser):
            def __init__(self):super().__init__();self.routes=[]
            def handle_starttag(self,tag,attrs):
                a=dict(attrs)
                if "data-page" in a:
                    assert a.get("href")==a["data-page"]
                    self.routes.append(a["data-page"])
        menu=Menu()
        menu.feed((await call("/",auth))[1].decode())
        self.assertEqual(len(menu.routes),13)
        for route in menu.routes:
            status,body,_=await call(route,auth)
            self.assertEqual(status,200,route)
            self.assertIn(f'data-view="{route}"'.encode(),body)
        self.assertEqual((await call("/assets/panel.js?v=2.19",auth))[0],200)
        self.assertEqual((await call("/assets/prefs.js?v=2.19",auth))[0],200)

        self.assertEqual((await call("/assets/clock.js"))[0],200)
        self.assertEqual((await call("/assets/prefs.js",auth))[0],200)

        self.assertIn(b"radio-details",(await call("/",auth))[1])
        self.assertIn(b"public-radio",(await call("/status",auth))[1])
        self.assertIn(b"radio-details",(await call("/login",auth))[1])
        self.assertEqual((await call("/assets/panel.js",auth))[0],200)
        self.assertEqual((await call("/../bot.py",auth))[0],404)
        self.assertEqual((await call("/api/status",dict(auth,Host="evil.example")))[0],403)
        self.assertEqual((await post("/api/message",dict(index=1,text="próba",confirm=True)))[0],401)
        self.assertEqual((await post("/api/message",dict(index=1,text="próba",confirm=True),dict(h,**auth)))[0],202)
        edit=dict(kind="edit",index=1,name=self.bot.routes[0].name,policy="manual",commands=True,command_keys=["!pogoda","!test"],confirm=True)
        self.assertEqual((await post("/api/channel",edit))[0],401)
        self.assertEqual((await post("/api/channel",edit,dict(h,**auth,Origin="http://evil.example")))[0],403)
        status,body,_=await post("/api/channel",edit,dict(h,**auth))
        self.assertEqual(status,202)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(set(self.bot.routes[0].command_keys),{"!pogoda","!test"})
        self.assertEqual((await post("/api/channel",dict(kind="remove",index=1,confirm=True)))[0],401)
        self.assertEqual((await post("/api/channel",dict(kind="remove",index=1,confirm=True),dict(h,**auth,Origin="http://evil.example")))[0],403)
        self.assertEqual((await post("/api/channel",dict(kind="remove",index=1,confirm=True),dict(h,**auth)))[0],202)
        self.assertFalse(self.bot.routes)
        self.assertEqual((await post("/api/usb",dict(kind="scan")))[0],401)
        self.assertEqual((await post("/api/usb",dict(kind="scan"),dict(h,**auth)))[0],202)
        self.assertEqual((await post("/api/usb",dict(kind="reconnect",confirm=False),dict(h,**auth)))[0],400)
        self.assertEqual((await call("/api/messages"))[0],401)
        self.assertEqual((await post("/api/messages/clear",dict(confirm=True)))[0],401)
        self.assertEqual((await call("/wiadomosci",auth))[0],200)
        self.assertIn(b"message-list",(await call("/wiadomosci",auth))[1])
        self.assertEqual((await call("/api/messages?direction=wrong",auth))[0],400)
        self.assertEqual((await call("/api/messages",auth))[0],200)
        self.assertEqual((await call("/historia",auth))[0],200)
        self.bot.messages.rx(self.bot.cfg.base_routes()[0],{"text":"Ola: historia"})
        status,body,_=await call("/api/messages?unread=1",auth)
        items=json.loads(body)["items"]
        self.assertEqual(len(items),1)
        data={"ids":[items[0]["id"]]}
        self.assertEqual((await post("/api/messages/read",data))[0],401)
        self.assertEqual((await post("/api/messages/read",data,dict(h,**auth,Origin="http://evil.example")))[0],403)
        self.assertEqual((await post("/api/messages/read",data,dict(h,**auth)))[0],200)
        self.assertEqual(json.loads((await call("/api/messages?unread=1",auth))[1])["items"],[])
        self.assertEqual(len(json.loads((await call("/api/messages",auth))[1])["items"]),1)

        self.assertEqual((await post("/api/messages/clear",dict(confirm=True),dict(h,**auth,Origin="http://evil.example")))[0],403)
        self.assertEqual((await post("/api/messages/clear",dict(confirm=True),dict(h,**auth)))[0],200)
        path_data={"kind":"path_hash","confirm":True,"bytes":2}
        self.assertEqual((await post("/api/change",path_data,h))[0],401)
        self.assertEqual((await post("/api/change",path_data,dict(h,**auth,Origin="http://evil.example")))[0],403)
        self.assertEqual((await post("/api/change",path_data,dict(h,**auth)))[0],400)
        data=dict(kind="power",confirm=True,power=15)
        self.assertEqual((await post("/api/change",data,dict(auth,**{"Content-Type":"application/json"})))[0],403)
        self.assertEqual((await post("/api/change",data,dict(h,**auth,Origin="http://evil.example")))[0],403)
        self.assertEqual((await post("/api/change",data,dict(h,**auth)))[0],202)
        self.assertEqual(self.panel.job["state"],"oczekuje")
        self.assertEqual((await post("/api/logout",{},dict(h,**auth)))[0],200)
        self.assertEqual((await call("/api/status",auth))[0],401)
        status,body,headers=await post("/api/login",{"password":password})
        self.assertEqual(status,200)
        auth={"Cookie":headers["Set-Cookie"].split(";")[0]}
        status,body,headers=await post("/api/password",dict(old=password,password="nowe_bardzo_mocne",confirm="nowe_bardzo_mocne"),dict(h,**auth))
        self.assertEqual(status,200)
        self.assertEqual((await call("/api/status",auth))[0],401)
        self.assertEqual((await call("/api/status",{"Cookie":headers["Set-Cookie"].split(";")[0]}))[0],200)
