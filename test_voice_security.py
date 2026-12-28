import tempfile, unittest, json, os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
import voice_code as store, voice_security as security, voice_web as web

class VaultTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name)
        self.root=root
        p=patch.multiple(store,DATA=root,CODE=root/'setup-code.cred',ELEVEN=root/'elevenlabs.cred',OPENAI=root/'openai.cred',GEMINI=root/'gemini.cred')
        p.start();self.addCleanup(p.stop)
        p=patch.multiple(web,OPENAI=store.OPENAI,GEMINI=store.GEMINI,SETTINGS=root/'prefs');p.start();self.addCleanup(p.stop)
        self.obj=dict(key='e'*24,agent='demo-agent')
        self.v=SimpleNamespace(active=lambda:False,error='',profile=self.obj,config=store.ELEVEN,credentials=lambda key,voice:(key,voice))
    def test_native_upgrade(self):
        store.save(self.root/'voice.json',self.obj);store.write(self.root/'setup-code','12345678')
        store.save(self.root/'openai.json',dict(key='d',voice='marin'))
        self.assertEqual(store.migrate(),3);self.assertEqual(store.migrate(),0)
        self.assertEqual(store.code(),'12345678');self.assertEqual(store.load(store.ELEVEN)['key'],self.obj['key'])
        self.assertNotIn(self.obj['key'],store.ELEVEN.read_text());self.assertNotIn('12345678',store.CODE.read_text())
        self.assertTrue(security.status(self.obj,dict(voice='marin'))['protected'])
        for f in self.root.iterdir():self.assertEqual(f.suffix,'.cred');self.assertEqual(f.stat().st_mode & 511,384)
        old=store.CODE.read_text();self.assertNotEqual(store.reset(),'12345678');self.assertNotEqual(old,store.CODE.read_text())
        with self.assertRaises(store.VaultError):store.transform(store.OPENAI,store.ELEVEN.read_text(),encrypt=False)
    def test_no_plaintext_fallback(self):
        old=self.root/'voice.json';store.save(old,self.obj)
        with patch.object(store.subprocess,'run',side_effect=OSError):
            with self.assertRaises(store.VaultError):store.migrate()
        self.assertTrue(old.exists());self.assertFalse(store.ELEVEN.exists())
    def test_failed_replace_preserves_old(self):
        store.save(store.ELEVEN,self.obj);saved=store.ELEVEN.read_bytes()
        with patch.object(security,'check',side_effect=security.CheckFailed('denied')):
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='replace_key',provider='elevenlabs',key='n'*24))
        self.assertEqual(store.ELEVEN.read_bytes(),saved);self.assertEqual(self.v.profile,self.obj)
    def test_replace_keeps_agent(self):
        with patch.object(security,'check',return_value=100):
            web.action(self.v,dict(action='replace_key',provider='elevenlabs',key='n'*24))
        with patch.object(security,'check',return_value=140):
            web.action(self.v,dict(action='test_key',provider='elevenlabs'))
        p=store.load(store.ELEVEN);self.assertEqual(p['agent'],self.obj['agent']);self.assertEqual(p['key_updated'],100)
        self.assertEqual(p['tested_at'],140);self.assertNotIn(p['key'],json.dumps(security.status(p,{})))
    def test_fixed_read_only_checks(self):
        from unittest.mock import MagicMock
        opener=MagicMock();opener.open.return_value.__enter__.return_value.status=200
        with patch.object(security.urllib.request,'build_opener',return_value=opener), patch('openai_live.check_connection') as probe:
            for provider,base in [('elevenlabs','https://api.elevenlabs.io/v1/convai/agents/'),('openai','https://api.openai.com/v1/models/'),('gemini','https://generativelanguage.googleapis.com/v1beta/models/gemini-live-1'),('duplex','https://generativelanguage.googleapis.com/v1beta/models/gemini-live-duplex-1')]:
                security.check(provider,self.obj);r=opener.open.call_args.args[0]
                self.assertTrue(r.full_url.startswith(base));self.assertEqual(r.get_method(),'GET');self.assertIsNone(r.data)
                self.assertNotIn(self.obj['key'],r.full_url)
        probe.assert_called_once_with(self.obj['key'])
        self.assertIsNone(security.DirectOnly().redirect_request(None,None,302,None,None,'https://example.org'))
