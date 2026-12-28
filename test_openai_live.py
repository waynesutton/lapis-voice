"""Offline tests: no app import, hardware, credentials, or network."""
import base64
import json
import unittest
from unittest.mock import Mock, patch

import openai_live as live

# Built at run time so no line in the repository looks like a credential.
KEY = 'o' * 24


class Wire:
    status = 101

    def __init__(self):
        self.events = [{'type': 'session.started', 'session': {}}]
        self.sent = []
        self.closed = False
        self.sock = Mock()
        self.sock.pending.side_effect = lambda: len(self.events)

    def settimeout(self, value):
        self.timeout = value

    def recv(self):
        if not self.events:
            raise OSError('unexpected read')
        return json.dumps(self.events.pop(0))

    def send(self, value):
        event = json.loads(value)
        self.sent.append(event)
        if event['type'] == 'session.close':
            self.events.append({'type': 'session.closed'})

    def close(self, timeout):
        self.closed = True

    def shutdown(self):
        self.closed = True


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.ws = Wire()
        self.connect = self.enterContext(patch.object(live.websocket, 'create_connection', return_value=self.ws))
        self.enterContext(patch.object(live.select, 'select', return_value=([], [], [])))
        self.io = Mock()
        self.io.stopped.return_value = self.io.speaking.return_value = False
        self.io.ready.return_value = True
        self.io.read.return_value = None

    def call(self, voice='marin', key=KEY, search=False, memory=''):
        live.chat(key, voice, search=search, memory=memory, io=self.io)

    def test_configuration_and_pcm(self):
        self.io.read.side_effect = [b'\x01', b'\x02\x03', b'\x04', None]
        self.call()
        self.assertEqual(self.connect.call_args.args, ('wss://api.openai.com/v1/live/sessions',))
        self.assertEqual(self.connect.call_args.kwargs['redirect_limit'], 0)
        self.assertIs(self.connect.call_args.kwargs['suppress_origin'], True)
        self.assertEqual(self.connect.call_args.kwargs['http_no_proxy'], ['*'])
        self.assertEqual(self.connect.call_args.kwargs['header'], {'Authorization': 'Bearer ' + KEY})
        start, first, second, close = self.ws.sent
        self.assertEqual(start['type'], 'session.start')
        session = start['session']
        self.assertEqual(session['model'], 'gpt-live-1.2')
        self.assertEqual(session['audio'], {'format': {'type': 'audio/pcm', 'rate': 16000}, 'output': {'voice': 'marin'}})
        self.assertFalse(session['store'])
        self.assertEqual(session['speech_eagerness'],'low')
        self.assertIn('wait silently',session['instructions'])
        self.assertNotIn('delegation', session)
        self.assertNotIn(KEY, str(self.ws.sent))
        for chunk in first, second:
            self.assertEqual(chunk['type'], 'session.input_audio.append')
        self.assertEqual(base64.b64decode(first['audio']) + base64.b64decode(second['audio']), bytes(range(1, 5)))
        self.assertEqual(close, {'type': 'session.close'})
        self.assertFalse(self.ws.events)
        self.assertTrue(self.ws.closed)
        self.io.finish.assert_called_once()

    def test_preferences_and_opt_in(self):
        self.call('cedar', search=True, memory='Use metric')
        session = self.ws.sent[0]['session']
        self.assertNotIn('Use metric', session['instructions'])
        self.assertEqual(session['input'][0]['role'], 'user')
        self.assertIn('Use metric', session['input'][0]['content'][0]['text'])
        self.assertEqual(session['delegation']['responses']['tools'], [{'type': 'web_search'}])
        self.assertNotIn('delegation', live._session('cedar', 'false', ''))

    def test_reject_before_connect(self):
        self.assertEqual(len(set(live.VOICES)), 48)
        self.assertIn(live.DEFAULT_VOICE, live.VOICES)
        with self.assertRaises(live.LiveError):
            self.call('Marin')
        with self.assertRaises(live.LiveError):
            self.call(key='not-a-key\r\nX: header')
        with patch.object(live.websocket, 'isEnabledForTrace', return_value=True):
            with self.assertRaises(live.LiveError):
                self.call()
        self.io.ready.return_value = False
        self.call()
        self.connect.assert_not_called()

    def test_full_duplex_no_command_from_fragment_or_backend(self):
        self.io.speaking.return_value = True
        self.ws.events.extend([
            {'type': 'session.output_audio.delta', 'delta': 'AQI='},
            {'type': 'session.input_transcript.delta', 'delta': 'pause'},
            {'type': 'session.input_transcript.delta', 'delta': ' the show'},
            {'type': 'response.event', 'event': {'type': 'response.output_text.delta', 'delta': 'ignored'}},
            {'type': 'session.output_transcript.delta', 'delta': 'I cannot'},
            {'type': 'session.output_transcript.delta', 'delta': ' do that.'},
            {'type': 'session.closed'},
        ])
        self.call()
        self.io.play.assert_called_once_with(b'\x01\x02')
        self.io.activity.assert_called()
        self.io.interrupt.assert_called()
        self.io.spoke.assert_not_called()
        self.io.answer.assert_called_once_with('I cannot do that.')
        self.assertEqual(len(self.ws.sent), 1)

    def test_lost_visibility_during_read(self):
        def read():
            self.io.ready.return_value = False
            self.ws.events.append({'type': 'session.output_audio.delta', 'delta': 'AQI='})
            return b'\x01\x02'
        self.io.read.side_effect = read
        self.call()
        self.io.play.assert_not_called()
        self.assertEqual([e['type'] for e in self.ws.sent], ['session.start', 'session.close'])

    def test_handshake_and_error_redaction(self):
        self.ws.status = 302
        with self.assertRaises(live.LiveError):
            self.call()
        self.assertFalse(self.ws.sent)
        self.connect.side_effect = live.websocket.WebSocketBadStatusException('private-message', 401)
        with self.assertRaisesRegex(live.LiveError, '401') as err:
            self.call()
        self.assertNotIn('private-message', str(err.exception))

    def typed(self, events, search=True, question='What "is" new?'):
        self.ws.events += events
        now = [0.0]
        def tick():
            now[0] += .02
            return now[0]
        with patch.object(live, 'monotonic', tick), patch.object(live, 'sleep'):
            return live.ask_typed(KEY, 'marin', question, search=search)

    def test_typed_question(self):
        def inner(kind, **kw):
            return {'type': 'response.event', 'delegation_id': 'd', 'event': {'type': kind, **kw}}
        reply, used = self.typed([
            {'type': 'session.output_transcript.delta', 'delta': 'Checking.'},
            inner('response.created'),
            inner('response.output_item.done', item={'type': 'web_search_call', 'status': 'completed'}),
            inner('response.completed'),
            {'type': 'session.output_audio.delta', 'delta': 'AAAA'},
            {'type': 'session.output_transcript.delta', 'delta': 'Big news.'}])
        self.assertEqual(reply, 'Checking. Big news.')
        self.assertEqual(used, [{'name': 'OpenAI web search', 'ok': True}])
        session = self.ws.sent[0]['session']
        self.assertEqual(session['input'], [])
        self.assertEqual(session['delegation']['responses']['tools'], [{'type': 'web_search'}])
        asked = [m for m in self.ws.sent if m['type'] == 'session.thinking.append']
        self.assertEqual(len(asked), 1)
        self.assertIn('What \\"is\\" new?', asked[0]['content'])
        audio = [m['audio'] for m in self.ws.sent if m['type'] == 'session.input_audio.append']
        self.assertTrue(audio and all(not any(base64.b64decode(a)) for a in audio))
        self.assertEqual(self.ws.sent[-1], {'type': 'session.close'})
        self.assertTrue(self.ws.closed)
        self.io.play.assert_not_called()
        self.io.read.assert_not_called()

    def test_typed_question_with_shared_notes(self):
        with patch.object(live, 'monotonic', side_effect=range(100)), patch.object(live, 'sleep'):
            live.ask_typed(KEY, 'marin', 'Name?', search=False, notes='Call me Sam')
        history = self.ws.sent[0]['session']['input']
        self.assertEqual([m['role'] for m in history], ['user'])
        self.assertIn('Call me Sam', history[0]['content'][0]['text'])

    def test_typed_question_without_search_or_answer(self):
        reply, used = self.typed([], search=False)
        self.assertEqual((reply, used), ('', []))
        self.assertNotIn('delegation', self.ws.sent[0]['session'])
        self.assertTrue(self.ws.closed)

    def test_transport_only(self):
        live.check_connection(KEY)
        self.assertIs(self.connect.call_args.kwargs['suppress_origin'],True)
        self.assertEqual(self.connect.call_args.kwargs['redirect_limit'],0)
        self.assertFalse(self.ws.sent);self.assertTrue(self.ws.closed)
        self.io.read.assert_not_called()

    def test_permission_denial_distinct_from_invalid_key(self):
        self.connect.side_effect=live.websocket.WebSocketBadStatusException('private-message',403)
        with self.assertRaisesRegex(live.LiveError,'403') as err:live.check_connection(KEY)
        self.assertNotIn('private-message',str(err.exception));self.assertFalse(self.ws.sent)

    def test_rejected_start_never_reads_mic(self):
        self.ws.events = [{'type': 'error', 'error': {'message': 'private-message'}}]
        with self.assertRaises(live.LiveError) as err:
            self.call()
        self.assertNotIn('private-message', str(err.exception))
        self.io.read.assert_not_called()
        self.assertTrue(self.ws.closed)

    def test_start_deadline(self):
        with patch.object(live, 'monotonic', side_effect=[0, 9]):
            with self.assertRaisesRegex(live.LiveError, 'timed out'):
                self.call()
        self.io.read.assert_not_called()
        self.assertTrue(self.ws.closed)

    def test_non_native_format_is_rejected(self):
        self.ws.events[0]['session']['audio'] = {'format': {'type': 'audio/pcm', 'rate': 24000}}
        with self.assertRaisesRegex(live.LiveError, 'audio format'):
            self.call()
        self.io.read.assert_not_called()
        self.assertTrue(self.ws.closed)

    def test_invalid_audio_fails_closed(self):
        self.ws.events.append({'type': 'session.output_audio.delta', 'delta': 'AA=='})
        with self.assertRaises(live.LiveError):
            self.call()
        self.io.play.assert_not_called()
        self.io.finish.assert_called_once()
        self.assertTrue(self.ws.closed)


if __name__ == '__main__':
    unittest.main()
