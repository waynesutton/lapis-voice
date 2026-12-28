import json, unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import agent_test as t, voice_web as web, urllib.error

# Built at run time so no line in the repository looks like a credential.
ELEVEN_KEY='e'*24;OPENAI_KEY='sk'+'-'+'o'*24
URL='wss://api.elevenlabs.io/v1/convai/conversation?signed'
class Wire:
    def __init__(self,events):self.events=events;self.sent=[]
    def send(self,x):self.sent.append(json.loads(x))
    def settimeout(self,x):pass
    def recv(self):
        if not self.events:raise t.websocket.WebSocketTimeoutException()
        return json.dumps(self.events.pop(0))
    def close(self,timeout):self.closed=True
    def shutdown(self):pass
def reply(text):return {'type':'agent_response','agent_response_event':{'agent_response':text}}
META={'type':'conversation_initiation_metadata','conversation_initiation_metadata_event':{'conversation_id':'c1'}}

class AgentTest(unittest.TestCase):
    def setUp(self):
        self.now=0
        def tick():self.now+=.3;return self.now
        for p in (patch.object(t,'clock',tick),patch.object(t.time,'sleep'),patch.object(t,'last',{}),patch.object(t,'job',None),patch.object(t,'sink_now',None)):p.start();self.addCleanup(p.stop)
        self.v=SimpleNamespace(profile=dict(key=ELEVEN_KEY,agent='a'),signed=lambda p:URL,active=lambda:False,
                               InputError=type('InputError',(Exception,),{}),urllib=SimpleNamespace(error=urllib.error),api=Mock())
    def run_test(self,events,record):
        self.v.api.return_value=record;self.wire=Wire(events)
        with patch.object(t.websocket,'create_connection',return_value=self.wire) as conn:
            out=t.ask(self.v,'What is new?');self.assertEqual(conn.call_args.kwargs['redirect_limit'],0)
        return out
    def test_reports_real_tool_use(self):
        record={'status':'done','transcript':[{'tool_results':[{'tool_name':'exa_search','is_error':False,'result_value':'long'}]}]}
        out=self.run_test([META,reply('Hello!'),reply('Looking.'),reply('Big news, says Example.')],record)
        self.assertEqual(out['used'],[{'name':'Exa web search','ok':True}])
        self.assertNotIn('Hello!',out['reply']);self.assertIn('Big news',out['reply'])
        self.assertIs(self.wire.sent[0]['conversation_config_override']['conversation']['text_only'],True)
        self.assertEqual([m['text'] for m in self.wire.sent if m['type']=='user_message'],['What is new?'])
        self.assertFalse([m for m in self.wire.sent if 'user_audio_chunk' in m]);self.assertNotIn(ELEVEN_KEY,json.dumps(out))
    def test_notes_only_when_given(self):
        self.v.NOTES='Notes: '
        for notes in ('','Call me Sam'):
            self.v.api.return_value={'status':'failed'};wire=Wire([META,reply('Hi'),reply('Sam')])
            with patch.object(t.websocket,'create_connection',return_value=wire):t.ask(self.v,'My name?',notes=notes)
            kinds=[m['type'] for m in wire.sent]
            self.assertEqual('contextual_update' in kinds,bool(notes))
            if notes:self.assertLess(kinds.index('contextual_update'),kinds.index('user_message'));self.assertIn('Sam',str(wire.sent))
    def test_no_greeting_and_unknown_tools(self):
        out=self.run_test([META,reply('ignored greeting'),reply('Answer')],{'status':'failed'})
        self.assertIsNone(out['used'])
    def test_never_saves_a_draft(self):
        call={'type':'client_tool_call','client_tool_call':{'tool_call_id':'1','tool_name':'lapis_assistant','parameters':{'action':'handoff','value':'x'}}}
        with patch.object(t.face_tools,'queue_request') as save:
            self.run_test([META,reply('Hi'),call,reply('No')],{'status':'done','transcript':[]});save.assert_not_called()
        self.assertTrue([m for m in self.wire.sent if m['type']=='client_tool_result'][0]['is_error'])
    def test_errors_are_plain(self):
        with patch.object(t.websocket,'create_connection',side_effect=OSError('secret-url')):
            with self.assertRaises(t.TestError) as err:t.ask(self.v,'x')
        self.assertNotIn('secret-url',str(err.exception))
        self.v.signed=lambda p:'wss://evil.example/x?y'
        with patch.object(t.websocket,'create_connection') as conn:
            with self.assertRaises(t.TestError):t.ask(self.v,'x')
            conn.assert_not_called()
    def test_actions(self):
        with patch.object(web,'setting') as save,patch.object(t,'begin') as ask:
            for text in ('','x'*301):
                with self.assertRaises(web.Invalid):web.action(self.v,dict(action='agent_test',provider='elevenlabs',text=text,speak=False))
            ask.assert_not_called()
            self.v.api.return_value={'conversation_config':{'agent':{'prompt':{'tools':[{'name':'exa_search','secret':'z'}]}}}}
            self.assertIn('added',web.action(self.v,dict(action='agent_tools')))
            saved=save.call_args.kwargs['agent_tools'];self.assertTrue(saved['exa']);self.assertNotIn('secret',json.dumps(saved))
            self.v.active=lambda:True
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='agent_test',provider='elevenlabs',text='hi',speak=False))
            self.v.active=lambda:False;self.v.profile=None
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='agent_test',provider='elevenlabs',text='hi',speak=False))
            ask.assert_not_called()
    def test_openai_route(self):
        saved=dict(key=OPENAI_KEY,voice='halo',search=True,drafts=True)
        with patch.object(web,'memory',return_value=''),patch.object(t.openai_live,'ask_typed',return_value=('Hi',[dict(name='OpenAI web search',ok=True)])) as ask:
            t.ask(self.v,'hello?','openai',saved)
            ask.assert_called_once_with(OPENAI_KEY,'halo','hello?',search=True,notes='')
        self.assertEqual(t.last['openai']['reply'],'Hi');self.assertNotIn('elevenlabs',t.last)
        self.assertNotIn(OPENAI_KEY,json.dumps(t.last))
        with patch.object(web.store,'load',return_value=None),patch.object(t,'begin') as ask:
            for provider in ('openai','other',''):
                with self.assertRaises(web.Invalid):web.action(self.v,dict(action='agent_test',provider=provider,text='hi',speak=False))
            ask.assert_not_called()
        with patch.object(web.store,'load',return_value=saved),patch.object(web,'memory',return_value=''),patch.object(t,'begin') as ask:
            web.action(self.v,dict(action='agent_test',provider='openai',text='hi',speak=True))
            self.assertEqual(ask.call_args.args[1:],('hi','openai',saved,True,''))
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='agent_test',provider='openai',text='hi'))
    def sink(self,**kw):return Mock(failed=False,**{'stopped.return_value':False},**kw)
    def test_spoken_answer_skips_greeting(self):
        import base64
        def audio(n,event):return {'type':'audio','audio_event':{'event_id':event,'audio_base_64':base64.b64encode(bytes([n,0])).decode()}}
        hello=reply('Hello!');hello['agent_response_event']['event_id']=1
        self.v.api.return_value={'status':'done','transcript':[]};wire=Wire([META,audio(1,1),hello,audio(2,1),audio(3,2),reply('Answer')]);sink=self.sink()
        with patch.object(t.websocket,'create_connection',return_value=wire):t.ask(self.v,'q',sink=sink)
        self.assertEqual([c.args[0] for c in sink.play.call_args_list],[bytes([3,0])])
        self.assertNotIn('conversation_config_override',wire.sent[0]);sink.drain.assert_called_once()
        self.assertFalse(t.last['elevenlabs'].get('checking'))
    def finish(self,speak,**ask):
        with patch.object(t.threading,'Thread') as thread:
            t.begin(self.v,'private words','openai',{},speak)
            self.assertTrue(t.job['running']);self.assertFalse(t.progress()['stopping'])
            with self.assertRaises(t.TestError):t.begin(self.v,'again','openai',{},speak)
        with patch.object(t,'ask',**ask):thread.call_args.kwargs['target'](*thread.call_args.kwargs['args'])
        self.assertFalse(t.running.locked());self.assertFalse(t.job['running']);self.assertNotIn('private words',json.dumps(t.job))
    def test_background_job(self):
        sink=self.sink();self.v.speak_typed=Mock(return_value=sink);self.v.end_typed=Mock()
        self.finish(True);self.v.end_typed.assert_called_once_with(sink);self.assertEqual(t.job['error'],'')
        self.finish(False,side_effect=ValueError('secret'));self.assertNotIn('secret',t.job['error']);self.assertTrue(t.job['error'])
        self.v.speak_typed.assert_called_once()
        self.v.speak_typed.side_effect=web.Invalid('Lapis is muted.')
        with self.assertRaises(web.Invalid):t.begin(self.v,'x','openai',{},True)
        self.assertFalse(t.running.locked());self.assertIsNone(t.job)
    def test_stop_ends_text_only_answers_but_not_calls(self):
        self.v.cancel=Mock();self.assertIn('Nothing',web.action(self.v,dict(action='stop_answer')))
        def halt(*a):
            self.assertIn('Stopping',web.action(self.v,dict(action='stop_answer')));self.assertTrue(t.progress()['stopping']);raise t.Stopped('Stopped early.')
        self.finish(False,side_effect=halt);self.v.cancel.assert_not_called()
        self.assertEqual((t.job['error'],t.job['note']),('','Stopped early.'));self.assertIsNone(t.sink_now)
        quiet=t.Quiet();wire=Wire([META,reply('Hi'),reply('Part')])
        def recv():
            if wire.events:return json.dumps(wire.events.pop(0))
            quiet.finish();raise t.websocket.WebSocketTimeoutException()
        wire.recv=recv
        with patch.object(t.websocket,'create_connection',return_value=wire):out=t.ask(self.v,'q',sink=quiet)
        self.assertTrue(out['stopped']);self.assertEqual(out['reply'],'Part');self.v.api.assert_not_called()  # No lookup after Stop.
        self.assertIs(wire.sent[0]['conversation_config_override']['conversation']['text_only'],True)
    def test_voice_samples(self):
        import base64
        audio={'type':'audio','audio_event':{'event_id':1,'audio_base_64':base64.b64encode(bytes([5,0])).decode()}}
        wire=Wire([META,reply('Hello!'),audio]);sink=self.sink()
        with patch.object(t.websocket,'create_connection',return_value=wire):t.sample(self.v,'elevenlabs',{},sink)
        sink.play.assert_called_once_with(bytes([5,0]));self.assertFalse([m for m in wire.sent if m['type']=='user_message']);self.assertEqual(t.last,{})
        saved=dict(key=OPENAI_KEY,voice='halo',search=True)
        with patch.object(t.openai_live,'ask_typed',return_value=('Hi',[])) as ask:
            t.sample(self.v,'openai',saved,sink);self.assertIs(ask.call_args.kwargs['search'],False);self.assertNotIn('notes',ask.call_args.kwargs)
        with patch.object(web.store,'load',return_value=saved),patch.object(t,'begin') as begin:
            web.action(self.v,dict(action='sample',provider='openai',voice='cedar'))
            self.assertEqual(begin.call_args.args[3]['voice'],'cedar');self.assertEqual(saved['voice'],'halo');self.assertTrue(begin.call_args.kwargs['trial'])
            begin.reset_mock()
            for provider,voice in (('openai','nope'),('gemini','nope'),('duplex',''),('other','')):
                with self.assertRaises(web.Invalid):web.action(self.v,dict(action='sample',provider=provider,voice=voice))
            self.v.active=lambda:True
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='sample',provider='openai',voice='cedar'))
            begin.assert_not_called()
    def test_stop_before_answer(self):
        sink=self.sink();sink.stopped.return_value=True
        with patch.object(t.websocket,'create_connection',return_value=Wire([META])):
            with self.assertRaisesRegex(t.TestError,'Stopped'):t.ask(self.v,'q',sink=sink)
        sink.play.assert_not_called()
