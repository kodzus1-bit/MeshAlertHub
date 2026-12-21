import asyncio
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot, sources

NOW=bot.dt("2026-12-20T11:00:00+01:00")
BASE=bot.Alert("IMGW-M","pow. lubelski","TEST_SYNTHETIC_1",NOW,NOW+timedelta(hours=2),"Dane przykładowe",level="3",published=NOW-timedelta(minutes=2))
# Synthetic fixtures are not broadcast, even when exercising policy functions.
SEV=replace(BASE,title="Silny wiatr st.3")
def cfg(path,emergency=True):
    return bot.Config(state_dir=Path(path),multi=True,emergency=emergency,tx_gap=0)

class Policies(unittest.TestCase):
    def test_default_and_multi(self):
        self.assertEqual(len(bot.Config().routes()),1)
        self.assertEqual([r.name for r in cfg(".").routes()],["#alertylubelskie","#lublin","#emergency"])
        self.assertEqual(len(cfg(".",False).routes()),2)
    def test_duplicate_slots_block(self):
        with self.assertRaises(ValueError):replace(cfg("."),local_channel=1).routes()
    def test_emergency_not_primary(self):
        with self.assertRaises(ValueError):bot.Config(channel_name="#Emergency").routes()
        with self.assertRaises(ValueError):bot.Config(emergency=True).routes()
    def test_test_channel_works_single_mode(self):
        r=bot.Config(channel=2,channel_name="#alertylubelskietest").routes()[0]
        self.assertEqual(r.index,2)
    def test_local_scope(self):
        r=cfg(".").routes()[1]
        for area in ("Lublin","pow. lubelski","woj. lubelskie","pow. zamojski, Lublin"):
            self.assertTrue(bot.route_allows(r,replace(BASE,area=area)))
        for area in ("pow. zamojski","pow. tomaszowski","RSO Lubelskie (obszar wg treści)","lubelskie, zlewnia Wieprza"):
            self.assertFalse(bot.route_allows(r,replace(BASE,area=area)))
    def test_imgw_level_and_published(self):
        self.assertTrue(bot.emergency_eligible(SEV,NOW))
        self.assertFalse(bot.emergency_eligible(replace(SEV,level="2"),NOW))
        self.assertFalse(bot.emergency_eligible(replace(SEV,published=None),NOW))
        self.assertFalse(bot.emergency_eligible(replace(SEV,published=NOW-timedelta(hours=2)),NOW))
        self.assertFalse(bot.emergency_eligible(replace(SEV,test=True),NOW))
        self.assertFalse(bot.emergency_eligible(replace(SEV,end=NOW),NOW))
    def test_rcb_conservative(self):
        r=sources.Bulletin("RCB gov.pl","Lublin","Komunikat",NOW-timedelta(minutes=3),NOW+timedelta(minutes=30),"Znajdź bezpieczne miejsce.")
        self.assertTrue(bot.emergency_eligible(r,NOW))
        for x in (replace(r,timed=False),replace(r,detail="Odwołano. Brak zagrożenia."),replace(r,source="RCB SMS (niezweryfikowany)"),replace(r,detail="Ćwiczenia. Znajdź bezpieczne miejsce."),replace(r,start=NOW-timedelta(hours=1))):
            self.assertFalse(bot.emergency_eligible(x,NOW))
    def test_rso_flag_and_directive(self):
        r=replace(SEV,source="RSO",title="Komunikat",detail="Znajdź bezpieczne miejsce.",rso_alarm=True)
        self.assertTrue(bot.emergency_eligible(r,NOW))
        self.assertFalse(bot.emergency_eligible(replace(r,rso_alarm=False),NOW))
        self.assertFalse(bot.emergency_eligible(replace(r,detail="Informacja drogowa"),NOW))
    def test_explicit_import_never_emergency(self):
        self.assertFalse(bot.emergency_eligible(replace(SEV,source="RCB (przekaz)"),NOW))
    def test_stability_existing_key(self):
        from hashlib import sha256
        original=bot.digest(SEV.source,SEV.area,SEV.title,SEV.start.isoformat(),SEV.end.isoformat(),SEV.detail,SEV.test)
        self.assertEqual(SEV.key,original)
        self.assertEqual(SEV.key,replace(SEV,published=NOW).key)

class Radio(unittest.IsolatedAsyncioTestCase):
    async def test_reply_goes_to_origin_and_no_emergency(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(cfg(d))
            with patch("bot.time.monotonic",return_value=1000):
                await b.receive(SimpleNamespace(payload={"channel_idx":3,"text":"Ja: !status"}))
                self.assertEqual(b.queue.qsize(),0)
                await b.receive(SimpleNamespace(payload={"channel_idx":4,"text":"Ja: !status"}))
                request=b.queue.get_nowait()
                self.assertEqual((request.route.index,request.command),(4,"!status"))
            b.store.close()
    async def test_per_channel_dedup(self):
        from meshcore import EventType
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(cfg(d))
            mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock(return_value=SimpleNamespace(type=EventType.OK))))
            main,local,em=b.routes
            await b.send(mc,"Dane", "key",route=main)
            await b.send(mc,"Dane", "key",route=main)
            await b.send(mc,"Dane", "key",route=local)
            await b.send(mc,"Dane", "key",route=em)
            self.assertEqual([c.args[0] for c in mc.commands.send_chan_msg.await_args_list],[1,4])
            b.store.close()
    async def test_emergency_fresh_source_and_current_before_tx(self):
        from meshcore import EventType
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(cfg(d))
            mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock(return_value=SimpleNamespace(type=EventType.OK))))
            with patch("bot.now",return_value=NOW):
                em=b.routes[-1]
                b.snap={"IMGW-M":[SEV]}
                b.updated={"IMGW-M":NOW}
                self.assertTrue(b.eligible(em,SEV))
                b.failed_sources.add("IMGW-M")
                self.assertFalse(b.eligible(em,SEV))
                await b.send(mc,SEV.message,SEV.key,SEV.end,True,em)
                mc.commands.send_chan_msg.assert_not_awaited()
                b.failed_sources.clear()
                await b.send(mc,SEV.message,SEV.key,SEV.end,True,em)
                self.assertEqual(mc.commands.send_chan_msg.await_args.args[0],3)
            b.store.close()
    async def test_all_channel_names_verified(self):
        from meshcore import EventType
        names={1:"#alertylubelskie",4:"#lublin",3:"#emergency"}
        async def get(i):
            return SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_name":names[i]})
        mc=SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(side_effect=get)))
        await bot.verify_routes(mc,cfg("."))
        names[4]="wrong"
        with self.assertRaisesRegex(RuntimeError,"Niezgodny kanał 4"):
            await bot.verify_routes(mc,cfg("."))
    async def test_parts_are_one_at_a_time(self):
        from meshcore import EventType
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(cfg(d))
            mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock(return_value=SimpleNamespace(type=EventType.OK))))
            msg="Dane "*100
            await b.send(mc,msg,"long",route=b.routes[0],max_parts=1)
            await b.send(mc,msg,"long",route=b.routes[0],max_parts=1)
            self.assertEqual(mc.commands.send_chan_msg.await_count,2)
            self.assertTrue(mc.commands.send_chan_msg.await_args.args[1].startswith("2/"))
            b.store.close()

if __name__=="__main__":unittest.main()
