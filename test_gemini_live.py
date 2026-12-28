"""Offline tests: no hardware, credentials or network."""
import array, base64, json, unittest
from unittest.mock import Mock, patch
import gemini_live as g, openai_live

# Built at run time so no line in the repository looks like a credential.
KEY = 'g' * 26
b64 = lambda b: base64.b64encode(b).decode()
CREATED = {'event_type': 'interaction.created', 'interaction_id': 'i'}

class Wire:
    status = 101
    def __init__(self, *events):
        self.events, self.sent, self.closed = [CREATED, *events], [], False
        self.sock = Mock();self.sock.pending.side_effect = lambda: len(self.events)
    def settimeout(self, value): pass
    def recv(self):
        if not self.events: raise g.websocket.WebSocketTimeoutException()
        return json.dumps(self.events.pop(0)).encode()  # Google sends binary frames.
    def send(self, value):
        self.sent.append(json.loads(value))
        if self.sent[-1]['event_type'] == 'interaction.complete': self.events.append({'event_type': 'interaction.completed'})
    def close(self, timeout): self.closed = True
    def shutdown(self): self.closed = True
    def kinds(self): return [e['event_type'] for e in self.sent]

def said(source, text, ident='t', stop=True):
    out = [{'event_type': 'output.transcript.start', 'transcript_id': ident, 'source': source},
           {'event_type': 'output.transcript.delta', 'transcript_id': ident, 'text': 'guess', 'transcription_type': 'interim'},
           {'event_type': 'output.transcript.delta', 'transcript_id': ident, 'text': text, 'transcription_type': 'final'}]
    return out + ([{'event_type': 'output.transcript.stop', 'transcript_id': ident}] if stop else [])
IDLE = {'event_type': 'interaction.status_update', 'status': 'idle'}

class Gemini(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(openai_live.select, 'select', return_value=([], [], [])))
        self.connect = self.enterContext(patch.object(g.websocket, 'create_connection'))
        self.io = Mock();self.io.stopped.return_value = self.io.speaking.return_value = False
        self.io.spoke.return_value = self.io.heard.return_value = False
        self.io.read.return_value = None
    def call(self, provider, *events, search=False, memory='', drafts=False):
        self.ws = Wire(*events);self.connect.return_value = self.ws
        g.chat(provider, KEY, 'Fola', search=search, memory=memory, io=self.io, drafts=drafts)
    def ask(self, provider, *events, **kw):
        self.ws = Wire(*events);self.connect.return_value = self.ws;now = [0.0]
        def tick(): now[0] += .02; return now[0]
        with patch.object(g, 'monotonic', tick), patch.object(g, 'sleep'):
            return g.ask_typed(provider, KEY, 'Kore', 'What "is" new?', **{'search': True, **kw})

    def test_key_stays_in_a_header(self):
        self.call('gemini')
        args = self.connect.call_args
        self.assertEqual(args.args, ('wss://generativelanguage.googleapis.com/v1beta/interactions/live',))
        self.assertEqual(args.kwargs['header'], {'x-goog-api-key': KEY})
        self.assertEqual((args.kwargs['redirect_limit'], args.kwargs['suppress_origin']), (0, True))
        self.assertNotIn(KEY, json.dumps(self.ws.sent))
        self.assertEqual(self.ws.kinds(), ['interaction.create', 'input', 'interaction.complete'])
        self.assertTrue(self.ws.closed);self.io.finish.assert_called()

    def test_setup_per_model(self):
        self.call('gemini', memory='Call me Sam');live = self.ws.sent[0]
        self.assertEqual((live['model'], live['store'], live['input_mode']), ('gemini-live-1', False, 'silent'))
        self.assertIn('Sam', live['input']);self.assertNotIn('Sam', live['system_instruction']);self.assertNotIn('tools', live)
        self.assertEqual(live['generation_config']['thinking_level'], 'minimal')
        self.call('duplex', search=True, drafts=True, memory='Call me "Sam"');duplex = self.ws.sent[0]
        self.assertIn('Call me \\"Sam\\"', duplex['system_instruction']);self.assertNotIn('input_mode', duplex)
        self.assertEqual(duplex['model'], 'gemini-live-duplex-1');self.assertNotIn('input', duplex)
        self.assertEqual(duplex['generation_config']['thinking_level'], 'low')  # minimal is rejected.
        self.assertEqual([t['type'] for t in duplex['tools']], ['google_search', 'function'])
        self.assertIn('greet', duplex['system_instruction']);self.assertNotIn('input', self.ws.kinds())  # Duplex takes no text turns.
        with self.assertRaises(g.LiveError): g._setup('gemini', 'bad voice!', False, '')
        self.assertEqual(live['generation_config']['speech_config'], [{'voice': 'en-us-fola'}])  # An old saved name still works.
        spoken = g._setup('gemini', 'de-de-tutor-1', False, '', language='de-DE')
        self.assertEqual(spoken['generation_config']['speech_config'], [{'voice': 'de-de-tutor-1', 'language': 'de-DE'}])
        self.assertIn(g.datetime.now().strftime('%B %d, %Y'), spoken['system_instruction'])

    def test_turns_and_overlap(self):
        self.io.speaking.return_value = True
        for provider, heard in (('gemini', bytes(4)), ('duplex', b'abcd')):
            self.io.read.side_effect = [b'abcd', None]
            self.call(provider)
            sent = [e['data'] for e in self.ws.sent if e['event_type'] == 'input.audio.append']
            self.assertEqual(sent, [b64(heard)], provider)

    def test_audio_is_joined_and_interrupt_clears(self):
        part = {'event_type': 'output.audio.append', 'data': b64(b'\x01\x02' * 500)}
        self.call('gemini', *[part] * 25)
        self.assertEqual(sum(len(c.args[0]) for c in self.io.play.call_args_list), 25000)
        self.assertLess(self.io.play.call_count, 5)
        self.io.play.reset_mock();self.call('gemini', part, {'event_type': 'output.interrupted'}, IDLE)
        self.io.play.assert_not_called();self.io.interrupt.assert_called_once();self.io.listening.assert_called_once()

    def test_words_reach_the_right_handler(self):
        self.call('gemini', *said('user', 'hello'), *said('model', 'Hi there', 'm'))
        self.io.spoke.assert_called_once_with('hello');self.io.answer.assert_called_once_with('Hi there')
        self.io.spoke.reset_mock();self.call('duplex', *said('user', 'yeah'))
        self.io.heard.assert_called_once_with('yeah');self.io.spoke.assert_not_called()
        self.io.read.reset_mock();self.io.spoke.return_value = True;self.call('gemini', *said('user', 'stop talking'))
        self.io.read.assert_not_called()

    def test_draft_once_and_only_when_allowed(self):
        self.io.draft.return_value = 'Saved locally'
        ask = {'event_type': 'function_call', 'call_id': 'c', 'name': 'save_lapis_draft', 'arguments': {'text': ' research '}}
        self.call('duplex', ask, ask, {**ask, 'call_id': 'd', 'name': 'other'}, drafts=True)
        self.io.draft.assert_called_once_with('research')
        self.assertEqual([e['is_error'] for e in self.ws.sent if e['event_type'] == 'function_result'], [False, True])
        self.io.draft.reset_mock();self.call('duplex', ask);self.io.draft.assert_not_called()

    def test_errors_are_plain(self):
        for error, words in (({'code': 'invalid_request', 'message': 'API key not valid. secret'}, 'rejected this Gemini key'),
                             ({'code': 'quota_exceeded', 'message': 'secret'}, 'limit reached'),
                             ({'code': 'Odd <b>', 'message': 'secret'}, r'\(oddb\)')):
            self.ws = Wire();self.ws.events = [{'event_type': 'error', 'error': error}];self.connect.return_value = self.ws
            with self.assertRaisesRegex(g.LiveError, words) as err: g.chat('gemini', KEY, 'Fola', search=False, memory='', io=self.io)
            self.assertNotIn('secret', str(err.exception));self.assertTrue(self.ws.closed)
        with self.assertRaisesRegex(g.LiveError, 'maintenance'): self.call('duplex', {'event_type': 'interaction.requires_reconnection'})
        self.io.read.assert_not_called()

    def test_typed_live_1(self):
        step = {'event_type': 'step.start', 'index': 0, 'step': {'type': 'google_search_call'}}
        reply, used = self.ask('gemini', IDLE, *said('model', 'Checking.', 'a'), step, *said('model', 'Big news.', 'b'), IDLE)
        self.assertEqual((reply, used), ('Checking. Big news.', [{'name': 'Google Search', 'ok': True}]))
        self.assertEqual(self.ws.sent[1], {'event_type': 'input', 'content': [{'type': 'text', 'text': 'What "is" new?'}]})
        self.assertNotIn('input.audio.append', self.ws.kinds());self.assertEqual(self.ws.kinds()[-1], 'interaction.complete')
        self.assertIsNone(self.ask('gemini', *said('model', 'Hi'), IDLE)[1])  # Search allowed but not reported.
        self.assertEqual(self.ask('gemini', *said('model', 'Hi'), IDLE, search=False)[1], [])

    def test_typed_duplex(self):
        sink = Mock();sink.stopped.return_value = False
        reply, _ = self.ask('duplex', {'event_type': 'output.audio.append', 'data': b64(b'\x01\x02')}, *said('model', 'Hello'), sink=sink)
        self.assertEqual(reply, 'Hello');sink.play.assert_called_once_with(b'\x01\x02')
        self.assertIn('What \\"is\\" new?', self.ws.sent[0]['system_instruction'].replace('\\\\', '\\'));self.assertNotIn('input', self.ws.kinds())
        audio = [e['data'] for e in self.ws.sent if e['event_type'] == 'input.audio.append']
        self.assertTrue(audio and all(not any(base64.b64decode(a)) for a in audio))

    def test_typed_without_answer_or_after_stop(self):
        self.assertEqual(self.ask('gemini')[0], '')
        sink = Mock();sink.stopped.return_value = True
        self.assertEqual(self.ask('duplex', *said('model', 'Hello'), sink=sink)[0], '')
