import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

from gateway_security import otp, enrollment_uri, qr_png, open_seed, Security
from test_gateway_mfa import SEED, RECOVERY, PASSWORD, make_security, cookies
import test_gateway_mfa as fixture
from webauth import Auth

PNG=b"\x89PNG\r\n\x1a\nQR-test"
IP="8.8.8.8"

class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p=Path(self.temp.name)
        self.auth=Auth(self.p/"auth.json","b"*32,"127.0.0.0/8")
        self.auth.store(PASSWORD)
        self.s=make_security(self.p)
        self.now=1800000000
        self.clock=patch("gateway_security.time.time",side_effect=lambda:self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
    def code(self,seed=SEED):
        return otp(seed,self.now//30)
    def start(self,owner="session1",name="Telefon ąę",seed=SEED):
        with patch("gateway_security.qr_png",return_value=PNG) as qr:
            result=self.s.start_enrollment(self.auth,owner,{"name":name,"password":PASSWORD,"otp":self.code(seed)},IP,"test")
            uri=qr.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(uri).query)["secret"],[result["secret"]])
        self.assertEqual(result["expires_in"],300)
        return result["secret"]
    def add(self):
        seed=self.start()
        self.assertNotEqual(seed,SEED)
        self.s.confirm_enrollment("session1",{"code":self.code(seed)},IP,"test")
        row=self.s.status(self.auth,"")["authenticators"][1]
        return seed,row["id"]
    def test_registration_login_and_replay(self):
        secret,id=self.add()
        with self.s.db() as db:
            row=db.execute("SELECT * FROM authenticators").fetchone()
            self.assertNotIn(secret,row["sealed"])
            self.assertEqual(open_seed(SEED,self.s.generation,id,row["sealed"]),secret)
        self.assertNotIn(secret,self.s.path.read_bytes().decode("latin1"))
        self.assertNotIn(secret,json.dumps(self.s.status(self.auth,"")))
        self.assertIsNone(self.s.consume(self.code(secret))) # verification consumed same code
        self.now+=30
        fresh=make_security(self.p)
        result=fresh.login(self.auth,"",IP,"test",{"password":PASSWORD,"otp":self.code(secret),"remember":True})
        self.assertEqual(result[0],200)
        self.assertIsNotNone(fresh.current(self.auth,cookies(result[2])))
        self.assertIsNone(fresh.consume(self.code(secret)))
        self.assertEqual(fresh.consume(self.code()),"totp")
    def test_sessions_and_trust_revoked(self):
        seed,id=self.add()
        self.now+=30
        status,_,headers=self.s.login(self.auth,"",IP,"test",{"password":PASSWORD,"otp":self.code(seed),"remember":True})
        self.assertEqual(status,200)
        cookie=cookies(headers)
        dev=self.s.current(self.auth,cookie)["device"]
        with self.s.db() as db:
            db.execute("UPDATE devices SET cert=?,cert_until=?,cert_factor=? WHERE id=?",("a"*40,self.now+600,id,dev))
        self.s.revoke_authenticator(self.auth,{"id":id,"password":PASSWORD,"otp":self.code()},IP,"test")
        self.assertIsNone(self.s.current(self.auth,cookie))
        self.now+=30
        self.assertIsNone(self.s.consume(self.code(seed)))
        self.assertEqual(self.s.consume(self.code()),"totp")
        self.assertEqual(self.s.login(self.auth,headers[1],"9.9.9.9","test",{"password":PASSWORD})[0],401)
        self.assertEqual(self.s.login(self.auth,"","9.9.9.9","test",{"password":PASSWORD},fp="a"*40)[0],401)
        self.assertEqual(len(self.s.status(self.auth,"")["authenticators"]),1)
    def test_pending_owner_expiry_cancel(self):
        secret=self.start()
        self.assertEqual(self.s.enrollment_qr("session1"),PNG)
        with self.assertRaises(ValueError):self.s.enrollment_qr("session2")
        with self.assertRaises(ValueError):self.s.confirm_enrollment("session2",{"code":self.code(secret)},IP,"test")
        self.s.cancel_enrollment("session1")
        with self.assertRaises(ValueError):self.s.enrollment_qr("session1")
        self.now+=30;self.start()
        with patch("gateway_security.time.monotonic",return_value=time.monotonic()+301):
            with self.assertRaises(ValueError):self.s.enrollment_qr("session1")
        self.assertEqual(len(self.s.status(self.auth,"")["authenticators"]),1)
    def test_require_password_and_current_totp_not_recovery(self):
        for pwd,code in [("bad",self.code()),(PASSWORD,RECOVERY)]:
            with self.assertRaises(ValueError):
                self.s.start_enrollment(self.auth,"session1",{"name":"new","password":pwd,"otp":code},IP,"test")
        self.start()
        with self.assertRaises(ValueError):self.start()
        self.assertEqual(self.s.consume(RECOVERY),"recovery")
    def test_reset_primary_invalidates_other_seeds(self):
        secret,id=self.add()
        new="A"*32
        (self.p/"mfa.json").write_text(json.dumps({"secret":new,"recovery":["a"*64],"initial_step":-1}))
        s=Security(self.s.path,self.p/"mfa.json",self.p)
        self.now+=30
        self.assertIsNone(s.consume(self.code(secret)))
        self.assertEqual(s.consume(self.code(new)),"totp")
        self.assertEqual(len(s.status(self.auth,"")["authenticators"]),1)
    def test_qr_local_stdin(self):
        uri=enrollment_uri(SEED,"Telefon / ą")
        self.assertEqual(parse_qs(urlsplit(uri).query)["secret"],[SEED])
        with patch("gateway_security.shutil.which",return_value="/usr/bin/qrencode"),patch("gateway_security.subprocess.run") as run:
            run.return_value.stdout=PNG
            self.assertEqual(qr_png(uri),PNG)
            self.assertNotIn(SEED," ".join(run.call_args.args[0]))
            self.assertEqual(run.call_args.kwargs["input"],uri.encode())

class EnrollmentHttpTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixture.MfaHttpTests.asyncSetUp
    asyncTearDown=fixture.MfaHttpTests.asyncTearDown
    call=fixture.MfaHttpTests.call
    async def test_qr_routes(self):
        from setup_internet import render_site
        rendered=render_site("8.8.8.8",8080,False,"a"*64,True,True)
        for route in ["start","confirm","cancel","revoke","qr"]:
            self.assertIn("location = /api/security/totp/"+route,rendered)
        status,_,headers=await self.call("/api/setup",self.local,{"code":"b"*32,"password":PASSWORD,"confirm":PASSWORD})
        self.assertEqual(status,200)
        local=dict(self.local,Cookie=headers["Set-Cookie"].split(";")[0])
        self.assertEqual((await self.call("/api/security/totp/start",local,{}))[0],403)
        self.assertEqual((await self.call("/api/security/totp/qr",self.h))[0],401)
        now=int(time.time())
        with patch("gateway_security.time.time",return_value=now),patch("gateway_security.qr_png",return_value=PNG):
            status,_,headers=await self.call("/api/login",self.h,{"password":PASSWORD,"otp":otp(SEED,now//30)})
            self.assertEqual(status,200)
            h=dict(self.h,Cookie=headers["Set-Cookie"].split(";")[0])
            self.assertEqual((await self.call("/api/security/totp/start",h,{"name":"Phone","password":PASSWORD,"otp":otp(SEED,now//30)}))[0],400)
            with patch("gateway_security.time.time",return_value=now+30):
                status,body,_=await self.call("/api/security/totp/start",h,{"name":"Phone","password":PASSWORD,"otp":otp(SEED,now//30+1)})
                self.assertEqual(status,200,body)
                secret=json.loads(body)["secret"]
                status,body,resp=await self.call("/api/security/totp/qr?v=1",h)
                self.assertEqual((status,body),(200,PNG))
                self.assertEqual(resp["Cache-Control"],"no-store")
                self.assertEqual(resp["Content-Type"],"image/png")
                self.assertEqual((await self.call("/api/security/totp/confirm",h,{"code":otp(secret,now//30+1)}))[0],200)
                self.assertEqual((await self.call("/api/security/totp/qr",h))[0],404)
