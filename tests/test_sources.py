import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bot, sources, sms_bridge
NOW=bot.dt("2026-12-19 18:30:00")
RSO={"id":123,"title":"Test - komunikat","content":"TEST, pow. tomaszowski.","valid_from":"2026-12-19 18:00:00","valid_to":"2026-12-19 21:00:00","provinces":{"3":{"slug_name":"lubelskie","name":"Lubelskie"}}}
JSON=json.dumps({"pagination":{"totalitems":1,"itemsperpage":20},"newses":[RSO]}).encode()
XML=b"""<newses><pagination_info totalItems="1" itemsPerPage="20"/><news><id>123</id><title>Test - komunikat</title><content>TEST, pow. tomaszowski.</content><valid_from>2026-12-19 18:00:00</valid_from><valid_to>2026-12-19 21:00:00</valid_to><provinces><province id="3" slug="lubelskie">Lubelskie</province></provinces></news></newses>"""
def article(body,date="19.12.2026",title="Alert RCB - test"):
    return f'<article class="article-area__article"><h2>{title}</h2><p class="event-date">{date}</p><div class="editor-content">{body}</div></article>'
def group(hour,msg,scope):
    return f'<p>Godz. {hour}</p><p>„{msg}”</p>{scope}<p>---------------------</p>'
TARGET="<p>Alert RCB został wysłany do odbiorców na terenie części województwa:</p><p>- lubelskiego - powiaty: hrubieszowski, zamojski, tomaszowski</p><p>- podkarpackiego - powiaty: dębicki</p>"
OTHER="<p>Alert RCB został wysłany do odbiorców na terenie części województwa lubelskiego - powiaty: świdnicki, lubartowski</p>"
SMS={"sms":{"properties":{"state":"received","timestamp":"2026-12-19T18:00:00+01:00"},"content":{"number":"TEST-RCB","text":"UWAGA! TEST techniczny."}}}

class RSOTests(unittest.TestCase):
    def test_json_xml_same(self):
        a,=sources.rso_alerts(sources.parse_rso_page(JSON,"json")[0],NOW)
        b,=sources.rso_alerts(sources.parse_rso_page(XML,"xml")[0],NOW)
        self.assertEqual(a.key,b.key)
        self.assertEqual(a.area,"pow. tomaszowski")
    def test_fallback(self):
        def fetch(url):
            if url.endswith("json"): raise OSError()
            return XML
        result,fmt=sources.get_rso(fetch,NOW)
        self.assertEqual(fmt,"xml")
        self.assertEqual(len(result),1)
    def test_pagination(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            r=dict(RSO)
            if "/2?" in url:
                r["title"]="Inny test"
            return json.dumps({"pagination":{"totalitems":2,"itemsperpage":1},"newses":[r]}).encode()
        self.assertEqual(len(sources.get_rso(fetch,NOW)[0]),2)
        self.assertEqual(len(calls),2)
    def test_geography_and_expiry(self):
        self.assertEqual(sources.rso_alerts([{**RSO,"content":"TEST, pow. chełmski."}],NOW),[])
        self.assertEqual(sources.rso_alerts([{**RSO,"provinces":{"1":{"slug_name":"mazowieckie"}}}],NOW),[])
        self.assertEqual(sources.rso_alerts([{**RSO,"valid_to":"2026-12-19 18:10:00"}],NOW),[])
        self.assertIn("RSO Lubelskie",sources.rso_alerts([{**RSO,"content":"Test ogólny."}],NOW)[0].area)
    def test_xml_dtd(self):
        with self.assertRaises(ValueError):sources.parse_rso_page(b'<!DOCTYPE newses><newses/>',"xml")
    def test_dedup(self):
        self.assertEqual(len(sources.rso_alerts([RSO,RSO],NOW)),1)

class RCBTests(unittest.TestCase):
    def test_latest_by_area(self):
        body=group("18:20","TEST aktualizacja",TARGET)+group("17:30","TEST starszy",TARGET)
        a,=sources.rcb_article(article(body),NOW)
        self.assertEqual(a.detail,"TEST aktualizacja")
        self.assertEqual(a.area,"pow. zamojski, pow. tomaszowski")
        self.assertNotIn("starszy",a.message)
    def test_unrelated_partial(self):
        self.assertEqual(sources.rcb_article(article(group("18:20","TEST",OTHER)),NOW),[])
    def test_full_region(self):
        body=group("18:20","TEST", "<p>na terenie województwa lubelskiego.</p>")
        self.assertEqual(sources.rcb_article(article(body),NOW)[0].area,"woj. lubelskie")
    def test_ignore_unconfirmed(self):
        self.assertEqual(sources.rcb_article(article(group("18:20","TEST","<p>brak danych o obszarze</p>")),NOW),[])
    def test_expired_or_future(self):
        for hour in ("14:00","19:00"):
            self.assertEqual(sources.rcb_article(article(group(hour,"TEST",TARGET)),NOW),[])
        self.assertEqual(sources.rcb_article(article(group("18:20","TEST",TARGET),"20.12.2026"),NOW),[])
    def test_exercise_skipped(self):
        self.assertEqual(sources.rcb_article(article(group("18:20","ĆWICZENIA TEST",TARGET)),NOW),[])
    def test_scope_mixture(self):
        body=group("18:20","TEST A",TARGET)+group("18:20","TEST B",OTHER)
        a,=sources.rcb_article(article(body),NOW)
        self.assertEqual(a.detail,"TEST A")
    def test_listing(self):
        html='<article><div class="art-prev"><ul><li><span class="date">19.12.2026</span><div class="title"><a href="/web/rcb/alert-rcb-test">Alert RCB - test</a></div></li><li><span class="date">19.12.2025</span><div class="title"><a href="/web/rcb/alert-rcb-old">Alert RCB - stary</a></div></li></ul></div></article>'
        self.assertEqual(sources.rcb_links(html,NOW),["https://www.gov.pl/web/rcb/alert-rcb-test"])
    def test_cross_article_update(self):
        index='<article><div class="art-prev"><ul>'+''.join(f'<li><span class="date">19.12.2026</span><div class="title"><a href="/web/rcb/alert-rcb-{i}">Alert RCB - test</a></div></li>' for i in ("new","old"))+'</ul></div></article>'
        def fetch(url):
            if url==sources.RCB_INDEX:return index
            if url.endswith("new"):return article(group("18:20","TEST nowy",TARGET),title="Alert RCB - test (19.12)")
            return article(group("17:20","TEST stary",TARGET),title="Alert RCB - test (19/20.12)")
        a,=sources.get_rcb(fetch,NOW)
        self.assertEqual(a.detail,"TEST nowy")
    def test_source_error(self):
        with self.assertRaises(ValueError):sources.rcb_links("<html>error</html>",NOW)
    def test_date_only(self):
        a,=sources.rcb_article(article("<p>„TEST treść”</p><p>na terenie powiatu lubelskiego (woj. lubelskie).</p>"),NOW)
        self.assertFalse(a.timed)
        self.assertIn("godz. nieznana",a.message)

class SMSTests(unittest.TestCase):
    def test_sms_eligible(self):
        a=sms_bridge.eligible(SMS,{"TEST-RCB"},"0663",NOW)
        self.assertIn("niezweryfikowany",a.source)
        self.assertIn("nie zasięg alertu",a.area)
    def test_reject_sender_old_and_unreceived(self):
        self.assertIsNone(sms_bridge.eligible(SMS,{"inny"},"0663",NOW))
        self.assertIsNone(sms_bridge.eligible(SMS,{"TEST-RCB"},"0663",bot.dt("2026-12-19 22:30:00")))
        x=json.loads(json.dumps(SMS));x["sms"]["properties"]["state"]="sent"
        self.assertIsNone(sms_bridge.eligible(x,{"TEST-RCB"},"0663",NOW))
    def test_private_message(self):
        x=json.loads(json.dumps(SMS));x["sms"]["content"]["text"]="Prywatna wiadomość"
        self.assertIsNone(sms_bridge.eligible(x,{"TEST-RCB"},"0663",NOW))
    def test_mmcli_invocation(self):
        with patch("sms_bridge.subprocess.run",return_value=SimpleNamespace(stdout=b'{"modem":{"messaging":{"sms":[]}}}')) as run:
            self.assertEqual(sms_bridge.sms_paths(sms_bridge.mmcli("-m","0","--messaging-list-sms")),[])
            self.assertEqual(run.call_args.args[0],["/usr/bin/mmcli","-m","0","--messaging-list-sms","-J"])
            self.assertTrue(run.call_args.kwargs["check"])
    def test_paths_nested_flat(self):
        p="/org/freedesktop/ModemManager1/SMS/7"
        self.assertEqual(sms_bridge.sms_paths({"modem.messaging.sms":[p,"invalid"]}),[p])
        self.assertEqual(sms_bridge.sms_paths({"modem":{"messaging":{"sms":[p]}}}),[p])
    def test_dedup(self):
        a=sms_bridge.eligible(SMS,{"TEST-RCB"},"0663",NOW)
        b=sms_bridge.eligible(SMS,{"TEST-RCB"},"0663",NOW)
        self.assertEqual(a.key,b.key)

class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_commands_and_snapshot(self):
        for cmd in ("!rcb","!rso","!imgw"):
            self.assertEqual(bot.parse_command({"channel_idx":1,"text":"Ja: "+cmd},1),cmd)
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d)))
            self.assertIn("Brak znanych",await b.reply("!rcb"))
            self.assertIn("!rso",await b.reply("!pomoc"))
            b.store.close()
    async def test_stale_not_sent(self):
        with tempfile.TemporaryDirectory() as d:
            b=bot.Bot(bot.Config(state_dir=Path(d),tx_gap=0))
            mc=SimpleNamespace(commands=SimpleNamespace(send_chan_msg=AsyncMock()))
            from meshcore import EventType
            await b.send(mc,"TEST","missing",require_current=True)
            mc.commands.send_chan_msg.assert_not_awaited()
            b.store.close()

if __name__=="__main__":unittest.main()
