import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from meshcore import EventType
from rpt_admin import RepeaterAdmin, cli_request, write_command

KEY = "ab"*32
OTHER = "bc"*32

def event(kind, **payload):
    return SimpleNamespace(type=kind, payload=payload)

class Radio:
    def __init__(self):
        self.contacts = {KEY: {"public_key": KEY, "type": 2, "adv_name": "Mój RPT"}}
        self.commands = SimpleNamespace(
            send_login_sync=AsyncMock(return_value=event(EventType.LOGIN_SUCCESS,pubkey_prefix=KEY[:12],is_admin=True)),
            send_cmd=AsyncMock(side_effect=self.send))
        self.sub = None
        self.reply = "OK"
        self.filters = None
        self.unsubscribed = 0

    def subscribe(self, kind, callback, filters):
        assert kind == EventType.CONTACT_MSG_RECV
        self.sub = callback
        self.filters = filters
        return callback

    def unsubscribe(self, s):
        assert s is self.sub
        self.unsubscribed += 1
        self.sub = None

    async def send(self, *args, **kwargs):
        # Ignore a normal message from the same node and a CLI reply from another.
        await self.sub(event(EventType.CONTACT_MSG_RECV,pubkey_prefix=KEY[:12],txt_type=0,text="NOT CLI"))
        await self.sub(event(EventType.CONTACT_MSG_RECV,pubkey_prefix=OTHER[:12],txt_type=1,text="WRONG NODE"))
        if self.reply is not None:
            await self.sub(event(EventType.CONTACT_MSG_RECV,pubkey_prefix=KEY[:12],txt_type=1,text=self.reply))
        return event(EventType.MSG_SENT)

class AdminTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mc = Radio()
        async def remote_tx(mc,job,state,fn,*args):
            job["state"] = state
            return await fn(*args,timeout=.05)
        p = SimpleNamespace(mc=self.mc,bot=SimpleNamespace(diag=SimpleNamespace(connected=True),
                            cfg=SimpleNamespace(dry=False)),reconnect_requested=False,
                            telemetry_task=None,remote_tx=remote_tx)
        self.admin = RepeaterAdmin(p)

    async def asyncTearDown(self):
        await self.admin.stop()

    async def login(self, owner="owner"):
        self.admin.last=-1e9
        await self.admin.request(owner, {"admin_action":"login", "key":KEY, "password":"rpt-secret", "confirm":True})
        await self.admin.task
        return self.admin.status(owner)

    async def operate(self, action, field, value=None, owner="owner"):
        self.admin.last=-1e9
        await self.admin.request(owner, {"admin_action":action, "key":KEY, "field":field, "value":value, "confirm":True})
        await self.admin.task
        return self.admin.status(owner)

    async def test_admin_login_and_scoped_state(self):
        s=await self.login()
        self.assertTrue(s["job"]["ok"])
        self.assertEqual(s["session"]["key"],KEY)
        self.assertNotIn("rpt-secret",repr(s))
        self.assertNotIn("rpt-secret",repr(self.admin.job))
        self.assertIsNone(self.admin.status("other")["session"])
        self.assertIsNone(self.admin.status("other")["job"])
        self.assertTrue(self.admin.reserved())
        with self.assertRaises(ValueError):await self.operate("read","name",owner="other")

    async def test_guest_and_wrong_prefix_denied(self):
        for prefix, admin in [(KEY[:12],False),(OTHER[:12],True),(KEY[:12],None)]:
            self.mc.commands.send_login_sync.return_value=event(EventType.LOGIN_SUCCESS,pubkey_prefix=prefix,is_admin=admin)
            s=await self.login()
            self.assertFalse(s["job"]["ok"])
            self.assertIsNone(s["session"])

    async def test_read_waits_for_matching_cli(self):
        await self.login()
        self.mc.reply="Name: RPT"
        s=await self.operate("read","name")
        self.assertEqual(s["job"]["result"],"Name: RPT")
        self.mc.commands.send_cmd.assert_awaited_once_with(self.mc.contacts[KEY],"get name",dst_type=2)
        self.assertEqual(self.mc.filters,{"pubkey_prefix":KEY[:12],"txt_type":1})
        self.assertEqual(self.mc.unsubscribed,1)

    async def test_write_and_readback_required(self):
        await self.login()
        s=await self.operate("write","advert","30")
        self.assertIn("osobnym odczytem",s["job"]["state"])
        self.mc.commands.send_cmd.assert_awaited_once_with(self.mc.contacts[KEY],"set advert.interval 30",dst_type=2)

    async def test_timeout_revokes_session(self):
        await self.login()
        self.mc.reply=None
        s=await self.operate("read","version")
        self.assertFalse(s["job"]["ok"])
        self.assertIsNone(s["session"])
        self.assertEqual(self.mc.unsubscribed,1)

    async def test_login_collision(self):
        collision=KEY[:12]+"00"*26
        self.mc.contacts[collision]={"public_key":collision,"type":1}
        with self.assertRaises(ValueError):await self.login()
        self.mc.commands.send_login_sync.assert_not_awaited()

    async def test_no_arbitrary_cli_or_cross_target(self):
        await self.login()
        for field in ("reboot","password","get name\nreboot",["name"]):
            with self.assertRaises(ValueError):await self.operate("read",field)
        self.admin.last=-1e9
        with self.assertRaises(ValueError):await self.admin.request("owner",{"admin_action":"read","key":OTHER,"field":"name","confirm":True})
        self.mc.commands.send_cmd.assert_not_awaited()

    async def test_throttle_expiry_logout_disconnect(self):
        await self.login()
        with self.assertRaises(ValueError):
            await self.admin.request("owner",{"admin_action":"read","key":KEY,"field":"name","confirm":True})
        self.admin.session["until"]=time.monotonic()-1
        self.assertIsNone(self.admin.status("owner")["session"])
        self.assertFalse(self.admin.reserved())
        await self.login()
        await self.admin.request("other",{"admin_action":"logout"})
        self.assertIsNotNone(self.admin.status("owner")["session"])
        await self.admin.request("owner",{"admin_action":"logout"})
        self.assertFalse(self.admin.reserved())
        await self.login()
        self.admin.detach()
        self.assertFalse(self.admin.reserved())

    async def test_dry_run_and_confirmation(self):
        self.admin.panel.bot.cfg.dry=True
        with self.assertRaises(ValueError):await self.login()
        self.admin.panel.bot.cfg.dry=False
        with self.assertRaises(ValueError):await self.admin.request("owner",{"admin_action":"login","key":KEY,"password":"secret"})

    async def test_write_validation(self):
        for field,value in [("name","ok\nreboot"),("name","x;reboot"),("name","x"*31),
                            ("advert","0"),("advert","241"),("flood","0"),("flood","25"),
                            ("password","new"),("flood","1.5"),("advert",20)]:
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):write_command(field,value)
        self.assertEqual(write_command("name","RPT 1"),"set name RPT 1")
        self.assertEqual(write_command("flood","12"),"set flood.advert.interval 12")

    async def test_reject_while_telemetry_busy(self):
        self.admin.panel.telemetry_task=asyncio.create_task(asyncio.sleep(100))
        self.assertTrue(self.admin.status("owner")["telemetry_busy"])
        try:
            with self.assertRaises(ValueError):await self.login()
        finally:
            self.admin.panel.telemetry_task.cancel()
            await asyncio.gather(self.admin.panel.telemetry_task,return_exceptions=True)

if __name__ == "__main__":
    unittest.main()
