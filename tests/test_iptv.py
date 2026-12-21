import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from iptv import IPTVStore,parse_playlist,validated_url,resolve_public,fetch_public_playlist,global_address,MAX_BYTES
from setup_internet import render_site,ADMIN_PATHS,PUBLIC_FILES
import test_gateway_mfa as fixture

M3U='#EXTM3U\n#EXTINF:-1 tvg-name="News" group-title="Polska, lokalna",Lublin TV\nhttps://media.example/live.m3u8\n#EXTINF:-1 group-title="Sport",Sport One\nhttps://media.example/direct.ts\nhttps://media.example/direct.ts\nfile:///etc/passwd\n'
def dns(*addresses):
    return [(socket.AF_INET if ":" not in a else socket.AF_INET6,socket.SOCK_STREAM,6,"",(a,443)) for a in addresses]

class IPTVTests(unittest.TestCase):
    def test_parse_names_groups_duplicates_protocols(self):
        items,skipped=parse_playlist(M3U)
        self.assertEqual(len(items),2);self.assertEqual(skipped,1)
        self.assertEqual(items[0]["name"],"Lublin TV");self.assertEqual(items[0]["group"],"Polska, lokalna")
        self.assertEqual([x["kind"] for x in items],["hls","ts"])
        self.assertEqual(parse_playlist("https://media.example/live.m3u8\n")[0][0]["kind"],"hls")
        with self.assertRaises(ValueError):parse_playlist("<html>login required</html>")
    def test_relative_and_hls_manifest(self):
        items,_=parse_playlist("#EXTM3U\n#EXTINF:-1,Example\n../stream.m3u8","https://example.org/a/playlist.m3u")
        self.assertEqual(items[0]["url"],"https://example.org/stream.m3u8")
        items,_=parse_playlist("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nsegment.ts","https://example.org/master.m3u8")
        self.assertEqual(len(items),1);self.assertEqual(items[0]["kind"],"hls")
        with self.assertRaises(ValueError):parse_playlist("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nsegment.ts")
    def test_url_validation(self):
        for u in ["file:///etc/passwd","javascript:alert(1)","https://user:pass@host/","http://host:99999","http://host\\evil","http://host/a\r\n"]:
            with self.subTest(u=u),self.assertRaises(ValueError):validated_url(u)
        self.assertEqual(validated_url("https://HOST.example/path?user=x&password=y"),"https://host.example/path?user=x&password=y")
    def test_private_and_rebinding_dns(self):
        for addr in ["127.0.0.1","10.0.0.17","169.254.169.254","::1","fc00::9","::ffff:127.0.0.1","100.64.0.1","224.1.1.1","64:ff9b::7f00:1"]:
            self.assertFalse(global_address(addr),addr)
        for addresses in [["127.0.0.1"],["8.8.8.8","10.0.0.17"]]:
            with patch("iptv.socket.getaddrinfo",return_value=dns(*addresses)):
                with self.assertRaises(ValueError):resolve_public("example.test",443)
        with patch("iptv.socket.getaddrinfo",return_value=dns("8.8.8.8")):
            self.assertEqual(resolve_public("example.test",443),["8.8.8.8"])
            with self.assertRaises(ValueError):resolve_public("example.test",443,["8.8.8.8"])
    def test_pinned_https_and_redirect_denied(self):
        response=Mock(status=302);response.getheader.side_effect=lambda name,*a:"https://127.0.0.1/secret" if name=="Location" else None
        conn=Mock();conn.getresponse.return_value=response
        with patch("iptv.socket.getaddrinfo",side_effect=[dns("8.8.8.8"),dns("127.0.0.1")]),patch("iptv.PinnedHTTPS",return_value=conn) as cls:
            with self.assertRaises(ValueError):fetch_public_playlist("https://example.org/list.m3u")
            self.assertEqual(cls.call_count,1);self.assertEqual(cls.call_args.args[2],"8.8.8.8")
            self.assertEqual(conn.request.call_args.args[:2],("GET","/list.m3u"))
            conn.close.assert_called_once()
    def test_fetch_bounded_public(self):
        response=Mock(status=200);response.getheader.side_effect=lambda key,default=None:"identity" if key=="Content-Encoding" else default
        response.read1.side_effect=[M3U.encode(),b""]
        conn=Mock();conn.getresponse.return_value=response
        with patch("iptv.socket.getaddrinfo",return_value=dns("8.8.8.8")),patch("iptv.PinnedHTTPS",return_value=conn):
            text,base=fetch_public_playlist("https://example.org/list.m3u?token=hidden")
            self.assertEqual(text,M3U);self.assertTrue(base.endswith("?token=hidden"))
            response.getheader.side_effect=lambda key,default=None:str(MAX_BYTES+1) if key=="Content-Length" else default
            with self.assertRaises(ValueError):fetch_public_playlist("https://example.org/list.m3u")
    def test_persistence_permissions_and_invalid_keeps_list(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"iptv.json";store=IPTVStore(p)
            data=store.import_list({"source":"file","name":"Moja lista","text":M3U})
            self.assertEqual(data["name"],"Moja lista");self.assertEqual(IPTVStore(p).get(),data)
            self.assertEqual(p.stat().st_mode & 0o777,0o600)
            with self.assertRaises(ValueError):store.import_list({"source":"file","text":"bad"})
            self.assertEqual(store.get(),data)
            data=store.import_list({"source":"stream","name":"Test","url":"https://example.org/a.mp4"})
            self.assertEqual(data["channels"][0]["kind"],"native")
            self.assertEqual(store.clear()["channels"],[])
    def test_remote_refresh_keeps_url_private(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"iptv.json";store=IPTVStore(p)
            original="https://provider.example/list?secret=private-token"
            with patch("iptv.fetch_public_playlist",return_value=(M3U,"https://provider.example/list")),patch("iptv.time.monotonic",return_value=100):
                first=store.import_list({"source":"url","url":original,"name":"Telewizja"})
            self.assertTrue(first["can_refresh"]);self.assertNotIn("source_url",first)
            self.assertNotIn("private-token",json.dumps(store.get()))
            with patch("iptv.fetch_public_playlist",return_value=(M3U,"https://provider.example/list")) as fn,patch("iptv.time.monotonic",return_value=111):
                refreshed=store.import_list({"source":"refresh"})
                self.assertEqual(fn.call_args.args[0],original)
            self.assertEqual(refreshed["name"],"Telewizja")
            with patch("iptv.fetch_public_playlist",side_effect=ValueError("error")),patch("iptv.time.monotonic",return_value=122):
                with self.assertRaises(ValueError):store.import_list({"source":"refresh"})
            self.assertEqual(store.get(),refreshed)
    def test_private_nginx(self):
        s=render_site("8.8.8.8",8080,False,"a"*64,True,True)
        for path in ["/iptv","/api/iptv","/api/iptv/import","/api/iptv/clear","/assets/iptv.js","/assets/hls.min.js","/assets/mpegts.js"]:
            self.assertNotIn(path,ADMIN_PATHS);self.assertNotIn(path,PUBLIC_FILES);self.assertNotIn("location = "+path+" {",s)
        self.assertNotIn("client_max_body_size 5m",s);self.assertIn("media-src 'self' https: blob:",s)

class IPTVHttpTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixture.MfaHttpTests.asyncSetUp
    asyncTearDown=fixture.MfaHttpTests.asyncTearDown
    call=fixture.MfaHttpTests.call
    async def test_iptv_disabled_even_for_authenticated_admin(self):
        status,_,headers=await self.call("/api/setup",self.local,{"code":"b"*32,"password":fixture.PASSWORD,"confirm":fixture.PASSWORD})
        self.assertEqual(status,200)
        h=dict(self.local,Cookie=headers["Set-Cookie"].split(";")[0])
        for route in ["/iptv","/api/iptv","/assets/iptv.js","/assets/hls.min.js","/assets/mpegts.js"]:
            for headers in (self.h,h):
                self.assertEqual((await self.call(route,headers))[0],404)
        for route in ("/api/iptv/import","/api/iptv/clear"):
            self.assertEqual((await self.call(route,h,{"source":"file","text":M3U}))[0],404)
        self.assertFalse((self.p/"iptv.json").exists())
