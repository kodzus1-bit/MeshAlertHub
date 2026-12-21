import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from meshcore import EventType
from bot import Bot,Config,Route,command_allowed,command_catalog,COMMAND_CATALOG,QueuedCommand
from channel_admin import COMMAND_KEYS,add_spec,save_routes

def slot(i,name):
    return SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_idx":i,"channel_name":name,"channel_secret":hashlib.sha256(name.encode()).digest()[:16]})

class CustomChannels(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.cfg=Config(state_dir=Path(self.tmp.name),dry=False,multi=True,test_enabled=True)
        self.b=Bot(self.cfg);self.p=self.b.panel
        self.mc=SimpleNamespace(is_connected=True,self_info={},commands=SimpleNamespace(
            set_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.OK)),
            get_channel=AsyncMock(),send_chan_msg=AsyncMock()))
        self.p.attach(self.mc,"/dev/ttyACM0");self.b.diag.connected=True
    async def asyncTearDown(self):
        self.b.store.close();self.tmp.cleanup()

    async def test_add_manual_with_weather_and_test(self):
        self.mc.commands.get_channel.side_effect=[slot(6,""),slot(6,"#nowy")]
        await self.p.channel_request(dict(kind="add",index=6,name="#nowy",policy="manual",commands=True,command_keys=["!pogoda","!test"],confirm=True))
        await self.p.change(self.mc)
        self.assertTrue(self.p.job["ok"])
        r=self.cfg.routes()[-1]
        self.assertEqual(r.command_keys,("!test","!pogoda"))
        self.assertTrue(command_allowed(r,"!pogoda tomaszow"))
        self.assertTrue(command_allowed(r,"!test"))
        self.assertFalse(command_allowed(r,"!rcb"))
        self.assertFalse(command_allowed(r,"!test abc"))
        self.assertEqual([x["key"] for x in command_catalog(r)],["!test","!pogoda"])
        await self.b.receive(SimpleNamespace(payload={"channel_idx":6,"text":"Ktoś: Test"}))
        await self.b.receive(SimpleNamespace(payload={"channel_idx":6,"text":"Ktoś: !pogoda Tomaszów Lubelski"}))
        await self.b.receive(SimpleNamespace(payload={"channel_idx":6,"text":"Ktoś: !rcb"}))
        self.assertEqual(self.b.queue.qsize(),2)
        self.assertEqual(self.b.queue.get_nowait().command,"!test")
        self.assertEqual(self.b.queue.get_nowait().command,"!pogoda tomaszow")
        await self.b.send(self.mc,"alert","key",route=r)
        self.mc.commands.send_chan_msg.assert_not_awaited()

    async def test_edit_test_channel_weather_only_no_radio_write(self):
        old=next(r for r in self.b.routes if r.name=="#test")
        self.b.queue.put_nowait(QueuedCommand(old,"!test",{},"test"))
        self.p.detach();self.b.diag.connected=False
        result=await self.p.channel_request(dict(kind="edit",index=old.index,name=old.name,policy="manual",commands=True,command_keys=["!pogoda","!prognoza","!pomoc"],confirm=True))
        self.assertTrue(result["ok"]);self.assertEqual(result["kind"],"channel_edit")
        r=next(r for r in self.cfg.routes() if r.name=="#test")
        self.assertEqual(r.policy,"manual")
        self.assertTrue(command_allowed(r,"!prognoza lublin"))
        self.assertFalse(command_allowed(r,"!test"))
        self.assertNotIn("!test",await self.b.reply("!pomoc",r))
        self.assertEqual(self.b.queue.qsize(),0)
        self.mc.commands.set_channel.assert_not_awaited()
        self.mc.commands.get_channel.assert_not_awaited()

    async def test_legacy_policy_and_exact_selection_after_restart(self):
        base=self.cfg.routes()
        self.assertTrue(command_allowed(base[0],"!test"))
        self.assertFalse(command_allowed(base[1],"!test"))
        save_routes(self.cfg.state_dir,base,self.cfg.base_routes())
        self.assertEqual(self.cfg.routes(),base)
        r=base[1]
        await self.p.channel_request(dict(kind="edit",index=r.index,name=r.name,policy="local",commands=False,command_keys=[],confirm=True))
        after=self.cfg.routes()
        self.assertEqual(after[1].command_keys,())
        self.assertEqual(command_catalog(after[1]),[])
        self.assertEqual(after[0],base[0])
        self.assertEqual(after[2],base[2])
        self.assertEqual(json.loads((self.cfg.state_dir/"web-routes.json").read_text())["routes"][1]["command_keys"],[])

    async def test_validation_emergency_slot_and_unknown_commands(self):
        for keys in (["!fake"],["!test","!test"],["!test arg"],"!test",[{}]):
            with self.assertRaises(ValueError):
                add_spec(dict(kind="add",index=6,name="#nowy",policy="manual",commands=True,command_keys=keys,confirm=True))
        for params in ({"index":39},{"name":"#inna"},{"policy":"emergency"},{"commands":False}):
            with self.assertRaises(ValueError):
                await self.p.channel_request(dict(dict(kind="edit",index=1,name="#alertylubelskie",policy="manual",commands=True,command_keys=["!test"],confirm=True),**params))
        self.b.routes.append(Route(3,"#emergency","emergency",False))
        with self.assertRaises(ValueError):
            await self.p.channel_request(dict(kind="edit",index=3,name="#emergency",policy="manual",commands=True,command_keys=["!test"],confirm=True))

    async def test_any_regular_name_can_use_diagnostics(self):
        for name in ("#test","#nowy","#lublin"):
            spec=add_spec(dict(index=6,name=name,policy="all",commands=True,command_keys=["!test","!rcb"],confirm=True))
            r=Route(*spec)
            self.assertTrue(command_allowed(r,"!test"))
            self.assertTrue(command_allowed(r,"!rcb"))
        self.assertEqual(tuple(x[2] for x in COMMAND_CATALOG),COMMAND_KEYS)
        s=await self.p.snapshot()
        self.assertEqual(len(s["command_options"]),16)
        self.assertEqual(len(s["channels"][0]["available_commands"]),16)
