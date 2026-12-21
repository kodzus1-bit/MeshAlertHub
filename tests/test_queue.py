import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot
from meshcore import EventType

def event(name, cmd, channel=1, stamp=None, **extra):
    p={"text":f"{name}: {cmd}","channel_idx":channel,**extra}
    if stamp is not None:p["sender_timestamp"]=stamp
    return SimpleNamespace(payload=p)

class QueueTests(unittest.IsolatedAsyncioTestCase):
    def make_bot(self,d,**kw):
        cfg=bot.Config(state_dir=Path(d),multi=True,test_enabled=True,emergency=True,**kw)
        return bot.Bot(cfg)

    async def test_ten_simultaneous_fifo_and_correct_channel(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d,cmd_gap=0,tx_gap=0)
            try:
                cmds=[("test",5),("!pogoda tomaszów",1),("!status",4),("!ping",1),("!radio",5),
                      ("!rcb",4),("!imgw",1),("!trasa",5),("!prognoza zamość",4),("!uptime",1)]
                for i,(command,slot) in enumerate(cmds):
                    await b.receive(event(f"Osoba{i}",command,slot,1000,path_len=0))
                self.assertEqual(b.queue_depth(),10)
                b.reply=AsyncMock(return_value="OK")
                records=[]
                async def tx(mc,message,**kw):
                    if kw["start_part"]==0: records.append((message,kw["route"].index))
                    return 1
                b.send=AsyncMock(side_effect=tx)
                t=asyncio.create_task(b.command_loop(None))
                try:
                    await asyncio.wait_for(b.queue.join(),2)
                finally:
                    t.cancel()
                    await asyncio.gather(t,return_exceptions=True)
                self.assertEqual(len(records),10)
                for i,(message,slot) in enumerate(records):
                    self.assertTrue(message.startswith(f"@Osoba{i} | "), message)
                    self.assertEqual(slot,cmds[i][1])
                self.assertIn("Moja stacja MeshCore",records[0][0])
                self.assertEqual(b.queue_depth(),0)
                self.assertEqual(sum(b.diag.commands.values()),10)
            finally:b.store.close()

    async def test_legitimate_repeated_command_no_timestamp_not_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d)
            try:
                for _ in range(10):await b.receive(event("A","!ping"))
                self.assertEqual(b.queue_depth(),10)
            finally:b.store.close()

    async def test_dedup_scoped_to_packet_sender_timestamp_channel(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d)
            try:
                for e in [event("A","test",5,100),event("A","test",5,100,SNR=2),
                          event("B","test",5,100),event("A","test",1,100),event("A","test",5,101)]:
                    await b.receive(e)
                self.assertEqual(b.queue_depth(),4)
            finally:b.store.close()

    async def test_capacity_includes_active_and_reject_logs(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d,queue_limit=10)
            try:
                for i in range(10):await b.receive(event("A","!ping",stamp=100+i))
                b.active_command=await b.queue.get()
                with self.assertLogs("alertbot",level="WARNING") as logs:
                    await b.receive(event("B","!ping",stamp=111))
                self.assertIn("Kolejka pelna",logs.output[0])
                self.assertEqual(b.queue_depth(),10)
                self.assertEqual(b.diag.commands[1],10)
            finally:b.store.close()

    async def test_partial_reply_resumes_after_reconnect(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d,cmd_gap=0,tx_gap=0)
            try:
                await b.receive(event("A","!status",1,100))
                await b.receive(event("B","!status",4,101))
                b.reply=AsyncMock(return_value="x "*180)
                sent=[]
                async def tx(mc,message,**kw):
                    n=kw["start_part"]
                    sent.append((kw["route"].index,n))
                    if len(sent)==2:raise RuntimeError("USB gone")
                    return 1
                b.send=AsyncMock(side_effect=tx)
                with self.assertRaisesRegex(RuntimeError,"USB gone"):
                    await b.command_loop(None)
                self.assertEqual(b.active_command.next_part,1)
                self.assertEqual(b.queue_depth(),2)
                t=asyncio.create_task(b.command_loop(None))
                try:await asyncio.wait_for(b.queue.join(),2)
                finally:
                    t.cancel()
                    await asyncio.gather(t,return_exceptions=True)
                self.assertEqual(sent[:3],[(1,0),(1,1),(1,1)])
                self.assertEqual(sum(1 for r,n in sent if r==1 and n==0),1)
                self.assertEqual(b.reply.await_count,2)
                self.assertEqual(b.queue_depth(),0)
            finally:b.store.close()

    async def test_real_send_fragment_resume(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d,cmd_gap=0,tx_gap=0)
            try:
                mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock(return_value=SimpleNamespace(type=EventType.OK))))
                s="x "*200
                parts=bot.chunks(s)
                self.assertGreater(len(parts),1)
                self.assertEqual(await b.send(mc,s,route=b.routes[0],max_parts=1,start_part=1),1)
                mc.commands.send_chan_msg.assert_awaited_once_with(1,parts[1])
            finally:b.store.close()

    async def test_cooldown_occurs_after_reply_not_on_receive(self):
        with tempfile.TemporaryDirectory() as d:
            b=self.make_bot(d,cmd_gap=45,tx_gap=0)
            try:
                # Two commands received during the same instant are both accepted.
                await b.receive(event("A","!ping",stamp=100))
                await b.receive(event("B","!ping",stamp=101))
                self.assertEqual(b.queue_depth(),2)
                times=[]
                clock=[1000.0]
                async def sleep(seconds):
                    clock[0]+=seconds
                async def tx(mc,message,**kwargs):
                    times.append(clock[0])
                    return 1
                b.send=AsyncMock(side_effect=tx)
                # Mock only bot module references temporarily; directly process until queue empty.
                original_get=b.queue.get
                async def get():
                    if b.queue.empty():raise asyncio.CancelledError
                    return await original_get()
                b.queue.get=get
                with patch("bot.time",SimpleNamespace(monotonic=lambda:clock[0])),patch("bot.asyncio.sleep",side_effect=sleep):
                    with self.assertRaises(asyncio.CancelledError):await b.command_loop(None)
                self.assertEqual(times,[1000.0,1045.0])
            finally:b.store.close()

    def test_queue_config(self):
        with patch.dict("os.environ",{"CMD_QUEUE_LIMIT":"50"},clear=True):
            self.assertEqual(bot.Config.from_env().queue_limit,50)
        with patch.dict("os.environ",{"CMD_QUEUE_LIMIT":"9"},clear=True):
            with self.assertRaises(ValueError):bot.Config.from_env()
