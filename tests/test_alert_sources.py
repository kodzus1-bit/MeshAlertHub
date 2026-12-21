import asyncio
import json
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch,Mock
from bot import Bot,Config,now,Alert
from alert_sources import SourceCatalog,BUILTIN,parse_custom,fetch_custom,validate_url,public_ip

def sample(teryt=None):
    t=now()
    return {"teryt":teryt or ["0663"],"issued":(t-timedelta(minutes=2)).isoformat(),
            "expires":(t+timedelta(hours=1)).isoformat(),"title":"Komunikat","text":"Treść"}

class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.cfg=Config(state_dir=Path(self.temp.name),rso=False,sms=True)
    def tearDown(self):self.temp.cleanup()
    def test_persistence(self):
        c=SourceCatalog(self.cfg)
        self.assertFalse(c.enabled("RSO"));self.assertTrue(c.enabled("SMS"))
        c.change({"kind":"toggle","id":"IMGW-M","enabled":False})
        key=c.change({"kind":"add","name":"Lokalne","url":"https://example.org/alerts","format":"json"})
        self.assertFalse(c.enabled(key))
        c.change({"kind":"toggle","id":key,"enabled":True})
        restored=SourceCatalog(self.cfg)
        self.assertTrue(restored.enabled(key));self.assertFalse(restored.enabled("IMGW-M"))
        restored.change({"kind":"delete","id":key})
        self.assertNotIn(key,SourceCatalog(self.cfg).data)
        with self.assertRaises(ValueError):restored.change({"kind":"delete","id":"IMGW-M"})
    def test_invalid_config_and_name(self):
        c=SourceCatalog(self.cfg)
        with self.assertRaises(ValueError):c.change({"kind":"toggle","id":"RSO","enabled":1})
        c.path.write_text("invalid")
        self.assertTrue(all(not r["enabled"] for r in SourceCatalog(self.cfg).data.values()))
    def test_network_policy(self):
        for url in ["http://example.org","https://127.0.0.1/","https://[::1]/","https://a.example:8080/","https://user@a.example","https://a.example/#a","https://a.example/ x","file:///etc/passwd"]:
            with self.subTest(url=url),self.assertRaises(ValueError):validate_url(url)
        for ip in ["127.0.0.1","10.0.0.1","169.254.169.254","100.64.0.1","::1","fc00::1","::ffff:8.8.8.8","224.2.2.2","64:ff9b::a00:1"]:
            self.assertFalse(public_ip(ip),ip)
        self.assertTrue(public_ip("8.8.8.8"))
        with patch("alert_sources.socket.getaddrinfo",return_value=[(0,0,0,"",("127.0.0.1",443))]),patch("alert_sources.PinnedHTTPS") as conn:
            with self.assertRaises(ValueError):fetch_custom("https://a.example/")
            conn.assert_not_called()
    def test_pin_no_redirect(self):
        with patch("alert_sources.socket.getaddrinfo",return_value=[(0,0,0,"",("8.8.8.8",443))]),patch("alert_sources.PinnedHTTPS") as conn:
            conn.return_value.getresponse.return_value.status=302
            with self.assertRaises(ValueError):fetch_custom("https://a.example/alert")
            conn.assert_called_once_with("a.example","8.8.8.8")
            conn.return_value.close.assert_called_once()
    def test_json_filter_dedup_validity(self):
        good=sample();old=sample();old["expires"]=(now()-timedelta(minutes=1)).isoformat()
        result=parse_custom(json.dumps([good,good,sample(["14"]),old]).encode(),"json","Moje")
        self.assertEqual(len(result),1);self.assertEqual(result[0].area,"Lublin");self.assertEqual(result[0].source,"Własne: Moje")
        self.assertEqual(parse_custom(json.dumps([sample(["06"])]).encode(),"json","Moje")[0].area,"woj. lubelskie")
    def test_xml_filter_and_dtd(self):
        data=sample(["0618"])
        xml=f'<alerts><alert><teryt><code>0618</code></teryt><issued>{data["issued"]}</issued><expires>{data["expires"]}</expires><title>Komunikat</title><text>Treść</text></alert></alerts>'
        self.assertEqual(parse_custom(xml.encode(),"xml","Moje")[0].area,"pow. tomaszowski")
        with self.assertRaises(ValueError):parse_custom(b'<!DOCTYPE alerts><alerts/>',"xml","Moje")
        with self.assertRaises(ValueError):parse_custom(b'{}',"json","Moje")

class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.b=Bot(Config(state_dir=Path(self.tmp.name),rso=False,rcb=False,sms=False))
        for key in BUILTIN:
            if key!="IMGW-M":self.b.change_source({"kind":"toggle","id":key,"enabled":False})
    async def asyncTearDown(self):
        await self.b.panel.close();self.b.store.close();self.tmp.cleanup()
    async def test_imgw_no_warnings_clears_stale_snapshot_and_error(self):
        b=self.b;t=now()
        b.snap["IMGW-M"]=[Alert("IMGW-M","Lublin","test",t,t+timedelta(hours=1),"tekst")]
        b.updated["IMGW-M"]=t-timedelta(minutes=1)
        b.failed_sources.add("IMGW-M")
        with patch("bot.fetch",return_value={"message":"Brak ostrzeżeń meteorologicznych"}):
            await b.refresh()
        self.assertEqual(b.snap["IMGW-M"],[])
        self.assertNotIn("IMGW-M",b.failed_sources)
        self.assertGreaterEqual(b.updated["IMGW-M"],t)
        self.assertEqual(b.known(),[])
        with patch("bot.fetch",return_value={"message":"Błąd serwera"}):
            await b.refresh()
        self.assertIn("IMGW-M",b.failed_sources)
    async def test_toggle_hides_cache_and_stops_fetch(self):
        b=self.b;t=now();a=Alert("IMGW-M","Lublin","test",t,t+timedelta(hours=1),"tekst")
        b.snap["IMGW-M"]=[a];b.updated["IMGW-M"]=t
        self.assertEqual(b.known(),[a])
        r=await b.panel.source_request({"kind":"toggle","id":"IMGW-M","enabled":False})
        self.assertFalse(r["enabled"]);self.assertEqual(b.known(),[])
        with patch("bot.fetch") as f:await b.refresh();f.assert_not_called()
        s=await b.panel.snapshot();self.assertFalse(next(x for x in s["sources"] if x["id"]=="IMGW-M")["enabled"])
    async def test_discard_inflight(self):
        started=threading.Event();release=threading.Event()
        def fetch(url):
            started.set();release.wait(3);return []
        with patch("bot.fetch",side_effect=fetch):
            task=asyncio.create_task(self.b.refresh())
            self.assertTrue(await asyncio.to_thread(started.wait,2))
            self.b.change_source({"kind":"toggle","id":"IMGW-M","enabled":False})
            self.b.change_source({"kind":"toggle","id":"IMGW-M","enabled":True})
            release.set();await task
        self.assertNotIn("IMGW-M",self.b.snap)
        await asyncio.wait_for(self.b.wait_source_poll(),.1)
    async def test_custom_source_disabled_until_enabled(self):
        b=self.b;b.change_source({"kind":"toggle","id":"IMGW-M","enabled":False})
        key=b.change_source({"kind":"add","name":"Moje","url":"https://example.org/alert","format":"json"})
        with patch("bot.get_custom",return_value=[]) as f:
            await b.refresh();f.assert_not_called()
            b.change_source({"kind":"toggle","id":key,"enabled":True})
            await b.refresh();f.assert_called_once()
        self.assertIn(key,b.updated)
