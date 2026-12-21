import asyncio
import base64
import json
import os
import plistlib
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError

from gateway_security import Security,otp,match_step,digest,REMOTE,TRUST,make_client,ios_profile
from webauth import Auth
from setup_internet import render_site,ADMIN_PATHS,read_env
from web_config import migrate
from bot import Bot,Config

SEED="JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
RECOVERY="ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PASSWORD="testowe bezpieczne haslo"
def make_security(p,ca=None):
    f=p/"mfa.json";f.write_text(json.dumps({"secret":SEED,"recovery":[digest(RECOVERY)],"initial_step":-1}))
    return Security(p/"security.sqlite",f,ca or p)

def cookies(values):
    return "; ".join(v.split(";",1)[0] for v in values)

class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.p=Path(self.temp.name)
        self.auth=Auth(self.p/"auth.json","x"*32,"127.0.0.0/8")
        self.auth.store(PASSWORD)
        self.s=make_security(self.p)
    def tearDown(self):self.temp.cleanup()
    def login(self,code=None,pwd=PASSWORD,remember=False,header="",ip="8.8.8.8",fp="",legacy=False,stay=False):
        return self.s.login(self.auth,header,ip,"unit-test",{"password":pwd,"otp":code,"remember":remember,"stay_signed_in":stay},fp,legacy)
    def test_rfc_vector(self):
        seed=base64.b32encode(b"12345678901234567890").decode()
        self.assertEqual(otp(seed,1),"287082")
        self.assertEqual(match_step(seed,"287082",59),1)
    def test_password_alone_denied_replay_and_cookie_split(self):
        self.assertEqual(self.login()[0],401)
        self.assertEqual(self.login(otp(SEED,int(time.time()//30)),pwd="wrong")[0],401)
        code=otp(SEED,int(time.time()//30))
        status,data,headers=self.login(code,remember=True)
        self.assertEqual(status,200);self.assertEqual(len(headers),2)
        for h in headers:self.assertIn("Secure; HttpOnly; SameSite=Strict",h)
        self.assertIsNotNone(self.s.current(self.auth,cookies(headers)))
        self.assertIsNone(self.s.current(self.auth,self.auth.issue()))
        self.assertEqual(self.login(code)[0],401)
        self.assertEqual(self.login(header=headers[1])[0],200)
    def test_recovery_single_use_persist_and_no_certificate(self):
        status,_,headers=self.login(RECOVERY,remember=True)
        self.assertEqual(status,200);self.assertEqual(len(headers),1)
        self.assertEqual(self.s.status(self.auth,cookies(headers))["remaining"],0)
        s2=make_security(self.p)
        self.assertIsNone(s2.consume(RECOVERY))
        self.assertIsNone(s2.current(self.auth,cookies(headers)))
        with self.assertRaises(ValueError):self.s.issue_certificate(self.auth,cookies(headers),{"p12_password":"long_file_password"},"8.8.8.8","test")
    def test_revoke_and_password_change(self):
        code=otp(SEED,int(time.time()//30))
        status,_,headers=self.login(code,remember=True)
        cookie=cookies(headers);device=self.s.current(self.auth,cookie)["device"]
        self.s.revoke(self.auth,device)
        self.assertIsNone(self.s.current(self.auth,cookie))
        self.assertEqual(self.login(header=headers[1])[0],401)
        # Legacy allowlisted cert remains a second factor.
        _,_,headers=self.login(fp="a"*40,legacy=True,ip="9.9.9.9")
        self.assertIsNotNone(self.s.current(self.auth,cookies(headers),legacy_fp="a"*40))
        self.assertIsNone(self.s.current(self.auth,cookies(headers),legacy_fp=""))
        self.auth.store("zmienione haslo testowe")
        self.assertIsNone(self.s.current(self.auth,cookies(headers)))
    def test_mfa_env_and_trusted_survive_restart(self):
        env=self.p/"web.env"
        env.write_text("WEB_GATEWAY_2FA=1\nWEB_SETUP_CODE=test\n")
        migrate(env)
        self.assertEqual(read_env(env)["WEB_GATEWAY_2FA"],"1")
        _,_,headers=self.login(otp(SEED,int(time.time()//30)),remember=True)
        s2=make_security(self.p)
        self.assertEqual(s2.login(self.auth,headers[1],"9.9.9.9","test",{"password":PASSWORD})[0],200)
        self.assertIsNone(s2.current(self.auth,cookies(headers)))
    def test_expiry_and_rate_limit(self):
        for i in range(5):self.assertEqual(self.login(pwd="bad")[0],401)
        self.assertEqual(self.login(pwd="bad")[0],429)
        self.assertEqual(self.login(fp="a"*40,legacy=False,ip="9.9.9.9")[0],401)
        _,_,h=self.login(fp="a"*40,legacy=True,ip="9.9.9.9")
        self.assertTrue(h)
        with patch("gateway_security.time.monotonic",return_value=time.monotonic()+3600):
            self.assertIsNone(self.s.current(self.auth,cookies(h)))
    def test_stay_signed_in_distinct_from_trust_and_requires_mfa(self):
        self.assertEqual(self.login(stay=True)[0],401)
        with patch("gateway_security.time.monotonic",return_value=100):
            status,_,headers=self.login(otp(SEED,int(time.time()//30)),stay=True)
            self.assertEqual(status,200)
            ordinary_status,_,ordinary_headers=self.login(fp="a"*40,legacy=True,ip="9.9.9.9")
        self.assertEqual(len(headers),1)
        self.assertIn("Max-Age=86400",headers[0])
        self.assertIn("Max-Age=43200",ordinary_headers[0])
        self.assertEqual(ordinary_status,200)
        c=cookies(headers);ordinary=cookies(ordinary_headers)
        with patch("gateway_security.time.monotonic",return_value=1900):
            self.assertIsNone(self.s.current(self.auth,ordinary))
            self.assertIsNotNone(self.s.current(self.auth,c))
        with patch("gateway_security.time.monotonic",return_value=86499):
            self.assertIsNotNone(self.s.current(self.auth,c))
        with patch("gateway_security.time.monotonic",return_value=86500):
            self.assertIsNone(self.s.current(self.auth,c))

    def test_stay_absolute_limit_and_revocation(self):
        self.auth.update_preferences({"remember_idle_minutes":1440})
        with patch("gateway_security.time.monotonic",return_value=100):
            status,_,headers=self.login(otp(SEED,int(time.time()//30)),stay=True)
            self.assertEqual(status,200)
            _,_,other=self.login(fp="a"*40,legacy=True,ip="9.9.9.9",stay=True)
        c=cookies(headers);d=cookies(other)
        with patch("gateway_security.time.monotonic",return_value=86499):
            self.assertIsNotNone(self.s.current(self.auth,c,touch=True))
            self.s.revoke(self.auth,self.s.current(self.auth,d)["device"])
            self.assertIsNone(self.s.current(self.auth,d))
        with patch("gateway_security.time.monotonic",return_value=86500):
            self.assertIsNone(self.s.current(self.auth,c))

    def test_ordinary_still_twelve_hours_absolute(self):
        self.auth.update_preferences({"idle_minutes":720})
        with patch("gateway_security.time.monotonic",return_value=100):
            status,_,headers=self.login(otp(SEED,int(time.time()//30)))
            self.assertEqual(status,200)
        self.assertIn("Max-Age=43200",headers[0])
        c=cookies(headers)
        with patch("gateway_security.time.monotonic",return_value=43299):
            self.assertIsNotNone(self.s.current(self.auth,c,touch=True))
        with patch("gateway_security.time.monotonic",return_value=43300):
            self.assertIsNone(self.s.current(self.auth,c))

    def test_cert_real_openssl_and_revocation(self):
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","3650","-subj","/CN=test-device-ca","-addext","basicConstraints=critical,CA:TRUE,pathlen:0","-keyout",str(self.p/"device-ca.key"),"-out",str(self.p/"device-ca.crt")],check=True,capture_output=True)
        code=otp(SEED,int(time.time()//30))
        _,_,headers=self.login(code)
        cookie=cookies(headers);device=self.s.current(self.auth,cookie)["device"]
        result=self.s.issue_certificate(self.auth,cookie,{"p12_password":"Password-for-p12","format":"ios"},"8.8.8.8","test")
        profile=plistlib.loads(base64.b64decode(result["data"]))
        payload=profile["PayloadContent"][0]
        self.assertEqual(payload["PayloadType"],"com.apple.security.pkcs12")
        self.assertNotIn("Password",payload)
        p12=self.p/"client.p12";p12.write_bytes(payload["PayloadContent"])
        out=subprocess.run(["openssl","pkcs12","-in",str(p12),"-passin","stdin","-clcerts","-nokeys"],input=b"Password-for-p12\n",check=True,capture_output=True).stdout
        crt=self.p/"client.crt";crt.write_bytes(out)
        subprocess.run(["openssl","verify","-purpose","sslclient","-CAfile",str(self.p/"device-ca.crt"),str(crt)],check=True,capture_output=True)
        fp=subprocess.check_output(["openssl","x509","-in",str(crt),"-noout","-fingerprint","-sha1"]).decode().split("=")[-1].replace(":","").strip().lower()
        self.assertEqual(self.login(fp=fp,ip="9.9.9.9")[0],200)
        self.s.revoke(self.auth,device)
        self.assertEqual(self.login(fp=fp,ip="9.9.9.9")[0],401)
    def test_render_mfa_versus_legacy(self):
        legacy=render_site("8.8.8.8",8080,False,"a"*64,True)
        enabled=render_site("8.8.8.8",8080,False,"a"*64,True,True)
        self.assertIn("if ($alertbot_client = 0) { return 403; }",legacy)
        self.assertNotIn("if ($alertbot_client = 0) { return 403; }",enabled)
        self.assertIn("proxy_set_header X-Alertbot-MFA 1;",enabled)
        self.assertIn("proxy_set_header X-Alertbot-IP $remote_addr;",enabled)
        self.assertIn("client-ca-bundle.crt",enabled)
        self.assertNotIn("location = /api/setup",enabled)
        self.assertIn("location = /api/security/certificate",enabled)
        self.assertIn("location = /api/public-status",enabled)

class MfaHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.p=Path(self.temp.name);self.bot=Bot(Config(state_dir=self.p,dry=False));self.panel=self.bot.panel
        with patch.dict(os.environ,{"WEB_ENABLED":"1","WEB_SETUP_CODE":"b"*32,"WEB_BIND":"127.0.0.1","WEB_PORT":"0","WEB_ALLOWED_NETWORKS":"127.0.0.0/8","WEB_TLS_ENABLED":"0","WEB_GATEWAY_ENABLED":"1","WEB_GATEWAY_IP":"8.8.8.8","WEB_GATEWAY_TOKEN":"a"*64,"WEB_GATEWAY_2FA":"0"}):self.panel.start()
        self.panel.gateway_security=make_security(self.p)
        self.url="http://127.0.0.1:"+str(self.panel.server.server_port)
        self.h={"Host":"8.8.8.8","X-Alertbot-Gateway":"a"*64,"X-Alertbot-MFA":"1","X-Alertbot-IP":"8.8.4.4","X-Panel-Request":"1","Content-Type":"application/json","Origin":"https://8.8.8.8"}
        self.local={"X-Panel-Request":"1","Content-Type":"application/json"}
    async def asyncTearDown(self):
        await self.panel.close();self.bot.store.close();self.temp.cleanup()
    async def call(self,path,h=None,data=None):
        def req():
            try:
                with urlopen(Request(self.url+path,data=None if data is None else json.dumps(data).encode(),headers=h or {}),timeout=10) as r:return r.status,r.read(),r.headers
            except HTTPError as e:return e.code,e.read(),e.headers
        return await asyncio.to_thread(req)
    async def test_no_downgrade_and_logged_session(self):
        self.assertEqual((await self.call("/api/auth",{"Host":"8.8.8.8","X-Alertbot-MFA":"1"}))[0],403)
        localstatus,_,localheaders=await self.call("/api/setup",self.local,{"code":"b"*32,"password":PASSWORD,"confirm":PASSWORD})
        self.assertEqual(localstatus,200)
        localcookie=localheaders["Set-Cookie"].split(";")[0]
        self.assertEqual((await self.call("/api/security",dict(self.h,Cookie=localcookie)))[0],401)
        self.assertEqual((await self.call("/api/security/certificate",self.h,{"p12_password":"long_password"}))[0],401)
        self.assertEqual((await self.call("/api/login",self.h,{"password":PASSWORD}))[0],401)
        self.assertEqual((await self.call("/api/login",dict(self.h,Origin="https://evil.example"),{"password":PASSWORD}))[0],403)
        status,_,headers=await self.call("/api/login",self.h,{"password":PASSWORD,"otp":otp(SEED,int(time.time()//30)),"remember":True,"stay_signed_in":True})
        self.assertEqual(status,200);self.assertEqual(len(headers.get_all("Set-Cookie")),2)
        h=dict(self.h,Cookie=cookies(headers.get_all("Set-Cookie")))
        self.assertEqual((await self.call("/api/security",h))[0],200)
        self.assertTrue(json.loads((await self.call("/api/auth",h))[1])["authenticated"])
        self.assertFalse(json.loads((await self.call("/api/auth",self.h))[1])["authenticated"])
        self.assertIn(b"radio-details",(await self.call("/admin",h))[1])
        d=json.loads((await self.call("/api/security",h))[1])
        self.assertEqual(d["history"][0]["ip"],"8.8.4.4")
        self.assertEqual((await self.call("/api/journal",h))[0],200)
        self.assertEqual((await self.call("/api/telemetry",self.h,{"admin_action":"status"}))[0],401)
        self.assertEqual((await self.call("/api/telemetry",h,{"admin_action":"status"}))[0],200)

        self.assertEqual((await self.call("/api/security/revoke",h,{"id":d["devices"][0]["id"]}))[0],200)
        self.assertEqual((await self.call("/api/journal",h))[0],401)
        self.panel.gateway_security=None
        self.assertEqual((await self.call("/api/auth",self.h))[0],503)
