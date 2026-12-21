import asyncio
import unittest
from types import SimpleNamespace
from meshcore.events import Event,EventType
from contacts_admin import ContactAdmin,spec
A="aa"*32
B="bb"*32
class Commands:
    def __init__(self):self.rows={A:{"public_key":A,"adv_name":"A","type":1}};self.config=7;self.hops=0
    async def get_contacts(self,lastmod=0):return Event(EventType.CONTACTS,dict(self.rows))
    async def get_autoadd_config(self):return Event(EventType.AUTOADD_CONFIG,{"config":self.config,"max_hops":self.hops})
    async def set_autoadd_config(self,flags,limit):self.config=flags;self.hops=limit;return Event(EventType.OK,{})
    async def remove_contact(self,k):self.rows.pop(k);return Event(EventType.OK,{})
    async def add_contact(self,c):self.rows[c["public_key"]]=c;return Event(EventType.OK,{})
class ContactsTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_contract_add_remove_and_limit(self):
        manager=ContactAdmin();mc=SimpleNamespace(commands=Commands(),contacts={"old":{}});bot=SimpleNamespace(lock=asyncio.Lock(),radio_identity="cc"*32)
        async def run(d):
            manager.start(mc,d);await manager.run(mc,bot,lambda:True);self.assertTrue(manager.job["ok"],manager.job)
        await run({"kind":"refresh"});self.assertEqual(set(mc.contacts),{A})
        await run({"kind":"add","key":B,"name":"RPT","type":2});self.assertEqual(set(mc.contacts),{A,B})
        await run({"kind":"remove","keys":[A],"confirm":True});self.assertEqual(set(mc.contacts),{B})
        await run({"kind":"hops","limit":2});self.assertEqual(mc.commands.config,7);self.assertEqual(mc.commands.hops,2)
    async def test_invalid_and_duplicate(self):
        for d in [{"kind":"remove","keys":[A]},{"kind":"add","key":"aa","name":"A","type":1},{"kind":"hops","limit":65}]:
            with self.assertRaises(ValueError):spec(d)
        manager=ContactAdmin();mc=SimpleNamespace(commands=Commands(),contacts={});bot=SimpleNamespace(lock=asyncio.Lock(),radio_identity=B)
        manager.start(mc,{"kind":"add","name":"Duplicate","type":1,"key":A});await manager.run(mc,bot,lambda:True)
        self.assertFalse(manager.job["ok"]);self.assertEqual(len(mc.commands.rows),1)

import test_gateway_mfa as fixture
class ContactsHttpTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixture.MfaHttpTests.asyncSetUp
    asyncTearDown=fixture.MfaHttpTests.asyncTearDown
    call=fixture.MfaHttpTests.call
    async def test_auth_and_offline(self):
        for route in ["/api/contacts","/assets/contacts.js"]:
            self.assertEqual((await self.call(route,self.h))[0],401)
        self.assertEqual((await self.call("/api/contacts/action",self.h,{"kind":"refresh"}))[0],401)
        status,_,headers=await self.call("/api/setup",self.local,{"code":"b"*32,"password":fixture.PASSWORD,"confirm":fixture.PASSWORD})
        self.assertEqual(status,200)
        h=dict(self.local,Cookie=headers["Set-Cookie"].split(";")[0])
        self.assertEqual((await self.call("/api/contacts",h))[0],200)
        self.assertEqual((await self.call("/api/contacts/action",h,{"kind":"refresh"}))[0],400)
