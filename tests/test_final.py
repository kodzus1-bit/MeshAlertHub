import os
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot
from diagnostics import Diagnostics

class FinalTests(unittest.TestCase):
    def test_test_location_default_and_override(self):
        for payload in ({},{"path_len":0,"SNR":5,"RSSI":-90}):
            s=Diagnostics().answer("!test",5,payload)
            self.assertIn("Moja stacja MeshCore",s)
            self.assertIn("TEST OK",s)
        with patch.dict(os.environ,{"TEST_LOCATION":"Stacja testowa"},clear=True):
            c=bot.Config.from_env()
            self.assertIn("Stacja testowa",Diagnostics(c.test_location).answer("!test",1,{}))
        with patch.dict(os.environ,{"TEST_LOCATION":"\n"},clear=True):
            with self.assertRaises(ValueError): bot.Config.from_env()
    def test_city_variants_and_correct_coordinates(self):
        for text, expected in (("Tomaszów","tomaszow"),("tomaszow","tomaszow"),("Tomaszów Lubelski","tomaszow"),("Zamość","zamosc"),("Lublin","lublin")):
            for cmd in ("!pogoda","!prognoza"):
                command=bot.parse_command({"channel_idx":1,"text":f"Ja: {cmd} {text}"},1)
                self.assertEqual(command,f"{cmd} {expected}")
        requested=[]
        def fetcher(url, params):
            requested.append(params)
            return {"current":{"time":"2026-12-20T12:00","temperature_2m":4,"relative_humidity_2m":80,"wind_speed_10m":1,"precipitation":0}}
        result=bot.weather("tomaszow",fetcher=fetcher)
        self.assertIn("Tomaszów Lubelski",result)
        self.assertEqual((requested[0]["latitude"],requested[0]["longitude"]),(50.45,23.42))
