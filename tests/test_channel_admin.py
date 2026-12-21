import asyncio
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from meshcore import EventType
from bot import Bot,Config,Route,QueuedCommand
from channel_admin import add_spec,load_routes

def ev(t,p=None):return SimpleNamespace(type=t,payload=p or {})
def slot(i,name):
    return ev(EventType.CHANNEL_INFO,{"channel_idx":i,"channel_name":name,"channel_secret":hashlib.sha256(name.encode()).digest()[:16]})

class Admin(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.cfg=Config(state_dir=Path(self.temp.name),dry=False)
        self.bot=Bot(self.cfg)
        self.p=self.bot.panel
        self.mc=SimpleNamespace(is_connected=True,self_info={},commands=SimpleNamespace(
            get_channel=AsyncMock(),set_channel=AsyncMock(return_value=ev(EventType.OK)),send_chan_msg=AsyncMock(return_value=ev(EventType.OK))))
        self.p.attach(self.mc,"/dev/ttyACM0")
        self.bot.diag.connected=True
    async def asyncTearDown(self):
        self.bot.store.close()
        self.temp.cleanup()
    async def test_add_new_hashtag_persists(self):
        self.mc.commands.get_channel.side_effect=[slot(6,""),slot(6,"#testy")]
        await self.p.channel_request(dict(kind="add",index=6,name="#testy",policy="manual",commands=False,confirm=True))
        await self.p.change(self.mc)
        self.mc.commands.set_channel.assert_awaited_once_with(6,"#testy")
        self.assertIn(Route(6,"#testy","manual",False),self.cfg.routes())
        self.assertIn(Route(6,"#testy","manual",False),self.bot.routes)
    async def test_existing_channel_never_overwritten(self):
        self.mc.commands.get_channel.return_value=slot(4,"#inne")
        await self.p.channel_request(dict(kind="add",index=4,name="#lublin",policy="all",commands=True,confirm=True))
        await self.p.change(self.mc)
        self.mc.commands.set_channel.assert_not_awaited()
        self.assertEqual(len(self.cfg.routes()),1)
        self.assertTrue(self.p.job["state"].startswith("niepotwierdzona"))
    async def test_existing_matching_channel_activate(self):
        self.mc.commands.get_channel.return_value=slot(4,"#lublin")
        await self.p.channel_request(dict(kind="add",index=4,name="#lublin",policy="local",commands=True,confirm=True))
        await self.p.change(self.mc)
        self.mc.commands.set_channel.assert_not_awaited()
        self.assertIn(Route(4,"#lublin","local",True),self.cfg.routes())
    async def test_incorrect_hashtag_key_not_enabled(self):
        reply=slot(4,"#lublin");reply.payload["channel_secret"]=b"x"*16
        self.mc.commands.get_channel.return_value=reply
        await self.p.channel_request(dict(kind="add",index=4,name="#lublin",policy="all",commands=True,confirm=True))
        await self.p.change(self.mc)
        self.assertEqual(len(self.bot.routes),1)
    async def test_remove_offline_cancel_and_persist_empty(self):
        r=self.bot.routes[0]
        self.bot.queue.put_nowait(QueuedCommand(r,"!ping",{},"test"))
        await self.p.manual_request(dict(index=r.index,text="komunikat testowy",confirm=True))
        self.p.mc=None;self.bot.diag.connected=False
        await self.p.channel_request(dict(kind="remove",index=r.index,confirm=True))
        self.assertEqual(self.cfg.routes(),[])
        self.assertEqual(self.bot.queue_depth(),0)
        self.assertEqual(len(self.p.manual_queue),0)
        self.mc.commands.set_channel.assert_not_awaited()
        self.assertEqual(await self.bot.send(self.mc,"text"),0)
    async def test_manual_send_and_global_gap(self):
        self.bot.last_tx=-99999
        await self.p.manual_request(dict(index=1,text="własny komunikat",confirm=True))
        task=asyncio.create_task(self.p.manual_loop(self.mc))
        await asyncio.sleep(.1)
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        self.mc.commands.send_chan_msg.assert_awaited_once_with(1,"[INFO operatora] własny komunikat")
        self.assertEqual(self.p.manual_history[-1]["state"],"radio przyjęło")
        self.assertEqual(self.bot.diag.tx[1],1)
    async def test_manual_guard_and_queue_limit(self):
        for i in range(20):await self.p.manual_request(dict(index=1,text="tekst",confirm=True))
        with self.assertRaises(ValueError):await self.p.manual_request(dict(index=1,text="tekst",confirm=True))
        self.p.detach()
        self.assertFalse(self.p.manual_queue)
    async def test_emergency_manual_and_invalid_input_blocked(self):
        self.bot.routes.append(Route(3,"#emergency","emergency",False))
        for params in ({"index":3},{"index":9},{"text":""},{"text":"ż"*200},{"confirm":False}):
            with self.assertRaises(ValueError):await self.p.manual_request(dict(dict(index=1,text="tekst",confirm=True),**params))
    async def test_scan_no_keys_snapshot(self):
        self.mc.commands.send_device_query=AsyncMock(return_value=ev(EventType.DEVICE_INFO,{"max_channels":2}))
        self.mc.commands.get_channel.side_effect=[slot(0,"Public"),slot(1,"#alertylubelskie")]
        await self.p.channel_request(dict(kind="scan",confirm=True));await self.p.change(self.mc)
        data=await self.p.snapshot()
        self.assertEqual(data["slots"],[{"index":0,"name":"Public"},{"index":1,"name":"#alertylubelskie"}])
        self.assertNotIn("channel_secret",str(data))
    async def test_manual_policy_does_not_send_alerts(self):
        route=Route(6,"#manual","manual",False)
        self.bot.update_routes([route])
        self.assertEqual(await self.bot.send(self.mc,"alert",key="id",route=route),None)
        self.mc.commands.send_chan_msg.assert_not_awaited()
    def test_validate_add_reserved_and_case(self):
        for params in ({"name":"#Emergency"},{"name":"#Testy"},{"policy":"emergency"},{"commands":"true"},{"index":True}):
            with self.assertRaises(ValueError):add_spec(dict(dict(index=6,name="#testy",policy="manual",commands=False,confirm=True),**params))
