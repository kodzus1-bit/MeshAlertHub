import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot, radio_usb
from meshcore import EventType

def p(device, label="", vid=None, serial="", interface=""):
    return SimpleNamespace(device=device,product=label,manufacturer="",description="",interface=interface,vid=vid,serial_number=serial)
def companion(valid=True):
    return SimpleNamespace(commands=SimpleNamespace(get_channel=AsyncMock(return_value=SimpleNamespace(
        type=EventType.CHANNEL_INFO if valid else EventType.ERROR,payload={"channel_name":"Public"}))),disconnect=AsyncMock())
class Discovery(unittest.TestCase):
    def test_known_boards_both_tty_types(self):
        for device,name,vid in [("/dev/ttyACM0","XIAO",0x2886),("/dev/ttyUSB0","Heltec V3",0x10C4),("/dev/ttyACM3","RAK4631",0x239A),("/dev/ttyUSB2","LilyGo T-Beam",0x10C4)]:
            self.assertEqual(radio_usb.candidate_ports([p(device,name,vid)]),[device])
    def test_modem_ignored_even_matching_brand(self):
        ports=[p("/dev/ttyUSB0","Quectel LTE Modem",0x2C7C),p("/dev/ttyACM1","Modem",0x2886),p("/dev/ttyUSB2","CP2102",0x10C4),p("/dev/ttyS0","XIAO")]
        self.assertEqual(radio_usb.candidate_ports(ports),["/dev/ttyUSB2"])
    def test_generic_opt_out_and_ambiguous(self):
        a,b=p("/dev/ttyUSB0","CP2102",0x10C4),p("/dev/ttyUSB1","CH340",0x1A86)
        with self.assertRaises(RuntimeError):radio_usb.candidate_ports([a],scan_generic=False)
        with self.assertRaisesRegex(RuntimeError,"ogolnych"):radio_usb.candidate_ports([a,b])
    def test_branded_preferred(self):
        self.assertEqual(radio_usb.candidate_ports([p("/dev/ttyACM2","Seeed"),p("/dev/ttyUSB0","FTDI",0x0403)]),["/dev/ttyACM2"])
    def test_serial_explicit(self):
        a,b=p("/dev/ttyUSB0","CP2102",0x10C4,"a"),p("/dev/ttyUSB1","CP2102",0x10C4,"b")
        self.assertEqual(radio_usb.candidate_ports([a,b],"b",False),["/dev/ttyUSB1"])
        with self.assertRaises(RuntimeError):radio_usb.candidate_ports([a,p("/dev/ttyUSB3",serial="a")],"a")
    def test_unknown_not_scanned(self):
        with self.assertRaises(RuntimeError):radio_usb.candidate_ports([p("/dev/ttyUSB0","Unknown",0xFFFFFFFF)])
    def test_env_control(self):
        with patch.dict("os.environ",{"RADIO_SCAN_GENERIC":"0"},clear=True):
            self.assertFalse(bot.Config.from_env().scan_generic)

class Probes(unittest.IsolatedAsyncioTestCase):
    async def test_real_probe_checks_protocol_and_closes_failure(self):
        a,b=companion(False),companion(True)
        with patch("meshcore.MeshCore.create_serial",new=AsyncMock(side_effect=[a,b])):
            self.assertIsNone(await radio_usb.probe("/dev/ttyUSB0"))
            self.assertIs(await radio_usb.probe("/dev/ttyUSB1"),b)
        a.disconnect.assert_awaited_once()
        b.disconnect.assert_not_awaited()
        b.commands.get_channel.assert_awaited_once_with(0)

    async def test_two_candidates_one_valid(self):
        a=companion()
        with patch("serial.tools.list_ports.comports",return_value=[p("/dev/ttyACM0","XIAO"),p("/dev/ttyUSB0","Heltec")]),patch("radio_usb.probe",new=AsyncMock(side_effect=[None,a])) as probe:
            mc,port=await radio_usb.connect_radio(bot.Config())
        self.assertIs(mc,a);self.assertEqual(port,"/dev/ttyUSB0")
        self.assertEqual(probe.await_count,2);a.disconnect.assert_not_awaited()
    async def test_two_valid_fail_closed(self):
        a,b=companion(),companion()
        with patch("serial.tools.list_ports.comports",return_value=[p("/dev/ttyACM0","XIAO"),p("/dev/ttyUSB0","Heltec")]),patch("radio_usb.probe",new=AsyncMock(side_effect=[a,b])):
            with self.assertRaisesRegex(RuntimeError,"wiecej niz jedno"):await radio_usb.connect_radio(bot.Config())
        a.disconnect.assert_awaited_once();b.disconnect.assert_awaited_once()
    async def test_generic_modem_not_probed(self):
        a=companion()
        with patch("serial.tools.list_ports.comports",return_value=[p("/dev/ttyUSB0","GSM modem",0x10C4),p("/dev/ttyUSB1","CP2102",0x10C4)]),patch("radio_usb.probe",new=AsyncMock(return_value=a)) as probe:
            self.assertEqual((await radio_usb.connect_radio(bot.Config()))[1],"/dev/ttyUSB1")
        probe.assert_awaited_once_with("/dev/ttyUSB1")
    async def test_explicit_path_does_not_scan(self):
        a=companion()
        with tempfile.TemporaryDirectory() as d:
            port=str(Path(d)/"port");Path(port).touch()
            with patch("serial.tools.list_ports.comports",side_effect=AssertionError),patch("radio_usb.probe",new=AsyncMock(return_value=a)) as probe:
                self.assertEqual((await radio_usb.connect_radio(bot.Config(port=port)))[1],port)
            probe.assert_awaited_once_with(port)

    async def test_reconnect_different_identity_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d)))
            b.radio_identity="first"
            mc=SimpleNamespace(self_info={"public_key":"second"},commands=SimpleNamespace(get_channel=AsyncMock(return_value=SimpleNamespace(type=EventType.CHANNEL_INFO,payload={"channel_name":"#alertylubelskie"}))),disconnect=AsyncMock())
            try:
                with patch("bot.connect_radio",new=AsyncMock(return_value=(mc,"/dev/ttyUSB1"))):
                    with self.assertRaisesRegex(RuntimeError,"Inna tozsamosc"):await b.session()
                mc.disconnect.assert_awaited_once()
            finally:b.store.close()
