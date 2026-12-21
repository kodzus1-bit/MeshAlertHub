import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from tvheadend_source import TVH_BASE,TVH_PLAYLIST,stream_path,playlist_allowed,fetch_tvh_playlist,open_tvh
from tvheadend_relay import Session,TVHRelay,ffmpeg_args
from iptv import IPTVStore
from setup_internet import ADMIN_PATHS,PUBLIC_FILES,render_site
import test_gateway_mfa as fixture

PATH="/stream/channelid/123?profile=pass"
URL=TVH_BASE+PATH
M3U="#EXTM3U\n#EXTINF:-1,TV Test\n"+URL+"\n#EXTINF:-1,Inny\nhttp://192.168.88.40:9981/stream/channelid/123\n"

class TVHTests(unittest.TestCase):
    def test_exact_source(self):
        self.assertTrue(playlist_allowed(TVH_PLAYLIST))
        self.assertEqual(stream_path(URL),PATH)
        self.assertEqual(stream_path(TVH_BASE+"/stream/channel/"+"A"*32),"/stream/channel/"+"a"*32+"?profile=pass")
        for bad in [TVH_BASE+"/api/config",TVH_BASE+"/stream/channelid/1?profile=other",TVH_BASE+"/stream/channelid/1?profile=pass&ticket=abc",TVH_BASE+"/stream/channelid/4294967296",URL+"#a",URL.replace("192.168.88.39","192.168.88.40"),URL.replace("http:","https:"),URL.replace("192.168.88.39","anything@192.168.88.39")]:
            self.assertIsNone(stream_path(bad),bad)
            self.assertFalse(playlist_allowed(bad))
    def test_no_redirect_or_other_path(self):
        with patch("tvheadend_source.http.client.HTTPConnection") as fn:
            fn.return_value.getresponse.return_value.status=302
            with self.assertRaisesRegex(ValueError,"302"):open_tvh(PATH)
            fn.assert_called_once_with("192.168.88.39",9981,timeout=8)
            fn.reset_mock()
            with self.assertRaises(ValueError):open_tvh("/api/config")
            fn.assert_not_called()
    def test_fetch_playlist(self):
        c=Mock();r=Mock()
        r.read1.side_effect=[M3U.encode(),b""]
        with patch("tvheadend_source.open_tvh",return_value=(c,r)) as f:
            self.assertEqual(fetch_tvh_playlist(TVH_PLAYLIST),(M3U,TVH_PLAYLIST))
            f.assert_called_once_with("/playlist/channels")
            c.close.assert_called_once()
    def test_import_allowlisted_and_refresh(self):
        with tempfile.TemporaryDirectory() as t:
            s=IPTVStore(Path(t)/"iptv.json")
            with patch("iptv.fetch_tvh_playlist",return_value=(M3U,TVH_PLAYLIST)),patch("iptv.fetch_public_playlist") as public:
                d=s.import_list({"source":"url","url":TVH_PLAYLIST})
                self.assertEqual(len(d["channels"]),1)
                self.assertEqual(d["channels"][0]["kind"],"tvh")
                self.assertEqual(s.tvh_path(d["channels"][0]["id"]),PATH)
                self.assertTrue(d["can_refresh"])
                self.assertEqual(d["skipped"],1)
                s.last_fetch=-100
                self.assertEqual(s.import_list({"source":"refresh"})["channels"],d["channels"])
                public.assert_not_called()
            with self.assertRaises(ValueError):s.tvh_path("a"*24)
            s.last_fetch=-100
            with patch("iptv.fetch_tvh_playlist",return_value=(M3U.replace(URL,"http://127.0.0.1/secret"),TVH_PLAYLIST)):
                with self.assertRaises(ValueError):s.import_list({"source":"url","url":TVH_PLAYLIST})
            self.assertEqual(s.get()["channels"],d["channels"])
    def test_hls_owner_and_manifest(self):
        with tempfile.TemporaryDirectory() as t:
            relay=TVHRelay();s=Session("owner",PATH,"copy","ffmpeg");relay.current=s
            s.folder=Path(t);s.ready=True
            (s.folder/"index.m3u8").write_text("#EXTM3U\n#EXTINF:3,\nseg00000001.ts\n")
            (s.folder/"seg00000001.ts").write_bytes(b"test")
            mime,body=relay.media("owner",s.token,"index.m3u8")
            self.assertEqual(mime,"application/vnd.apple.mpegurl");self.assertIn(("/api/iptv/tvh/segment?token="+s.token+"&file=seg00000001.ts").encode(),body)
            self.assertEqual(relay.media("owner",s.token,"seg00000001.ts"),("video/mp2t",b"test"))
            with self.assertRaises(PermissionError):relay.media("other",s.token,"index.m3u8")
            with self.assertRaises(ValueError):relay.media("owner",s.token,"../iptv.json")
            (s.folder/"index.m3u8").write_text("#EXTM3U\nhttp://127.0.0.1/\n")
            with self.assertRaises(ValueError):relay.media("owner",s.token,"index.m3u8")
            relay.stop_owner("owner")
            self.assertTrue(relay.state("owner",s.token)["done"])
    def test_one_viewer(self):
        relay=TVHRelay(binary="ffmpeg")
        s=Mock(owner="A");s.thread.is_alive.return_value=True;s.expired.return_value=False;relay.current=s
        with self.assertRaisesRegex(ValueError,"Inne zalogowane"):relay.start("B",PATH,"copy")
        s.stop.assert_not_called()
        with self.assertRaises(ValueError):relay.start("B","/api/config","copy")
    def test_routes_private(self):
        rendered=render_site("8.8.8.8",8080,False,"a"*64,True,True)
        for action in ("state","manifest","segment","start","stop"):
            route="/api/iptv/tvh/"+action
            self.assertNotIn(route,ADMIN_PATHS);self.assertNotIn(route,PUBLIC_FILES)
            self.assertNotIn("location = "+route+" {",rendered)
    @unittest.skipUnless(shutil.which("ffmpeg"),"no FFmpeg")
    def test_real_ffmpeg_both_modes(self):
        binary=shutil.which("ffmpeg")
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            p=subprocess.run([binary,"-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=160x90:rate=10","-f","lavfi","-i","sine=frequency=1000:sample_rate=48000","-t","10","-c:v","libx264","-preset","ultrafast","-g","10","-c:a","mp2","-f","mpegts",str(root/"source.ts")],capture_output=True,timeout=30)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
            for mode in ("copy","h264"):
                folder=root/mode;folder.mkdir()
                p=subprocess.run(ffmpeg_args(binary,folder,mode),input=(root/"source.ts").read_bytes(),capture_output=True,timeout=45)
                self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
                manifest=(folder/"index.m3u8").read_text()
                self.assertIn("#EXTM3U",manifest);self.assertIn("seg000000",manifest)
                self.assertTrue(list(folder.glob("*.ts")))

    @unittest.skipUnless(shutil.which("ffmpeg"),"no FFmpeg")
    def test_worker_stream_and_cleanup(self):
        binary=shutil.which("ffmpeg")
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            p=subprocess.run([binary,"-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x180:rate=15","-t","30","-c:v","libx264","-preset","ultrafast","-g","15","-f","mpegts",str(root/"source.ts")],capture_output=True,timeout=30)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
            conn=Mock()
            class Source:
                def __init__(self):self.file=(root/"source.ts").open("rb")
                def read1(self,n):
                    time.sleep(.045)
                    chunk=self.file.read(min(n,16384))
                    if chunk:return chunk
                    # Keep connection alive with small MPEG-TS null packets after the fixture.
                    return (b"\x47\x1f\xff\x10"+b"\xff"*184)*16
                def close(self):self.file.close()
            relay=TVHRelay(temp_root=t,binary=binary)
            with patch("tvheadend_relay.open_tvh",return_value=(conn,Source())):
                state=relay.start("viewer",PATH,"copy")
                token=state["token"]
                try:
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        state=relay.state("viewer",token)
                        if state["ready"] or state["done"]:break
                        time.sleep(.1)
                    self.assertTrue(state["ready"],state)
                    mime,body=relay.media("viewer",token,"index.m3u8")
                    self.assertIn(b"/api/iptv/tvh/segment?",body)
                    f=next(line.split(b"&file=")[1].decode() for line in body.splitlines() if b"&file=" in line)
                    self.assertTrue(relay.media("viewer",token,f)[1].startswith(b"\x47"))
                finally:relay.stop_all(join=True)
                self.assertFalse(relay.current.thread.is_alive())
                self.assertFalse(relay.current.folder.exists())
                conn.close.assert_called_once()

class TVHHttpTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixture.MfaHttpTests.asyncSetUp
    asyncTearDown=fixture.MfaHttpTests.asyncTearDown
    call=fixture.MfaHttpTests.call
    async def test_tvh_disabled_for_all_sessions(self):
        status,_,headers=await self.call("/api/setup",self.local,{"code":"b"*32,"password":fixture.PASSWORD,"confirm":fixture.PASSWORD})
        self.assertEqual(status,200)
        local=dict(self.local,Cookie=headers["Set-Cookie"].split(";")[0])
        status,_,headers=await self.call("/api/login",self.h,{"password":fixture.PASSWORD,"otp":fixture.otp(fixture.SEED,int(time.time()//30))})
        self.assertEqual(status,200)
        remote=dict(self.h,Cookie=fixture.cookies(headers.get_all("Set-Cookie")))
        with patch.object(self.panel.tvh,"start") as start:
            for h in (self.h,local,remote):
                for action in ("state","manifest","segment"):
                    self.assertEqual((await self.call("/api/iptv/tvh/"+action+"?token="+"a"*32,h))[0],404)
                self.assertEqual((await self.call("/api/iptv/tvh/start",h,{"id":"a"*24}))[0],404)
                self.assertEqual((await self.call("/api/iptv/tvh/stop",h,{"token":"a"*32}))[0],404)
            start.assert_not_called()
