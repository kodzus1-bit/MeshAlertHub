import asyncio
import json
import http.cookiejar
import os
import socket
import ssl
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen,build_opener,HTTPCookieProcessor,HTTPSHandler
from urllib.error import HTTPError,URLError

from bot import Bot,Config,Alert,now
from setup_https import generate_certificates,validate_ips,update_env
from webauth import Auth

class CertificateTests(unittest.TestCase):
    def test_validate_ips(self):
        self.assertEqual(validate_ips(["10.0.0.17","10.0.0.17","127.0.0.1"]),["10.0.0.17","127.0.0.1"])
        for bad in [[],["8.8.8.8"],["hostname"],["::1"],["10.0.0.1\nDNS:example.org"]]:
            with self.assertRaises(ValueError):validate_ips(bad)
    def test_env_preserves_existing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"env"
            p.write_text("WEB_SETUP_CODE=secret\nWEB_TLS_ENABLED=0\nWEB_PORT=9090\n")
            update_env(p,True,root=Path(d))
            self.assertIn("WEB_TLS_ENABLED=1",p.read_text())
            self.assertIn("WEB_PORT=9090",p.read_text())
            self.assertIn("WEB_SETUP_CODE=secret",p.read_text())
            update_env(p,False,root=Path(d))
            self.assertIn("WEB_TLS_ENABLED=0",p.read_text())
            self.assertEqual(p.stat().st_mode&0o777,0o600)
    def test_secure_auth_cookie(self):
        with tempfile.TemporaryDirectory() as d:
            auth=Auth(Path(d)/"auth.json","x"*32,"127.0.0.0/8",secure=True)
            self.assertIn("; Secure",auth.issue())
            self.assertIn("; Secure",auth.logout(""))
            self.assertTrue(auth.host_allowed("127.0.0.1",443))
            self.assertFalse(auth.host_allowed("127.0.0.1",80))

class HttpsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)
        self.bot=Bot(Config(state_dir=self.path/"state",dry=False))
        self.p=self.bot.panel
    async def asyncTearDown(self):
        await self.p.close()
        self.bot.store.close()
        self.tmp.cleanup()
    def env(self,**kwargs):
        return {"WEB_ENABLED":"1","WEB_SETUP_CODE":"b"*32,"WEB_PORT":"0","WEB_BIND":"127.0.0.1","WEB_ALLOWED_NETWORKS":"127.0.0.0/8",
                "WEB_TLS_ENABLED":"0","WEB_PUBLIC_STATUS":"1",**kwargs}
    async def test_real_https_and_port_change(self):
        certdir=self.path/"tls"
        ca=await asyncio.to_thread(generate_certificates,certdir,["127.0.0.1"])
        self.assertEqual((certdir/"ca.key").stat().st_mode&0o777,0o600)
        self.assertEqual((certdir/"server.key").stat().st_mode&0o777,0o600)
        original_ca=ca.read_bytes()
        await asyncio.to_thread(generate_certificates,certdir,["127.0.0.1"])
        self.assertEqual(ca.read_bytes(),original_ca)
        with patch.dict(os.environ,self.env(WEB_TLS_ENABLED="1",WEB_TLS_CERT=str(certdir/"server.crt"),WEB_TLS_KEY=str(certdir/"server.key"))):
            self.p.start()
        self.assertTrue(self.p.enabled)
        self.assertEqual(self.p.tls_context.minimum_version,ssl.TLSVersion.TLSv1_2)
        url="https://127.0.0.1:"+str(self.p.server.server_port)
        context=ssl.create_default_context(cafile=str(ca))
        def req(path,headers=None,data=None,ctx=context,base=None):
            try:
                with urlopen(Request((base or url)+path,data=data,headers=headers or {}),context=ctx,timeout=5) as r:
                    return r.status,r.read(),r.headers
            except HTTPError as e:return e.code,e.read(),e.headers
        async def call(*args,**kwargs):return await asyncio.to_thread(req,*args,**kwargs)
        with self.assertRaises(URLError):await call("/",ctx=ssl.create_default_context())
        # TLS listener must not speak plaintext HTTP.
        with self.assertRaises((URLError,OSError)):await call("/",base=url.replace("https:","http:"))
        self.assertIn(b"public-radio",(await call("/"))[1])
        self.assertEqual((await call("/api/public-status"))[0],200)
        self.assertEqual((await call("/api/status"))[0],401)
        self.assertTrue(json.loads((await call("/api/auth"))[1])["https"])
        body=json.dumps({"code":"b"*32,"password":"mocne_haslo_testowe","confirm":"mocne_haslo_testowe"}).encode()
        h={"Content-Type":"application/json","X-Panel-Request":"1"}
        self.assertEqual((await call("/api/setup",dict(h,Origin=url.replace("https:","http:")),body))[0],403)
        status,_,headers=await call("/api/setup",dict(h,Origin=url),body)
        self.assertEqual(status,200)
        self.assertIn("; Secure",headers["Set-Cookie"])
        cookie=headers["Set-Cookie"].split(";")[0]
        auth={"Cookie":cookie}
        self.assertIn(b"radio-details",(await call("/",auth))[1])
        self.assertEqual((await call("/api/status",auth))[0],200)
        self.assertIn(b"public-radio",(await call("/status",auth))[1])
        self.assertEqual((await call("/api/preferences"))[0],401)
        admin_body=json.dumps({"admin_action":"status"}).encode()
        self.assertEqual((await call("/api/telemetry",h,admin_body))[0],401)
        code,raw,_=await call("/api/telemetry",dict(h,**auth,Origin=url),admin_body)
        self.assertEqual(code,200)
        self.assertIsNone(json.loads(raw)["session"])
        self.assertEqual((await call("/api/telemetry",dict(h,**auth,Origin="https://evil.example"),admin_body))[0],403)
        self.assertIn(b"rpt-admin-card",(await call("/telemetria",auth))[1])

        # Persist only the actual HTTP cookies, then recreate the client as after
        # closing/reopening a browser. No password or OTP is used on return.
        def close_and_reopen():
            jar=http.cookiejar.MozillaCookieJar(str(self.path/"browser-cookies.txt"))
            opener=build_opener(HTTPSHandler(context=context),HTTPCookieProcessor(jar))
            body=json.dumps({"password":"mocne_haslo_testowe","stay_signed_in":True}).encode()
            with opener.open(Request(url+"/api/login",data=body,headers=dict(h,Origin=url)),timeout=5) as response:
                self.assertEqual(response.status,200)
            self.assertTrue(any(c.secure and not c.discard and c.expires for c in jar))
            jar.save()
            del opener,jar
            reopened=http.cookiejar.MozillaCookieJar(str(self.path/"browser-cookies.txt"))
            reopened.load()
            client=build_opener(HTTPSHandler(context=context),HTTPCookieProcessor(reopened))
            with client.open(url+"/api/auth",timeout=5) as response:
                self.assertTrue(json.load(response)["authenticated"])
            with client.open(url+"/",timeout=5) as response:
                self.assertIn(b"radio-details",response.read())
            with client.open(Request(url+"/api/logout",data=b"{}",headers=dict(h,Origin=url)),timeout=5) as response:
                self.assertEqual(response.status,200)
            with client.open(url+"/api/auth",timeout=5) as response:
                self.assertFalse(json.load(response)["authenticated"])
        await asyncio.to_thread(close_and_reopen)

        # Port switch keeps the TLS context; no HTTP downgrade.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        status,_,_=await call("/api/web-port",dict(h,**auth,Origin=url),json.dumps({"port":port,"confirm":True}).encode())
        self.assertEqual(status,200)
        await asyncio.to_thread(self.p.port_switch.join,4)
        self.assertEqual(self.p.server.server_port,port)
        new="https://127.0.0.1:"+str(port)
        self.assertEqual((await call("/api/status",auth,base=new))[0],200)
        status,_,headers=await call("/api/logout",dict(h,**auth,Origin=new),b"{}",base=new)
        self.assertEqual(status,200)
        self.assertIn("; Secure",headers["Set-Cookie"])
        self.assertEqual((await call("/api/status",auth,base=new))[0],401)
    async def test_invalid_cert_fails_closed(self):
        with patch.dict(os.environ,self.env(WEB_TLS_ENABLED="1",WEB_TLS_CERT=str(self.path/"missing"),WEB_TLS_KEY=str(self.path/"missing-key"))):
            self.p.start()
        self.assertFalse(self.p.enabled);self.assertIsNone(self.p.server)
    async def test_opt_out(self):
        with patch.dict(os.environ,self.env(WEB_PUBLIC_STATUS="0")):self.p.start()
        url="http://127.0.0.1:"+str(self.p.server.server_port)
        def request(path):
            try:
                with urlopen(url+path,timeout=3) as r:return r.status,r.read()
            except HTTPError as e:return e.code,e.read()
        status,body=await asyncio.to_thread(request,"/")
        self.assertIn(b"auth-form",body)
        self.assertEqual((await asyncio.to_thread(request,"/api/public-status"))[0],404)
    async def test_public_allowlist_and_counts(self):
        b=self.bot;self.p.info={"name":"sekret","radio_freq":869.618}
        self.p.stats={"core":{"battery_mv":3900,"secret":"nie pokazuj"}}
        self.p.temps=[{"celsius":22.5}]
        self.p.mc=object();b.diag.connected=True
        t=now()
        b.snap["IMGW-M"]=[Alert("IMGW-M","Lublin","prywatny tekst",t,t+timedelta(hours=1),"prywatny detal")]
        b.updated["IMGW-M"]=t
        b.snap["RSO"]=[];b.updated["RSO"]=t-timedelta(days=1)
        s=await self.p.public_snapshot()
        self.assertEqual(s["temperature"],22.5)
        self.assertEqual(s["battery_v"],3.9)
        self.assertEqual(s["sources"][0]["count"],1)
        self.assertIsNone(s["sources"][2]["count"])
        text=json.dumps(s)
        self.assertNotIn("sekret",text);self.assertNotIn("prywatny",text)
        self.assertNotIn("869.618",text);self.assertNotIn("channel",text)
        b.failed_sources.add("IMGW-M")
        self.assertIsNone((await self.p.public_snapshot())["sources"][0]["count"])
