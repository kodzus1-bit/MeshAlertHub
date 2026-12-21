import asyncio
import inspect
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from meshcore import MeshCore,EventType
from bot import Config,Bot,Route,command_catalog,command_allowed,parse_command
from radio_usb import connect_radio,describe_usb
from radio_ble import connect_ble,validate_ble,scan_ble

ADDRESS="AA:BB:CC:DD:EE:FF"
def event(kind,payload=None):return SimpleNamespace(type=kind,payload=payload or {})
def mock_radio():
    return SimpleNamespace(is_connected=True,self_info={"name":"Test","public_key":"abc"},
        commands=SimpleNamespace(get_channel=AsyncMock(return_value=event(EventType.CHANNEL_INFO,{"channel_name":"Public"}))),disconnect=AsyncMock())

class BleTests(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_signature_and_explicit_transport(self):
        self.assertIn("pin",inspect.signature(MeshCore.create_ble).parameters)
        mc=mock_radio()
        cfg=Config(transport="ble",ble_address=ADDRESS.lower(),ble_pin="001234")
        with patch("meshcore.MeshCore.create_ble",new=AsyncMock(return_value=mc)) as create,patch("serial.tools.list_ports.comports",side_effect=AssertionError):
            self.assertEqual(await connect_radio(cfg),(mc,ADDRESS))
        create.assert_awaited_once_with(address=ADDRESS,pin="001234",auto_reconnect=False)
        mc.commands.get_channel.assert_awaited_once_with(0)
        mc.disconnect.assert_not_awaited()
    async def test_bad_protocol_disconnect(self):
        mc=mock_radio();mc.commands.get_channel.return_value=event(EventType.ERROR)
        with patch("meshcore.MeshCore.create_ble",new=AsyncMock(return_value=mc)):
            with self.assertRaises(RuntimeError):await connect_ble(Config(transport="ble",ble_address=ADDRESS))
        mc.disconnect.assert_awaited_once()
    async def test_no_fallback(self):
        with patch("meshcore.MeshCore.create_ble",new=AsyncMock(return_value=None)),patch("serial.tools.list_ports.comports",side_effect=AssertionError):
            with self.assertRaises(RuntimeError):await connect_radio(Config(transport="ble",ble_address=ADDRESS))
    async def test_scan_passive_discovery_only(self):
        result={ADDRESS:(SimpleNamespace(address=ADDRESS,name="MeshCore-XIAO"),SimpleNamespace(local_name=None,service_uuids=[],rssi=-80))}
        with patch("bleak.BleakScanner.discover",new=AsyncMock(return_value=result)),patch("meshcore.MeshCore.create_ble",side_effect=AssertionError):
            rows=await scan_ble()
        self.assertEqual(rows[0]["address"],ADDRESS)
        self.assertTrue(rows[0]["candidate"])
    def test_validate_mac_pin_and_default_usb(self):
        self.assertEqual(Config().transport,"usb")
        for a,p in (("", ""),("not-a-mac","123"),(ADDRESS,"seven"),(ADDRESS,"1234567")):
            with self.assertRaises(ValueError):validate_ble(a,p)
        validate_ble(ADDRESS,"")
        with patch.dict("os.environ",{"RADIO_TRANSPORT":"ble","BLE_ADDRESS":ADDRESS,"BLE_PIN":"001234"}):
            cfg=Config.from_env()
            self.assertEqual(cfg.ble_pin,"001234")
            self.assertNotIn("001234",repr(cfg))

class CatalogTests(unittest.IsolatedAsyncioTestCase):
    def test_catalog_matches_real_authorization(self):
        matrix=[
            (Route(1,"#alertylubelskie","all",True),16),
            (Route(4,"#lublin","local",True),8),
            (Route(5,"#test","test",True),9),
            (Route(6,"#zamosc","all",True),8),
            (Route(7,"#operator","manual",False),0),
            (Route(3,"#emergency","emergency",False),0),
            (Route(1,"#alertylubelskie","all",False),0)]
        for r,n in matrix:
            entries=command_catalog(r)
            self.assertEqual(len(entries),n)
            for e in entries:
                self.assertEqual(parse_command({"channel_idx":r.index,"text":e["key"]},r.index),e["key"])
                self.assertTrue(command_allowed(r,e["key"]))
    async def test_snapshot_reconnect_and_pin_not_exposed(self):
        with tempfile.TemporaryDirectory() as d:
            b=Bot(Config(state_dir=Path(d),dry=False,transport="ble",ble_address=ADDRESS,ble_pin="032145"))
            try:
                mc=mock_radio();b.diag.connected=True;b.panel.attach(mc,ADDRESS)
                s=await b.panel.snapshot()
                self.assertEqual(s["usb"]["transport"],"ble")
                self.assertTrue(s["usb"]["pairing_pin_configured"])
                self.assertNotIn("032145",json.dumps(s))
                self.assertEqual(len(s["channels"][0]["available_commands"]),16)
                self.assertIn("!rcb",await b.reply("!pomoc",b.routes[0]))
                await b.panel.usb_request({"kind":"reconnect","confirm":True})
                self.assertTrue(b.panel.reconnect_requested)
                with self.assertRaises(ValueError):await b.panel.manual_request({"index":1,"text":"test","confirm":True})
                with self.assertRaises(ValueError):await b.panel.usb_request({"kind":"reconnect","confirm":True})
                b.last_tx=-99999
                self.assertEqual(await b.send(mc,"Nie nadawaj",route=b.routes[0]),0)
                b.panel.detach();self.assertFalse(b.panel.reconnect_requested)
            finally:b.store.close()
    def test_describe_usb_does_not_open_ports(self):
        p=SimpleNamespace(device="/dev/ttyACM0",manufacturer="Seeed",description="XIAO",vid=0x2886,serial_number="1")
        with patch("serial.tools.list_ports.comports",return_value=[p]),patch("meshcore.MeshCore.create_serial",side_effect=AssertionError):
            rows=describe_usb(Config())
        self.assertEqual(rows[0]["kind"],"kandydat LoRa")
