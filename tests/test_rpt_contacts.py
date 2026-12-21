"""One authoritative local Companion contact table for all telemetria RPT selectors."""
import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from meshcore import EventType
from meshcore.events import Event
from bot import Bot,Config

A="aa"*32
B="bb"*32
C="cc"*32
D="dd"*32
def contact(k,name,kind=2):return {"public_key":k,"adv_name":name,"type":kind}

class RPTContactsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.bot=Bot(Config(state_dir=Path(self.temp.name),dry=False))
        self.panel=self.bot.panel
        self.radio_rows={A:contact(A,"Pełna nazwa repeatera Tomaszów"),C:contact(C,"Companion",1)}
        async def get_contacts(lastmod=0):
            self.assertEqual(lastmod,0)
            return Event(EventType.CONTACTS,dict(self.radio_rows))
        self.mc=SimpleNamespace(is_connected=True,self_info={},contacts=dict(self.radio_rows),commands=SimpleNamespace(
            get_contacts=AsyncMock(side_effect=get_contacts),get_autoadd_config=AsyncMock(return_value=Event(EventType.AUTOADD_CONFIG,{"config":7,"max_hops":0}))))
        self.bot.diag.connected=True
        self.panel.attach(self.mc,"/dev/ttyACM0")
        self.panel.usb_scan_at=time.time()
    async def asyncTearDown(self):
        await self.panel.stop_telemetry()
        self.bot.store.close()
        self.temp.cleanup()

    async def test_saved_list_immediate_without_advert_or_refresh(self):
        self.assertEqual(self.bot.diag.repeaters,{})
        snap=await self.panel.snapshot()
        self.assertEqual(snap["repeaters"],[{"key":A,"name":"Pełna nazwa repeatera Tomaszów","contact":True,"seen_seconds":None}])
        self.assertIsNone(snap["rpt_contacts"]["read_at"])
        await self.panel.schedule_request({"key":A,"enabled":True,"minutes":10,"mode":"both"})
        self.assertIn(A,self.panel.rpt_schedule.data)
        self.mc.commands.get_contacts.assert_not_awaited()

    async def test_manual_refresh_replaces_stale_and_prunes(self):
        self.bot.diag.contacts(self.mc.contacts)
        self.bot.diag.advert({"payload_type":4,"adv_key":A,"adv_name":"Stary","adv_type":2})
        self.radio_rows={B:contact(B,"Nowy RPT"),D:contact(D,"Room",3)}
        job=await self.panel.contact_action({"kind":"refresh"})
        self.assertFalse(job["done"])
        await self.panel.contact_admin.run(self.mc,self.bot,lambda:True)
        snap=await self.panel.snapshot()
        choices=[r["key"] for r in snap["repeaters"] if r["contact"]]
        self.assertEqual(choices,[B])
        self.assertTrue(snap["rpt_contacts"]["job"]["ok"])
        self.assertTrue(snap["rpt_contacts"]["read_at"])
        self.assertEqual(set(self.mc.contacts),{B,D})
        await self.panel.schedule_request({"key":B,"enabled":True,"minutes":10,"mode":"both"})
        with self.assertRaises(ValueError):await self.panel.schedule_request({"key":A,"enabled":True,"minutes":10,"mode":"both"})

    async def test_navigation_coalesces_recent_and_pending_requests(self):
        self.panel.contact_admin.adopt(self.mc,self.radio_rows)
        initial=await self.panel.contact_action({"kind":"refresh","if_stale":True})
        self.assertTrue(initial["done"]);self.assertIsNone(self.panel.contact_admin.pending)
        explicit=await self.panel.contact_action({"kind":"refresh"})
        self.assertFalse(explicit["done"])
        repeated=await self.panel.contact_action({"kind":"refresh","if_stale":True})
        self.assertIs(explicit,repeated)
        with self.assertRaises(ValueError):await self.panel.contact_action({"kind":"refresh"})
        await self.panel.contact_admin.run(self.mc,self.bot,lambda:True)
        self.mc.commands.get_contacts.assert_awaited_once()

    async def test_new_repeater_event_refreshes_and_updates_while_connected(self):
        self.panel.contact_admin.adopt(self.mc,self.radio_rows)
        self.panel.contact_refresh_needed=False
        self.radio_rows[B]=contact(B,"Nowy")
        self.panel.note_contact_change(self.radio_rows[B])
        self.assertTrue(self.panel.contact_refresh_needed)
        self.assertFalse(next(r for r in self.panel.repeater_rows() if r["key"]==B)["contact"])
        self.panel.contact_admin.last_attempt=-1e9
        self.panel.collect=AsyncMock()
        task=asyncio.create_task(self.panel.monitor(self.mc))
        try:
            for _ in range(50):
                if B in self.mc.contacts:break
                await asyncio.sleep(.01)
            self.assertIn(B,self.mc.contacts)
            self.assertTrue(next(r for r in self.panel.repeater_rows() if r["key"]==B)["contact"])
            self.assertTrue(self.panel.contact_admin.job["ok"])
            self.assertFalse(self.panel.contact_refresh_needed)
            self.mc.commands.get_contacts.assert_awaited_once()
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)

    async def test_saved_advert_for_unknown_key_requests_confirmation(self):
        self.panel.contact_refresh_needed=False
        self.panel.note_saved_advert(self.mc,{"public_key":A.upper()})
        self.assertFalse(self.panel.contact_refresh_needed)
        self.panel.note_saved_advert(self.mc,{"public_key":"not-a-key"})
        self.assertFalse(self.panel.contact_refresh_needed)
        self.panel.note_saved_advert(self.mc,{"public_key":B})
        self.assertTrue(self.panel.contact_refresh_needed)
        self.assertFalse(any(r["key"]==B and r["contact"] for r in self.panel.repeater_rows()))

    async def test_empty_list_and_disconnect_do_not_offer_stale_contacts(self):
        self.panel.contact_admin.adopt(self.mc,self.radio_rows)
        self.bot.diag.contacts(self.mc.contacts)
        self.radio_rows={}
        await self.panel.contact_action({"kind":"refresh"})
        await self.panel.contact_admin.run(self.mc,self.bot,lambda:True)
        self.assertFalse(any(r["contact"] for r in self.panel.repeater_rows()))
        self.mc.contacts[A]=contact(A,"Stary")
        self.panel.detach()
        self.assertFalse(any(r["contact"] for r in self.panel.repeater_rows()))
        with self.assertRaises(ValueError):await self.panel.contact_action({"kind":"refresh"})
