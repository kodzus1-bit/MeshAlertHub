"""Simulated Android HTTP clients, NOT an Android emulator or real browser.
Run with server dependencies and PYTHONPATH pointing to Universal v2.27.5.
Uses real TLS to a temporary bot, both its LAN auth and its loopback MFA
gateway interface. No requests to the production server.
"""
import asyncio
import http.cookiejar
import json
import os
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import build_opener, HTTPCookieProcessor, HTTPSHandler, Request
from urllib.error import HTTPError

from bot import Bot, Config
from gateway_security import Security, otp, digest
from setup_https import generate_certificates

PASSWORD="testowe bezpieczne haslo"
SEED="JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
PUBLIC_IP="8.8.8.8"
UA_CHROME="Mozilla/5.0 (Linux; Android 15; SM-S721B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Mobile Safari/537.36"
UA_WEBVIEW="Mozilla/5.0 (Linux; Android 15; SM-S721B Build/AP3A.240905.015; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/141.0.0.0 Mobile Safari/537.36"

class MobileSessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.p=Path(self.temp.name)
        self.bot=Bot(Config(state_dir=self.p/"state",dry=False))
        self.panel=self.bot.panel
        certdir=self.p/"tls"
        ca=await asyncio.to_thread(generate_certificates,certdir,["127.0.0.1"])
        env={"WEB_ENABLED":"1","WEB_SETUP_CODE":"b"*32,"WEB_BIND":"127.0.0.1","WEB_PORT":"0","WEB_ALLOWED_NETWORKS":"127.0.0.0/8",
            "WEB_TLS_ENABLED":"1","WEB_TLS_CERT":str(certdir/"server.crt"),"WEB_TLS_KEY":str(certdir/"server.key"),
            "WEB_GATEWAY_ENABLED":"1","WEB_GATEWAY_IP":PUBLIC_IP,"WEB_GATEWAY_TOKEN":"a"*64,"WEB_GATEWAY_2FA":"0","WEB_PUBLIC_STATUS":"1"}
        with patch.dict(os.environ,env): self.panel.start()
        self.assertTrue(self.panel.enabled)
        mfa=self.p/"mfa.json";mfa.write_text(json.dumps({"secret":SEED,"recovery":[digest("ABCDEFGHIJKLMNOPQRSTUVWXYZ")],"initial_step":-1}))
        self.panel.gateway_security=Security(self.p/"security.sqlite",mfa,self.p)
        self.url="https://127.0.0.1:"+str(self.panel.server.server_port)
        self.context=ssl.create_default_context(cafile=str(ca))
        await asyncio.to_thread(self.setup_password)

    async def asyncTearDown(self):
        await self.panel.close()
        self.bot.store.close()
        self.temp.cleanup()

    def request(self,client,path,ua,gateway=False,data=None):
        headers={"User-Agent":ua}
        origin=self.url
        if gateway:
            origin="https://"+PUBLIC_IP
            headers.update({"Host":PUBLIC_IP,"X-Alertbot-Gateway":"a"*64,"X-Alertbot-MFA":"1","X-Alertbot-IP":"8.8.4.4"})
        if data is not None:
            headers.update({"X-Panel-Request":"1","Content-Type":"application/json","Origin":origin})
        req=Request(self.url+path,headers=headers,data=None if data is None else json.dumps(data).encode())
        try:
            with client.open(req,timeout=5) as r: return r.status,r.read(),r.headers
        except HTTPError as e:return e.code,e.read(),e.headers

    def opener(self,jar=None):
        return build_opener(HTTPSHandler(context=self.context),HTTPCookieProcessor(jar if jar is not None else http.cookiejar.CookieJar()))

    def setup_password(self):
        status,_,_=self.request(self.opener(),"/api/setup",UA_CHROME,data={"code":"b"*32,"password":PASSWORD,"confirm":PASSWORD})
        self.assertEqual(status,200)

    def simulate(self,ua,gateway):
        # Distinct cookie jar per browser and app; discard client object entirely.
        path=self.p/"cookies.txt"
        jar=http.cookiejar.MozillaCookieJar(str(path))
        client=self.opener(jar)
        status,raw,_=self.request(client,"/api/auth",ua,gateway)
        self.assertEqual(status,200);self.assertFalse(json.loads(raw)["authenticated"])
        self.assertEqual(self.request(client,"/api/status",ua,gateway)[0],401)
        body={"password":PASSWORD,"stay_signed_in":True}
        if gateway:
            # Stay-signed-in alone cannot bypass MFA.
            self.assertEqual(self.request(client,"/api/login",ua,gateway,body)[0],401)
            body["otp"]=otp(SEED,int(time.time()//30))
            body["remember"]=False
        status,_,headers=self.request(client,"/api/login",ua,gateway,body)
        self.assertEqual(status,200)
        self.assertIn("Max-Age=86400",headers["Set-Cookie"])
        self.assertIn("HttpOnly",headers["Set-Cookie"])
        self.assertIn("Secure",headers["Set-Cookie"])
        self.assertTrue(any(c.secure and not c.discard and 86390<=c.expires-time.time()<=86401 for c in jar if c.expires))
        jar.save()
        del client,jar
        reopened=http.cookiejar.MozillaCookieJar(str(path))
        reopened.load()
        client=self.opener(reopened)
        status,raw,_=self.request(client,"/api/auth",ua,gateway)
        self.assertEqual(status,200);self.assertTrue(json.loads(raw)["authenticated"])
        status,raw,_=self.request(client,"/admin",ua,gateway)
        self.assertEqual(status,200);self.assertIn(b"radio-details",raw)
        # Explicit public page is still public, not a redirect to admin.
        status,raw,_=self.request(client,"/status",ua,gateway)
        self.assertEqual(status,200);self.assertIn(b"public-radio",raw)
        # A separate client does not inherit the existing cookie jar.
        independent=self.opener()
        self.assertFalse(json.loads(self.request(independent,"/api/auth",ua,gateway)[1])["authenticated"])
        self.assertEqual(self.request(client,"/api/logout",ua,gateway,{})[0],200)
        self.assertFalse(json.loads(self.request(client,"/api/auth",ua,gateway)[1])["authenticated"])
        self.assertEqual(self.request(client,"/api/status",ua,gateway)[0],401)

    async def test_chrome_lan(self):await asyncio.to_thread(self.simulate,UA_CHROME,False)
    async def test_webview_lan(self):await asyncio.to_thread(self.simulate,UA_WEBVIEW,False)
    async def test_chrome_gateway_mfa(self):await asyncio.to_thread(self.simulate,UA_CHROME,True)
    async def test_webview_gateway_mfa(self):await asyncio.to_thread(self.simulate,UA_WEBVIEW,True)

if __name__=="__main__":unittest.main(verbosity=2)
