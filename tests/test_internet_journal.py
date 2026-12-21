import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError

from bot import Bot,Config
from setup_internet import validate_ip,render_site,render_limits,ADMIN_PATHS,PUBLIC_FILES
from journal_reader import COMMAND,parse_entries,read_snapshot,atomic_json
from internet_public import filtered

class GatewayTests(unittest.TestCase):
    def test_configs(self):
        for bad in ("10.0.0.17","100.64.0.1","127.0.0.1","8.8.8.8;","224.0.0.1"):
            with self.assertRaises(ValueError):validate_ip(bad)
        ip="8.8.8.8";token="a"*64
        conf=render_site(ip,8080,True,token,True)
        self.assertIn("ssl_verify_client optional;",conf)
        self.assertIn("ssl_protocols TLSv1.2 TLSv1.3;",conf)
        self.assertIn("ssl_session_tickets off;",conf)
        for path in ADMIN_PATHS:
            fragment=conf.split("location = "+path+" {",1)[1]
            self.assertTrue(fragment.lstrip().startswith("if ($alertbot_client = 0) { return 403; }"),path)
        self.assertNotIn("/api/setup",ADMIN_PATHS)
        self.assertIn("location = /api/public-status {",conf)
        self.assertIn("alias /run/mesh-alert-hub-public/status.json",conf)
        self.assertIn("proxy_pass https://127.0.0.1:8080",conf)
        self.assertEqual(conf.count("proxy_pass "),len(ADMIN_PATHS))
        self.assertIn('default 0;',render_limits({"pc":"b"*40}))
        self.assertIn('"SUCCESS:'+"b"*40+'" 1;',render_limits({"pc":"b"*40}))
        self.assertNotIn("proxy_pass",render_site(ip,8080,False,token,False))
        self.assertNotIn("listen 443",render_site(ip,8080,False,token,False))
    def test_public_projection(self):
        result=filtered({"radio":"online","uptime":20,"updated_at":time.time(),"secret":"xxx","appearance":{"theme":"navy","accent":"blue","style":"technical","secret":"xxx"},"sources":[{"label":"IMGW meteorologiczne","state":"ok","count":1,"url":"secret"},{"label":"custom secret","state":"ok","count":2}]})
        self.assertNotIn("secret",json.dumps(result))
        self.assertEqual(len(result["sources"]),1)
        self.assertEqual(result["appearance"],{"theme":"navy","accent":"blue","style":"technical"})
    def test_log_snapshot(self):
        self.assertIn("--unit=mesh-alert-hub.service",COMMAND)
        self.assertIn("--lines=250",COMMAND)
        entries=parse_entries(b'{"__REALTIME_TIMESTAMP":"1234567890","PRIORITY":"4","MESSAGE":"<script>test</script>"}\ninvalid\n')
        self.assertEqual(entries[0]["priority"],4)
        self.assertEqual(entries[0]["message"],"<script>test</script>")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"entries.json"
            atomic_json(p,{"updated_at":time.time(),"available":True,"entries":entries},0o640)
            self.assertTrue(read_snapshot(p)["available"])
            atomic_json(p,{"updated_at":time.time()-50,"available":True,"entries":entries},0o640)
            self.assertFalse(read_snapshot(p)["available"])

class GatewayHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.bot=Bot(Config(state_dir=Path(self.temp.name),dry=False));self.p=self.bot.panel
        self.ip="8.8.8.8";self.token="a"*64
        with patch.dict(os.environ,{"WEB_ENABLED":"1","WEB_SETUP_CODE":"b"*32,"WEB_BIND":"127.0.0.1","WEB_PORT":"0","WEB_ALLOWED_NETWORKS":"127.0.0.0/8","WEB_TLS_ENABLED":"0","WEB_GATEWAY_ENABLED":"1","WEB_GATEWAY_IP":self.ip,"WEB_GATEWAY_TOKEN":self.token}):self.p.start()
        self.url="http://127.0.0.1:"+str(self.p.server.server_port)
    async def asyncTearDown(self):
        await self.p.close();self.bot.store.close();self.temp.cleanup()
    async def call(self,path,headers=None,data=None):
        def req():
            try:
                with urlopen(Request(self.url+path,data=None if data is None else json.dumps(data).encode(),headers=headers or {}),timeout=5) as r:
                    return r.status,r.read(),r.headers
            except HTTPError as e:return e.code,e.read(),e.headers
        return await asyncio.to_thread(req)
    async def test_gateway_requires_local_secret_and_auth(self):
        h={"Host":self.ip,"X-Alertbot-Gateway":self.token,"X-Panel-Request":"1","Content-Type":"application/json","Origin":"https://"+self.ip}
        local={"X-Panel-Request":"1","Content-Type":"application/json"}
        self.assertEqual((await self.call("/api/auth",{"Host":self.ip}))[0],403)
        self.assertEqual((await self.call("/api/auth",dict(h,**{"X-Alertbot-Gateway":"fake"})))[0],403)
        self.assertTrue(json.loads((await self.call("/api/auth",h))[1])["https"])
        self.assertEqual((await self.call("/api/journal",h))[0],401)
        p={"code":"b"*32,"password":"mocne_haslo_testowe","confirm":"mocne_haslo_testowe"}
        self.assertEqual((await self.call("/api/setup",h,p))[0],403)
        self.assertEqual((await self.call("/api/setup",local,p))[0],200)
        self.assertEqual((await self.call("/api/login",dict(h,Origin="http://"+self.ip),{"password":p["password"]}))[0],403)
        status,_,headers=await self.call("/api/login",h,{"password":p["password"]})
        self.assertEqual(status,200);self.assertIn("; Secure",headers["Set-Cookie"])
        cookie=headers["Set-Cookie"].split(";")[0]
        self.assertIn(b"radio-details",(await self.call("/admin",dict(h,Cookie=cookie)))[1])
        self.assertEqual((await self.call("/api/web-port",dict(h,Cookie=cookie),{"port":8090,"confirm":True}))[0],400)
        with patch("webpanel.read_snapshot",return_value={"available":True,"entries":[{"message":"test"}],"updated_at":time.time()}):
            self.assertEqual(json.loads((await self.call("/api/journal",dict(h,Cookie=cookie)))[1])["entries"][0]["message"],"test")
        self.assertEqual((await self.call("/api/journal",h))[0],401)
