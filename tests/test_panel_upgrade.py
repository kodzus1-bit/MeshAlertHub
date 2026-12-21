import asyncio
import hashlib
import json
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from bot import Bot,Config,Route
from meshcore import EventType

def event(t,p=None):return SimpleNamespace(type=t,payload=p or {})
def slot(i,name):
    return event(EventType.CHANNEL_INFO,{"channel_idx":i,"channel_name":name,"channel_secret":hashlib.sha256(name.encode()).digest()[:16]})

class ChannelProgress(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.bot=Bot(Config(state_dir=Path(self.tmp.name),dry=False,tx_gap=40))
        self.p=self.bot.panel
        self.mc=SimpleNamespace(is_connected=True,self_info={},commands=SimpleNamespace(
            set_channel=AsyncMock(return_value=event(EventType.OK)),get_channel=AsyncMock(),
            send_chan_msg=AsyncMock(return_value=event(EventType.OK))))
        self.p.attach(self.mc,"/dev/ttyACM0")
        self.bot.diag.connected=True
        self.spec=dict(kind="add",index=6,name="#extra",policy="manual",commands=False,confirm=True)

    async def asyncTearDown(self):
        self.bot.store.close()
        self.tmp.cleanup()

    async def test_stages_and_verified_success(self):
        stages=[]
        async def read(i):
            stages.append(self.p.job["progress"])
            return slot(i,"#extra" if self.mc.commands.set_channel.await_count else "")
        self.mc.commands.get_channel.side_effect=read
        r=await self.p.channel_request(self.spec)
        self.assertEqual(r["progress"],10)
        self.assertFalse(r["done"])
        self.assertIsNone(r["ok"])
        await self.p.change(self.mc)
        self.assertEqual(stages,[35,75])
        s=await self.p.snapshot()
        self.assertEqual(s["job"]["id"],r["id"])
        self.assertEqual(s["job"]["progress"],100)
        self.assertTrue(s["job"]["ok"])
        self.assertTrue(s["job"]["done"])
        self.assertIn(Route(6,"#extra","manual",False),self.bot.routes)
        removed=await self.p.channel_request(dict(kind="remove",index=6,confirm=True))
        self.assertTrue(removed["done"])
        self.assertTrue(removed["ok"])
        self.assertNotEqual(removed["id"],r["id"])

    async def test_error_visible_and_no_overwrite(self):
        self.mc.commands.get_channel.return_value=slot(6,"#inne")
        await self.p.channel_request(self.spec)
        await self.p.change(self.mc)
        self.assertTrue(self.p.job["done"])
        self.assertFalse(self.p.job["ok"])
        self.assertIn("Slot zajęty",self.p.job["detail"])
        self.mc.commands.set_channel.assert_not_awaited()

    async def test_disconnect_reports_finished_failure(self):
        await self.p.channel_request(self.spec)
        self.p.detach()
        self.assertTrue(self.p.job["done"])
        self.assertFalse(self.p.job["ok"])
        self.assertIn("przerwano",self.p.job["state"])

    async def test_channel_change_during_tx_gap(self):
        self.mc.commands.get_channel.side_effect=[slot(6,""),slot(6,"#extra")]
        self.bot.last_tx=time.monotonic()
        tx=asyncio.create_task(self.bot.send(self.mc,"test"))
        try:
            await asyncio.sleep(.02)
            self.assertTrue(self.bot.tx_lock.locked())
            self.assertFalse(self.bot.lock.locked())
            await self.p.channel_request(self.spec)
            await asyncio.wait_for(self.p.change(self.mc),1)
            self.assertTrue(self.p.job["ok"])
            self.mc.commands.send_chan_msg.assert_not_awaited()
        finally:
            tx.cancel()
            await asyncio.gather(tx,return_exceptions=True)

class PortHTTP(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.bot=Bot(Config(state_dir=Path(self.tmp.name),dry=True))
        self.p=self.bot.panel
        self.env=patch.dict(os.environ,{"WEB_ENABLED":"1","WEB_BIND":"127.0.0.1","WEB_PORT":"0","WEB_SETUP_CODE":"b"*32,"WEB_ALLOWED_NETWORKS":"127.0.0.0/8"})
        self.env.start()
        self.p.start()
        self.port=self.p.server.server_port
        self.headers={"Content-Type":"application/json","X-Panel-Request":"1"}
        status,body,h=await self.req("/api/setup",{"code":"b"*32,"password":"password-test-long","confirm":"password-test-long"})
        self.assertEqual(status,200)
        self.headers["Cookie"]=h["Set-Cookie"].split(";")[0]

    async def asyncTearDown(self):
        await self.p.close()
        self.bot.store.close()
        self.env.stop()
        self.tmp.cleanup()

    async def req(self,path,data=None,port=None,headers=None):
        def request():
            url=f"http://127.0.0.1:{port or self.port}"+path
            try:
                with urlopen(Request(url,data=json.dumps(data).encode() if data is not None else None,headers=self.headers if headers is None else headers),timeout=3) as r:
                    return r.status,r.read(),r.headers
            except HTTPError as e:return e.code,e.read(),e.headers
        return await asyncio.to_thread(request)

    async def test_auth_validation_and_busy_port(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));sock.listen()
            occupied=sock.getsockname()[1]
            data={"port":occupied,"confirm":True}
            self.assertEqual((await self.req("/api/web-port",data,headers={"Content-Type":"application/json","X-Panel-Request":"1"}))[0],401)
            self.assertEqual((await self.req("/api/web-port",data,headers=dict(self.headers,Origin="http://bad.example")))[0],403)
            status,body,_=await self.req("/api/web-port",data)
            self.assertEqual(status,400)
            self.assertIn("zajęty",json.loads(body)["error"])
            self.assertFalse(self.p.port_file.exists())
            for port in (0,80,65536,True,"8081",6000):
                self.assertEqual((await self.req("/api/web-port",{"port":port,"confirm":True}))[0],400)
            self.assertEqual((await self.req("/api/status"))[0],200)

    async def test_successful_switch_session_and_restart(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));new=sock.getsockname()[1]
        status,body,_=await self.req("/api/web-port",{"port":new,"confirm":True})
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body),{"port":new,"changed":True})
        await asyncio.to_thread(self.p.port_switch.join,3)
        self.assertEqual(self.p.server.server_port,new)
        self.assertEqual(self.p.port_file.read_text().strip(),str(new))
        status,body,_=await self.req("/api/status",port=new)
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["web_port"],new)
        self.assertEqual((await self.req("/api/status",port=new,headers={}))[0],401)
        with self.assertRaises(OSError):
            await asyncio.to_thread(socket.create_connection,("127.0.0.1",self.port),.3)
        await self.p.close()
        self.p.start()
        self.assertEqual(self.p.server.server_port,new)

    async def test_fallback_if_saved_port_occupied(self):
        await self.p.close()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));sock.listen()
            occupied=sock.getsockname()[1]
            self.p.port_file.write_text(str(occupied))
            self.p.start()
            self.assertNotEqual(self.p.server.server_port,occupied)
            self.assertIn("niedostępny",self.p.port_error)
