import json, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import voice_connectors as c, voice_web as web, openai_live as live

class ConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for obj,name,path in [(c.store,'DATA',self.root),(web,'SETTINGS',self.root/'prefs')]:
            p=patch.object(obj,name,path);p.start();self.addCleanup(p.stop)
        self.v=SimpleNamespace(active=lambda:False)
    def save(self,names):return web.action(self.v,{'action':'services','services':names})
    def test_default_and_allowlist(self):
        c.remember_notion(True)
        self.assertEqual(c.context(web.prefs()),'')
        for item in ['other','notion,email','gmail','notion;id']:
            with self.assertRaises(web.Invalid):self.save(item)
        self.assertEqual(web.prefs(),{})
        self.save('notion');self.assertEqual(c.enabled(web.prefs()),['notion'])
        self.assertFalse(web.memory());self.assertNotIn('Gmail',c.context(web.prefs()))
        self.save('');self.assertFalse(c.context(web.prefs()))
    def test_status_only(self):
        data={'ok':True,'data':{'status':'connected','accounts':[
            {'status':'connected','label':'Private account','services':['gmail','bad']},
            {'status':'expired','services':['drive']}, {'status':'connected','services':['calendar']}]}}
        with patch.object(c.subprocess,'run',side_effect=[SimpleNamespace(stdout=json.dumps(data)),SimpleNamespace(stdout='',stderr='not logged in',returncode=1)]) as run:
            self.assertEqual(c.probe(),'checked');self.assertEqual(run.call_count,2)
        self.assertNotIn('Private account',(self.root/'connector-status.json').read_text())
        self.assertNotIn('bad',json.dumps(c.status()))
        self.assertEqual([k for k,s in c.status().items() if s['state']=='connected'],['gmail','calendar'])
        self.save('calendar');msg=c.context(web.prefs());self.assertNotIn('Gmail',msg)
        session=live._session('marin',False,'',services=msg)
        self.assertIn('Google Calendar',session['instructions']);self.assertNotIn('delegation',session)
    def test_expiry(self):
        c.remember_notion(True);self.save('notion')
        with patch.object(c.time,'time',return_value=time.time()+90000):
            self.assertFalse(c.context(web.prefs()))
            with self.assertRaises(web.Invalid):self.save('notion')
        c.remember_notion(False);self.assertFalse(c.context(web.prefs()))
    def test_failure(self):
        with patch.object(c.subprocess,'run',side_effect=OSError):self.assertEqual(c.probe(),'unavailable')
        self.assertTrue(all(x['state']=='unknown' for x in c.status().values()))
        with patch.object(web.bridge,'exchange',side_effect=OSError):
            with self.assertRaises(web.Invalid):web.action(self.v,{'action':'check_services'})
    def test_bridge_refresh(self):
        c.remember_notion(True);self.save('notion');c.remember_notion(False)
        with patch.object(web.bridge,'exchange',return_value='checked') as req:
            web.action(self.v,{'action':'check_services'});req.assert_called_once_with('check-services')
        self.assertEqual(web.prefs()['voice_connectors'],[])
