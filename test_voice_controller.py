"""Offline tests. Never initialize audio, call a service or send a chat message."""
import json, tempfile, unittest, time
from pathlib import Path
from unittest.mock import Mock,patch
import voice_tasks as tasks, voice_web as web, voice_code as store, voice_bridge as bridge,openai_live as live

# Built at run time so no line in the repository looks like a credential.
GEMINI_KEY='g'*26;ELEVEN_KEY='e'*24

class Controller(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        root=Path(t.name);self.root=root
        for mod,pairs in [(store,dict(DATA=root,CODE=root/'code',ELEVEN=root/'el.cred',OPENAI=root/'op.cred',GEMINI=root/'gem.cred')),(web,dict(SETTINGS=root/'prefs',MEMORY=root/'memory.md',OPENAI=root/'op.cred',GEMINI=root/'gem.cred')),(bridge,dict(DRAFT=root/'draft')),(tasks,dict(FILE=root/'tasks'))]:
            p=patch.multiple(mod,**pairs);p.start();self.addCleanup(p.stop)
        import voice
        self.v=voice
    def test_deadline(self):
        with patch.object(self.v,'clock',return_value=0) as c:
            limit=self.v.Deadlines();c.return_value=109;self.assertFalse(limit.expired())
            c.return_value=111;self.assertTrue(limit.expired());self.assertFalse(limit.expired(True))
            limit.touch();c.return_value=130;self.assertFalse(limit.expired());c.return_value=132;self.assertTrue(limit.expired())
            self.assertFalse(limit.expired(True))
            c.return_value=300;self.assertTrue(limit.expired(True))
    def test_quiet_preference(self):
        self.assertEqual(web.quiet_seconds(),20)
        with self.assertRaises(web.Invalid):web.action(self.v,dict(action='quiet',seconds='300'))
        web.action(self.v,dict(action='quiet',seconds='45'))
        with patch.object(self.v,'clock',return_value=0) as clock:
            timer=self.v.Deadlines(web.quiet_seconds());timer.touch()
            clock.return_value=44;self.assertFalse(timer.expired())
            clock.return_value=45;self.assertTrue(timer.expired())
        web.action(self.v,dict(action='quiet',seconds='20'));self.assertEqual(web.quiet_seconds(),20)
    def test_memory(self):
        for use in (False,True,False):
            web.action(self.v,dict(action='memory',text='metric',enabled=use));self.assertEqual(web.memory(),'metric' if use else '')
        self.assertEqual(web.MEMORY.stat().st_mode & 0o777,0o600)
        web.action(self.v,dict(action='memory',text='',enabled=True));self.assertFalse(web.MEMORY.exists())
    def test_tasks(self):
        for text in ('first','second'):web.action(self.v,dict(action='draft',text=text))
        web.face_tools.queue_request('spoken')
        rows=web.state(self.v)['tasks'];self.assertEqual([r['request'] for r in rows],['spoken','second','first'])
        self.assertNotIn('review',rows[0]);self.assertFalse(bridge.DRAFT.exists());one,two=rows[2]['id'],rows[1]['id']
        self.assertEqual(tasks.FILE.stat().st_mode & 0o777,0o600)
        with patch.object(bridge,'exchange',return_value='sent') as send,patch.object(bridge,'available',return_value=True):
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='send',id='not-this-one'))
            send.assert_not_called();web.action(self.v,dict(action='send',id=one));first=send.call_args.args[0]
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='send',id=one))
            web.action(self.v,dict(action='send',id=two));self.assertEqual(send.call_count,2)
        # An earlier sent task is still readable by its own review ID, until it is finished.
        self.assertEqual(bridge.draft()[0],'second');self.assertEqual(tasks.reviewable(first),'first')
        web.action(self.v,dict(action='task_done',id=one,done=True));self.assertEqual(tasks.reviewable(first),'')
        self.assertTrue(bridge.DRAFT.exists());web.action(self.v,dict(action='task_done',id=two,done=True));self.assertFalse(bridge.DRAFT.exists())
        web.action(self.v,dict(action='task_done',id=one,done=False));self.assertFalse(tasks.get(one)['done'])
        web.action(self.v,dict(action='tasks_clear'));self.assertIsNone(tasks.get(two));self.assertTrue(tasks.get(one))
        web.action(self.v,dict(action='dismiss',id=one));self.assertIsNone(tasks.get(one))
    def test_unconfirmed_send_is_never_repeated(self):
        web.action(self.v,dict(action='draft',text='x'));ident=tasks.items()[0]['id']
        with patch.object(bridge,'available',return_value=True),patch.object(bridge,'exchange',side_effect=TimeoutError) as send:
            for _ in range(2):
                with self.assertRaises(web.Invalid):web.action(self.v,dict(action='send',id=ident))
            send.assert_called_once()
        self.assertEqual(tasks.get(ident)['sent'],'unknown')
    def test_task_limit(self):
        for n in range(50):tasks.add(str(n))
        with self.assertRaises(web.Invalid):web.action(self.v,dict(action='draft',text='more'))
        self.assertIn('full',web.face_tools.queue_request('more'))
        tasks.update(tasks.items()[-1]['id'],done=True);tasks.add('more')
        self.assertEqual(len(tasks.items()),50);self.assertNotIn('0',[r['request'] for r in tasks.items()])
        tasks._save([]);added=0
        with self.assertRaises(tasks.Full):
            while added<60:tasks.add('\u6f22'*1500);added+=1
        self.assertEqual(len(tasks.items()),added)  # Still readable at the size limit.
    def test_bridge(self):
        store.save(bridge.DRAFT,dict(created=time.time(),request='untrusted draft content'))
        ident=bridge.draft()[1]
        with patch.object(bridge.subprocess,'run',return_value=Mock(returncode=0,stdout='{"ok":true}')) as cmd:
            self.assertEqual(bridge.deliver(ident,'test'),'sent');self.assertNotIn('untrusted draft content',str(cmd.call_args))
            self.assertEqual(bridge.deliver(ident,'test'),'duplicate');cmd.assert_called_once()
    def test_openai(self):
        with patch.object(web.security,'check',return_value=1234):
            web.action(self.v,dict(action='openai',key='sk-'+'x'*22,voice='marin',search=False,drafts=False))
        self.assertEqual(web.selected(),'elevenlabs');self.assertNotIn('sk-',json.dumps(web.state(self.v)))
        self.assertFalse(web.memory());self.assertEqual(store.load(web.OPENAI)['voice'],'marin')
    def test_tool(self):
        client=Mock();io=Mock();io.stopped.return_value=False;io.draft.return_value='Saved locally'
        tools=live.DraftCalls()
        def push(t,**kw):tools.process(client,dict(delegation_id='d',event=dict(type=t,**kw)),io)
        push('response.created',response={'id':'r'})
        push('response.output_item.done',response_id='r',item=dict(type='function_call',call_id='c',name='save_lapis_draft',arguments='{"text":"please research"}'))
        io.draft.assert_not_called();push('response.completed',response={'id':'r'});push('response.completed',response={'id':'r'})
        io.draft.assert_called_once_with('please research');self.assertEqual(client.send.call_count,2)
    def test_quiet_call_shutdown(self):
        io=Mock();io.ready.side_effect=[True,True,False];io.limits.quiet=20
        ws=Mock(status=101,connected=True);ws.recv.return_value=json.dumps({'conversation_initiation_metadata_event':{
            'user_input_audio_format':'pcm_16000','agent_output_audio_format':'pcm_16000'}})
        with patch.object(self.v,'signed',return_value='wss://api.elevenlabs.io/v1/convai/conversation?test'),patch.object(self.v.websocket,'create_connection',return_value=ws),patch.object(self.v.threading,'Thread'):
            self.v.eleven({},io,'')
        ws.send_close.assert_called_once();ws.shutdown.assert_called_once();ws.recv.assert_called_once()
        io.finish.assert_called_once();self.assertIn('Wait silently',ws.send.call_args.args[0])
    def test_typed_speaker(self):
        import contextlib
        written=[]
        def sound(out,chunk,n,err):written.append(chunk);return 0
        out=patch.object(self.v,'stream',lambda record,rate=16000:contextlib.nullcontext(self.assertFalse(record)))
        pulse=patch.object(self.v,'A',Mock(**{'pa_simple_write.side_effect':sound}))
        ok=patch.object(self.v.subprocess,'check_output',return_value='b false\ny 40\n')
        with patch.multiple(self.v,enabled=False,visible=True,trigger=False,once=False,current=None,phase='idle',mouth=0),out,pulse,ok as props:
            io=self.v.speak_typed();self.assertTrue(self.v.active());self.assertFalse(io.stopped())
            with self.assertRaises(web.Invalid):self.v.begin(True)
            io.play(bytes(6400));io.drain();self.v.end_typed(io)
            self.assertEqual(sum(map(len,written)),6400+12800);self.assertFalse(self.v.active());self.assertEqual(self.v.phase,'idle')
            io=self.v.speak_typed();self.v.cancel();self.assertTrue(io.stopped());self.v.end_typed(io)
            props.return_value='b true\ny 40\n'
            with self.assertRaises(web.Invalid):self.v.speak_typed()
            self.v.visible=False
            with self.assertRaises(web.Invalid):self.v.speak_typed()
            self.assertIsNone(self.v.current)
    def test_gemini_shares_one_key(self):
        key=GEMINI_KEY
        with patch.object(web.security,'check',return_value=1234) as check:
            for bad in ('','sk-'+'x'*30,'short'):
                with self.assertRaises(web.Invalid):web.action(self.v,dict(action='gemini',key=bad,voice='Fola',search=False,drafts=False))
            check.assert_not_called()
            web.action(self.v,dict(action='gemini',key=key,voice='kore',search=True,drafts=False));self.assertEqual([c.args[0] for c in check.call_args_list],['gemini','duplex'])
            check.reset_mock();web.action(self.v,dict(action='gemini',key='',voice='puck',search=False,drafts=False));check.assert_not_called()
            state=web.state(self.v);self.assertTrue(state['gemini'] and state['duplex']);self.assertEqual(state['gemini_settings']['voice'],'puck')
            self.assertNotIn(key,json.dumps(state));self.assertEqual(web.selected(),'elevenlabs')
            for provider in ('duplex','gemini'):
                web.action(self.v,dict(action='provider',provider=provider));self.assertEqual(web.selected(),provider);self.assertTrue(self.v.configured())
            check.side_effect=[99,web.security.CheckFailed('no')];self.assertIn('Duplex 1',web.action(self.v,dict(action='test_key',provider='gemini')))
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='forget',provider='duplex'))
        web.agent_test.last.update(gemini=1,duplex=2,openai=3);web.action(self.v,dict(action='forget',provider='gemini'))
        self.assertEqual(web.agent_test.last,{'openai':3});web.agent_test.last.clear();self.assertFalse(self.v.configured('duplex'))
    def test_change_voice(self):
        import io, voice_choice as cli
        row=lambda i,n,l:dict(id=i,display_name=n,language_code=l,description='ignored')
        pages=[dict(voices=[row('en-us-sam','Sam','en-US'),row('BAD ID','Sam','en-US'),row('en-us-tutor-1','Tutor 1','en-US')],next_page_token='a/b'),dict(voices=[row('de-de-tutor-1','Tutor 1','de-DE')])]
        asked=[]
        def fetch(req,timeout):asked.append(req);return io.BytesIO(json.dumps(pages[(len(asked)-1)%2]).encode())
        v=web.gemini_voices;opener=patch.object(v.urllib.request,'build_opener',return_value=Mock(open=fetch))
        with self.assertRaisesRegex(web.Invalid,'key first'):web.action(self.v,dict(action='add_voice',text='Sam'))
        store.save(web.GEMINI,dict(key=GEMINI_KEY,voice='Fola',search=True));store.save(web.OPENAI,dict(key='x',voice='marin'))
        with opener:
            for text,words in (('Nobody','no voice'),('Tutor 1','Several')):
                asked.clear()
                with self.assertRaisesRegex(web.Invalid,words):web.action(self.v,dict(action='add_voice',text=text))
            self.assertEqual(store.load(web.GEMINI)['voice'],'Fola');self.assertIn('page_token=a%2Fb',asked[1].full_url);self.assertNotIn(GEMINI_KEY,asked[0].full_url)
            asked.clear();self.assertEqual(web.action(self.v,dict(action='add_voice',text=' sam ')),'Sam is now your Gemini voice.')
            asked.clear();cli.main(['gemini','de-de-tutor-1'])
        saved=store.load(web.GEMINI);self.assertEqual((saved['voice'],saved['language'],saved['search']),('de-de-tutor-1','de-DE',True))
        self.assertEqual([r[0] for r in web.state(self.v)['gemini_settings']['added']],['de-de-tutor-1','en-us-sam'])
        web.action(self.v,dict(action='gemini',key='',voice='en-us-sam',search=False,drafts=False));self.assertEqual(store.load(web.GEMINI)['language'],'en-US')
        cli.main(['openai','Cedar']);self.assertEqual(store.load(web.OPENAI)['voice'],'cedar')
        with patch.object(store,'OPENAI',web.OPENAI),self.assertRaises(web.Invalid):cli.main(['openai','nobody'])
        store.save(store.ELEVEN,dict(key=ELEVEN_KEY,agent='agent1'));voice='abcdefghij0123456789'
        reply=lambda got:Mock(open=Mock(side_effect=lambda *a,**k:io.BytesIO(json.dumps({'conversation_config':{'tts':{'voice_id':got}}}).encode())))
        with patch.object(web.urllib.request,'build_opener',return_value=reply(voice)) as made:
            self.assertIn('changed',cli.main(['elevenlabs',voice]));req=made.return_value.open.call_args_list[0].args[0]
            self.assertEqual((req.get_method(),json.loads(req.data)),('PATCH',{'conversation_config':{'tts':{'voice_id':voice}}}))
        with patch.object(web.urllib.request,'build_opener',return_value=reply('other')),self.assertRaises(web.Invalid):cli.main(['elevenlabs',voice])
        with self.assertRaisesRegex(web.Invalid,'voice ID'):cli.main(['elevenlabs','Rachel'])
        self.assertNotIn(ELEVEN_KEY,cli.main(['show']))
    def test_elevenlabs_edits_keep_the_saved_key(self):
        key='e'*24;ask=lambda **kw:web.action(self.v,dict(dict(action='eleven',key='',agent='',voice_id='',new_agent=False),**kw))
        with patch.object(self.v,'config',store.ELEVEN),patch.object(self.v,'profile',None),patch.object(self.v,'cancel') as paused,patch.object(self.v,'create',return_value='made_agent') as create,\
             patch.object(web.security,'check',return_value=50) as check,patch.object(web,'set_eleven_voice') as voice:
            with self.assertRaises((web.Invalid,self.v.InputError)):ask(agent='agent_one')
            ask(key=key,agent='agent_one');web.setting(agent_tools=dict(exa=True))
            with self.assertRaisesRegex(web.Invalid,'Nothing'):ask()
            check.reset_mock();ask(voice_id='voice_two');voice.assert_called_once_with(key,'agent_one','voice_two');check.assert_not_called()
            self.assertTrue(web.prefs()['agent_tools']);self.assertEqual(store.load(store.ELEVEN)['agent'],'agent_one')
            ask(agent='agent_two');check.assert_called_once_with('elevenlabs',dict(key=key,agent='agent_two'))
            saved=store.load(store.ELEVEN);self.assertEqual((saved['key'],saved['agent']),(key,'agent_two'));self.assertIsNone(web.prefs()['agent_tools'])
            ask(key='f'*24);self.assertEqual(store.load(store.ELEVEN)['agent'],'agent_two')
            create.assert_not_called();paused.assert_not_called()  # Blank never makes a new agent, and edits don't pause "Hey Lapis".
            with self.assertRaises(web.Invalid):ask(agent='agent_two',new_agent=True)
            voice.side_effect=web.Invalid('refused')
            with self.assertRaises(web.Invalid):ask(agent='agent_three',voice_id='voice_two')
            self.assertEqual(self.v.profile['agent'],'agent_two')
            ask(new_agent=True);create.assert_called_once();self.assertEqual(store.load(store.ELEVEN)['agent'],'made_agent')
            state=web.state(self.v);self.assertEqual(state['eleven_agent'],'gent');self.assertNotIn('made_agent',json.dumps(state));self.assertNotIn('f'*24,json.dumps(state))
    def test_nonstop_silence_is_not_speech(self):
        import array
        with patch.multiple(self.v,visible=True,current=None):
            io=self.v.Speaker(24000);loud=array.array('h',[900]*2400).tobytes();quiet=bytes(4800)
            io.play(loud)
            for _ in range(50):io.play(quiet)
            self.assertEqual(sum(len(b) for _,b in io.q.queue),4800+28800)  # The word, then 0.6 seconds.
            io.play(loud);self.assertEqual(sum(len(b) for _,b in io.q.queue),4800*2+28800)
    def test_one_call(self):
        with patch.multiple(self.v,enabled=False,visible=True,trigger=False,once=False,current=None):
            self.v.begin(True);self.assertTrue(self.v.once);self.assertFalse(self.v.enabled)
            self.v.cancel();self.assertFalse(self.v.active());self.assertFalse(self.v.enabled)
