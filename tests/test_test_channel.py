import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot, configure_channels
from diagnostics import COMMANDS
from meshcore import EventType

def config(d="."):
    return bot.Config(state_dir=Path(d),multi=True,emergency=True,test_enabled=True)
class TestPolicy(unittest.TestCase):
    def test_exact_case_insensitive(self):
        for text in ("test","Test","TEST","!TEST","Ja: test","Ja: Test","Ja:   TEST  "):
            self.assertEqual(bot.parse_command({"channel_idx":5,"text":text},5),"!test")
        for text in ("Ja: to jest test","Ja: test 123","Ja: test!","Ja: !test abc","Ja: TEST OK","Ja: Test: test"):
            self.assertIsNone(bot.parse_command({"channel_idx":5,"text":text},5))
    def test_route_matrix(self):
        for route in config().routes():
            for cmd in COMMANDS|{"!ping"}:
                self.assertEqual(bot.command_allowed(route,cmd),route.name in ("#test","#alertylubelskie"))
            for cmd in ("!status","!rcb","!pogoda"):
                self.assertEqual(bot.command_allowed(route,cmd),route.name in ("#lublin","#alertylubelskie"))
        self.assertFalse(bot.command_allowed(bot.Route(0,"Public","all",True),"!test"))
        self.assertFalse(bot.command_allowed(bot.Route(2,"#alertylubelskietest","all",True),"!test"))
    def test_test_route_no_alerts(self):
        route=next(r for r in config().routes() if r.name=="#test")
        self.assertFalse(bot.route_allows(route,None))
        self.assertFalse(route.policy=="all")
    def test_test_config_collision(self):
        from dataclasses import replace
        with self.assertRaises(ValueError):replace(config(),test_channel=4).routes()
        with self.assertRaises(ValueError):bot.Config(channel_name="#test").routes()
    def test_env_defaults(self):
        with patch.dict("os.environ",{"TEST_CHANNEL_ENABLED":"1","TEST_CHANNEL":"5"},clear=True):
            c=bot.Config.from_env()
            self.assertEqual(c.routes()[-1].name,"#test")
            self.assertEqual(c.routes()[-1].index,5)

class TestReceive(unittest.IsolatedAsyncioTestCase):
    async def test_plain_test_reply_only_on_two(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(config(d))
            try:
                for idx in (0,2,3,4,1,5):
                    with patch("bot.time.monotonic",return_value=1000+idx*100):
                        await b.receive(SimpleNamespace(payload={"channel_idx":idx,"text":"Ja: Test","path_len":0}))
                    if idx in (1,5):
                        msg=b.queue.get_nowait()
                        self.assertEqual(msg.route.index,idx)
                        self.assertEqual(msg.command,"!test")
                    else:
                        self.assertTrue(b.queue.empty())
            finally:b.store.close()
    async def test_help_channel_specific(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(config(d))
            try:
                main,local,emergency,test=b.routes
                self.assertIn("!test",await b.reply("!pomoc",main))
                self.assertNotIn("!test",await b.reply("!pomoc",local))
                self.assertIn("test/Test",await b.reply("!pomoc",test))
                self.assertNotIn("!rcb",await b.reply("!pomoc",test))
            finally:b.store.close()
    async def test_send_block_alert_to_test(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(config(d))
            try:
                mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock()))
                await b.send(mc,"alert","key",route=b.routes[-1])
                mc.commands.send_chan_msg.assert_not_awaited()
            finally:b.store.close()
    async def test_configure_no_overwrite(self):
        r=SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_name":"#inne"})
        mc=SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(return_value=r),set_channel=AsyncMock()),disconnect=AsyncMock())
        with patch("configure_channels.Config.from_env",return_value=config()),patch("configure_channels.connect_radio",new=AsyncMock(return_value=(mc,"/dev/ttyACM0"))),patch("sys.argv",["configure_channels.py","--test-only"]):
            with self.assertRaises(SystemExit): await configure_channels.main()
        mc.commands.get_channel.assert_awaited_once_with(5)
        mc.commands.set_channel.assert_not_awaited()
        mc.disconnect.assert_awaited_once()
    async def test_configure_blank(self):
        r=SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_name":""})
        mc=SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(return_value=r),set_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.OK))),disconnect=AsyncMock())
        with patch("configure_channels.Config.from_env",return_value=config()),patch("configure_channels.connect_radio",new=AsyncMock(return_value=(mc,"/dev/ttyACM0"))),patch("sys.argv",["configure_channels.py","--test-only"]):
            await configure_channels.main()
        mc.commands.set_channel.assert_awaited_once_with(5,"#test")
