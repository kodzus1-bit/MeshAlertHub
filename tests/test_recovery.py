import contextlib
import io
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import recovery as r

def put(root,name,content):
    p=root/name;p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(content)
    return p

def fixture(root):
    put(root,r.ENV,"STATE_DIR=/var/lib/mesh-alert-hub\nDRY_RUN=0\n")
    put(root,r.WEBENV,"WEB_GATEWAY_ENABLED=1\nWEB_GATEWAY_2FA=1\nWEB_GATEWAY_TOKEN=old-secret\nWEB_PORT=8080\n")
    put(root,r.PROGRAM+"/webpanel.py",'{"version":"2.20"}')
    put(root,r.PROGRAM+"/login.html","full source")
    put(root,r.STATE+"/web-auth.json","password hash")
    put(root,r.STATE+"/alerts.sqlite","test state")
    put(root,r.GW+"/clients.json",'{"pc":"old"}')
    put(root,r.DEVICE+"/mfa.json","old seed")
    put(root,r.DEVICE+"/device-ca.key","ca key")
    archive=r.LE+"/archive/"+r.LINEAGE+"/fullchain1.pem"
    put(root,archive,"certificate")
    live=root/r.LE/"live"/r.LINEAGE/"fullchain.pem";live.parent.mkdir(parents=True,exist_ok=True)
    live.symlink_to("../../archive/"+r.LINEAGE+"/fullchain1.pem")
    with contextlib.closing(sqlite3.connect(root/r.STATE/"web-security.sqlite3")) as db:
        db.executescript("CREATE TABLE devices(id TEXT);INSERT INTO devices VALUES('old');CREATE TABLE audit(ts INTEGER);INSERT INTO audit VALUES(123);")
        db.commit()

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)/"source";self.root.mkdir()
        self.stage=Path(self.temp.name)/"stage";self.stage.mkdir()
        fixture(self.root)
    def tearDown(self):self.temp.cleanup()
    def test_roundtrip(self):
        stream=io.BytesIO()
        r.make_archive(self.root,stream)
        stream.seek(0)
        m=r.unpack_archive(stream,self.stage)
        self.assertEqual(m["app_version"],"2.20")
        self.assertEqual((self.stage/"files"/r.STATE/"web-auth.json").read_text(),"password hash")
        self.assertEqual((self.stage/"files"/r.LE/"live"/r.LINEAGE/"fullchain.pem").read_text(),"certificate")
    def test_patch_version_backup_roundtrip(self):
        for ver in ("2.27.1","2.27.2","2.27.3","2.27.4","2.27.5","3.0.0"):
            with self.subTest(version=ver),tempfile.TemporaryDirectory() as stage:
                put(self.root,r.PROGRAM+"/webpanel.py",json.dumps({"version":ver}))
                self.assertEqual(r.app_version(self.root),ver)
                stream=io.BytesIO()
                r.make_archive(self.root,stream)
                stream.seek(0)
                self.assertEqual(r.unpack_archive(stream,Path(stage))["app_version"],ver)
    def test_reject_path_escape_and_special_types(self):
        for name,kind,link in [("../escape",tarfile.REGTYPE,""),("files/etc/shadow",tarfile.REGTYPE,""),("files/"+r.STATE+"/evil",tarfile.SYMTYPE,"/etc/passwd"),("files/"+r.STATE+"/pipe",tarfile.FIFOTYPE,""),("files/"+r.LE+"/live/"+r.LINEAGE+"/fullchain.pem",tarfile.SYMTYPE,"../../../../etc/passwd")]:
            with self.subTest(name=name):
                stream=io.BytesIO()
                with tarfile.open(fileobj=stream,mode="w:gz") as t:
                    i=tarfile.TarInfo(name);i.type=kind;i.linkname=link
                    t.addfile(i,io.BytesIO(b"") if kind==tarfile.REGTYPE else None)
                stream.seek(0)
                with self.assertRaises(ValueError):r.unpack_archive(stream,self.stage)
    def test_reject_custom_state(self):
        put(self.root,r.ENV,"STATE_DIR=/elsewhere\n")
        with self.assertRaises(ValueError):r.make_archive(self.root,io.BytesIO())
    def test_restore_safeguards_and_preserve_audit(self):
        stream=io.BytesIO()
        r.make_archive(self.root,stream);stream.seek(0)
        m=r.unpack_archive(stream,self.stage)
        dest=Path(self.temp.name)/"dest";dest.mkdir()
        put(dest,r.PROGRAM+"/webpanel.py",'{"version":"3.0.0"}')
        put(dest,r.PROGRAM+"/gateway_security.py","packaged source")
        put(dest,r.ENV,"DRY_RUN=1")
        put(dest,r.WEBENV,"WEB_GATEWAY_ENABLED=0")
        (dest/r.STATE/"inbox").mkdir(parents=True);(dest/r.SMS).mkdir(parents=True)
        # Chown to root is tested by a mock in unprivileged workspace only.
        with patch("recovery.os.chown"):
            r.restore_files(dest,self.stage,1000,1000,m)
        self.assertEqual(r.env_values(dest/r.ENV)["DRY_RUN"],"1")
        self.assertEqual(r.env_values(dest/r.WEBENV)["WEB_GATEWAY_ENABLED"],"0")
        self.assertEqual(r.env_values(dest/r.WEBENV)["WEB_GATEWAY_2FA"],"0")
        self.assertNotIn("WEB_GATEWAY_TOKEN",r.env_values(dest/r.WEBENV))
        self.assertEqual((dest/r.GW/"clients.json").read_text().strip(),"{}")
        self.assertFalse((dest/r.DEVICE/"mfa.json").exists())
        self.assertEqual((dest/r.PROGRAM/"gateway_security.py").read_text(),"packaged source")
        self.assertEqual((dest/r.LE/"live"/r.LINEAGE/"fullchain.pem").read_text(),"certificate")
        with contextlib.closing(sqlite3.connect(dest/r.STATE/"web-security.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM devices").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit").fetchone()[0],1)
        with self.assertRaises(ValueError):r.restore_preflight(dest,self.stage,m)
    @unittest.skipUnless(shutil.which("gpg"),"GnuPG unavailable")
    def test_real_encryption_integrity(self):
        home=Path(self.temp.name)/"g";home.mkdir(mode=0o700)
        encrypted=Path(self.temp.name)/"backup.tar.gz.gpg"
        secret="test password not real 1234"
        r.encrypt_archive(self.root,encrypted,secret,{},home)
        self.assertNotIn(b"password hash",encrypted.read_bytes())
        m=r.decrypt_archive(encrypted,self.stage,secret,home)
        self.assertEqual(m["app_version"],"2.20")
        bad=Path(self.temp.name)/"bad";bad.write_bytes(encrypted.read_bytes()[:-12])
        stage=Path(self.temp.name)/"badstage";stage.mkdir()
        with self.assertRaises((ValueError,tarfile.TarError,EOFError,OSError)):r.decrypt_archive(bad,stage,secret,home)
    def test_pause_resume_on_failure(self):
        actions=[]
        def running(u):return u in (r.UNIT,r.SMST,r.ACMET)
        def state(u):return "active" if running(u) else "inactive"
        with patch("recovery.active",side_effect=running),patch("recovery.unit_state",side_effect=state),patch("recovery.systemctl",side_effect=lambda *a:actions.append(a)):
            with self.assertRaises(ValueError):
                with r.pause_services():raise ValueError("simulated failure")
        self.assertEqual(actions,[("stop",r.SMST),("stop",r.ACMET),("stop",r.UNIT),("start",r.UNIT),("start",r.ACMET),("start",r.SMST)])
