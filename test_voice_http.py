"""Real HTTP over disposable loopback, fake voice, assets and credentials only."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import voice_http as httpd


class VoiceHTTPTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        assets = root / 'static'
        assets.mkdir()
        for name in ('index.html', 'guide.html', 'app.js', 'control.css', 'control.js',
                     'faces.js', 'faces.css'):
            (assets / name).write_text(name)
        (assets / 'app.css').symlink_to(root / 'code')
        self.store = SimpleNamespace(CODE=root / 'code')
        self.store.code = self.store.CODE.read_text
        self.store.reset = self.reset
        self.code = self.reset()
        self.web = SimpleNamespace(Invalid=type('Invalid', (Exception,), {}), EDIT=threading.RLock(),
                                   state=Mock(return_value={'paused': True}), action=Mock(return_value='Saved.'))
        self.voice = SimpleNamespace(InputError=type('InputError', (Exception,), {}),
                                     api_error=Mock(return_value='Provider unavailable.'))
        mocked = patch.multiple(httpd, STATIC=assets, store=self.store)
        mocked.start()
        self.addCleanup(mocked.stop)
        with patch.dict(sys.modules, voice_web=self.web):
            srv = httpd.server(self.voice, 0)
        self.assertEqual(srv.server_address[0], '127.0.0.1')
        self.addr = srv.server_address
        self.origin = 'http://127.0.0.1:%s' % srv.server_port
        self.addCleanup(srv.server_close)
        worker = threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(srv.shutdown)
        self.cookie = ''
        self.page = 'a' * 32
        self.lease = ''

    def reset(self):
        temp = self.store.CODE.with_suffix('.tmp')
        code = '12345678' if not self.store.CODE.exists() else '87654321'
        temp.write_text(code)
        temp.replace(self.store.CODE)
        return code

    def request(self, status, body=None, path=None, **headers):
        path = path or ('/api/state' if body is None else '/api/action')
        default = {'Cookie': self.cookie}
        if body is not None:
            default.update({'Content-Type': 'application/json', 'X-Lapis-Voice': '1', 'Origin': self.origin,
                            'X-Voice-Page': self.page, 'X-Voice-Lease': self.lease})
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
        conn = http.client.HTTPConnection(*self.addr, timeout=2)
        try:
            conn.request('GET' if body is None else 'POST', path, body, default | headers)
            response = conn.getresponse()
            result = response.read()
            self.assertEqual(response.status, status, result)
            self.assertEqual(response.getheader('Cache-Control'), 'no-store')
            self.assertEqual(response.getheader('Referrer-Policy'), 'same-origin')
            self.assertIn("frame-ancestors 'none'", response.getheader('Content-Security-Policy'))
            cookie = response.getheader('Set-Cookie')
            if cookie:
                for flag in ('HttpOnly', 'SameSite=Strict', 'Path=/api'):
                    self.assertIn(flag, cookie)
                self.cookie = cookie.split(';')[0]
            if response.getheader('Content-Type') == 'application/json':
                result = json.loads(result)
                if status >= 400:
                    self.assertEqual(set(result), {'error'})
            return result
        finally:
            conn.close()

    def login(self):
        self.assertTrue(self.request(200, {'action': 'login', 'code': self.code})['ok'])
        return self.cookie

    def poll(self):
        data = self.request(200, {'action': 'poll'})
        self.assertTrue(data['ok'] and data['paused'])
        self.lease = data['control']['lease']
        return data['control']

    def takeover(self, status=200, **changes):
        return self.request(status, {'action': 'takeover', 'lease': self.lease, 'confirmed': True} | changes)

    def test_public_assets_only(self):
        for path, expected in [('/', b'index.html'), ('/controls', b'index.html'),
                               ('/guide', b'guide.html'), ('/app.js', b'app.js'),
                               ('/control.js', b'control.js'), ('/control.css', b'control.css'),
                               ('/faces.js', b'faces.js'), ('/faces.css', b'faces.css')]:
            self.assertEqual(self.request(200, path=path), expected)
        for path in ('/code', '/../code', '/app.css', '/voice.py', '/api/action'):
            self.request(404, path=path)

    def test_auth_and_rotation(self):
        self.request(401)
        self.request(401, {'action': 'rotate', 'code': self.code})
        self.request(401, {'action': 'talk'})
        self.request(401, {'action': 'services', 'services': 'gmail'})
        self.request(401, {'action': 'check_services'})
        self.request(401, {'action': 'agent_test', 'text': 'hi'})
        self.request(401, {'action': 'agent_tools'})
        self.web.action.assert_not_called()
        self.web.state.assert_not_called()
        old = self.login()
        self.cookie = ''
        other = self.login()
        self.poll()
        self.request(403, {'action': 'rotate', 'code': '00000000'})
        result = self.request(200, {'action': 'rotate', 'code': self.code})
        self.assertNotEqual(result['code'], self.code)
        self.assertEqual(result['code'], self.store.code())
        self.request(401, Cookie=old)
        self.request(401, Cookie=other)
        self.assertTrue(self.request(200)['paused'])
        current = self.cookie
        self.request(200, {'action': 'logout'})
        self.request(401, Cookie=current)

    def test_terminal_reset_and_expiry(self):
        self.login()
        self.code = self.reset()
        self.request(401)
        self.login()
        self.store.CODE.write_text('99999999')
        os.utime(self.store.CODE, (1, 1))
        self.request(401)
        self.code = self.store.code()
        clock = Mock(return_value=100)
        with patch.object(httpd, 'time', SimpleNamespace(monotonic=clock)):
            self.login()
            clock.return_value = 100 + 12 * 3600 - 1
            self.request(200)
            clock.return_value += 1
            self.request(401)

    def test_session_limit(self):
        with patch.object(httpd, 'MAX_SESSIONS', 2):
            first = self.login()
            self.cookie = ''
            second = self.login()
            self.cookie = ''
            self.login()
            self.request(401, Cookie=first)
            self.request(200, Cookie=second)
            self.request(200)

    def test_limit(self):
        for _ in range(6):
            self.request(401, {'action': 'login', 'code': '00000000'})
        self.request(429, {'action': 'login', 'code': self.code})

    def test_guards(self):
        self.login()
        data = {'action': 'talk'}
        self.request(403, Host='example.invalid')
        self.request(403, data, Origin='null')
        self.request(403, data, Origin='http://localhost:1')
        self.request(403, data, **{'X-Lapis-Voice': ''})
        self.request(415, data, **{'Content-Type': 'text/plain'})
        self.request(413, b'x' * (httpd.MAX_BODY + 1))
        for bad in (b'[]', b'{', b'{"action":"talk","action":"stop"}', {'action': False},
                    {'action': 'login', 'code': 12345678}, {'action': 'talk', 'text': []}):
            self.request(400, bad)
        self.web.action.assert_not_called()

    def test_poll_auth_and_page_required(self):
        for action in ('poll', 'takeover', 'release', 'stop', 'pause', 'logout'):
            self.request(401, {'action': action})
        self.login()
        poll = {'action': 'poll'}
        self.request(403, poll, Origin='null')
        self.request(403, poll, **{'X-Lapis-Voice': ''})
        for invalid in ('', 'user supplied text', 'b' * 33):
            self.request(400, poll, **{'X-Voice-Page': invalid})
        self.web.state.assert_not_called()
        self.request(200)  # GET stays read-only and cannot acquire a lease.
        self.request(409, {'action': 'talk'})
        self.poll()
        self.request(400, {'action': 'talk'}, **{'X-Voice-Page': ''})
        self.request(409, {'action': 'talk'}, **{'X-Voice-Lease': ''})
        self.web.action.assert_not_called()

    def test_tabs_one_cookie_and_explicit_takeover(self):
        self.login()
        first = self.poll()
        self.assertTrue(first['active'])
        self.assertEqual(first['count'], 1)
        self.page = 'b' * 32
        self.lease = ''  # A duplicated document starts fresh, even with the same cookie.
        second = self.poll()
        self.assertFalse(second['active'])
        self.assertEqual(second['count'], 2)
        self.assertNotEqual(first['label'], second['label'])
        self.assertNotEqual(first['lease'], second['lease'])
        self.assertEqual(first['label'], second['controller'])
        self.assertNotIn('a' * 32, str(second))
        self.assertNotIn(self.cookie.split('=')[1], str(second))
        for action in ('resume', 'talk', 'memory', 'draft', 'send', 'check_services', 'preview_light',
                       'rotate', 'future_write'):
            self.request(409, {'action': action, 'code': self.code})
        self.request(409, {'action': 'takeover'})
        self.takeover(409, confirmed='true')
        self.takeover(409, lease='stale')
        self.request(403, {'action': 'takeover', 'confirmed': True, 'lease': self.lease}, Origin='null')
        with self.web.EDIT:
            self.takeover(409)
        self.takeover()
        self.takeover(409)  # Stale confirmation cannot be replayed.
        self.assertTrue(self.poll()['active'])
        self.page = 'a' * 32
        self.assertFalse(self.poll()['active'])
        self.request(409, {'action': 'talk'})
        self.takeover()
        self.assertTrue(self.poll()['active'])
        self.request(409, {'action': 'talk'}, **{'X-Voice-Lease': first['lease']})
        self.web.action.assert_not_called()
        self.request(200, {'action': 'talk'})
        self.web.action.assert_called_once()

    def test_different_sessions_and_safety(self):
        owner = self.login()
        self.poll()
        self.cookie = ''
        viewer = self.login()
        self.assertFalse(self.poll()['active'])  # Even if the two page IDs match.
        self.request(409, {'action': 'release'}, Cookie=owner)  # The lease is session-bound too.
        self.request(409, {'action': 'resume'})
        with self.web.EDIT:
            for action in ('stop', 'pause'):
                self.request(200, {'action': action}, **{'X-Voice-Page': ''})
            self.request(200, {'action': 'logout'})
        self.request(401, {'action': 'poll'}, Cookie=viewer)
        self.cookie = owner
        self.assertEqual(self.poll()['count'], 1)
        self.request(200, {'action': 'talk'})

    def test_owner_logout_leaves_one_watcher(self):
        owner = self.login()
        self.poll()
        self.cookie = ''
        viewer = self.login()
        self.assertFalse(self.poll()['active'])
        stale = self.lease
        self.request(200, {'action': 'logout'}, Cookie=owner)
        self.cookie = viewer
        self.assertTrue(self.poll()['active'])
        self.request(409, {'action': 'talk'}, **{'X-Voice-Lease': stale})
        self.request(200, {'action': 'talk'})

    def test_stale_lease_and_presence(self):
        clock = Mock(return_value=100)
        with patch.object(httpd, 'time', SimpleNamespace(monotonic=clock)):
            self.login()
            self.poll()
            clock.return_value += httpd.PAGE_TTL - 1
            self.assertTrue(self.poll()['active'])
            clock.return_value += 2
            self.request(200, {'action': 'talk'})
            self.page = 'b' * 32
            self.assertFalse(self.poll()['active'])
            clock.return_value += httpd.PAGE_TTL - 2
            self.request(200)  # Reading state doesn't renew control.
            self.takeover(409)
            remaining = self.poll()
            self.assertEqual(remaining['count'], 1)
            self.assertTrue(remaining['active'])
            self.assertEqual(remaining['controller'], remaining['label'])
            self.request(200, {'action': 'talk'})
            self.page = 'a' * 32
            self.lease = ''
            self.assertFalse(self.poll()['active'])  # Another tab now holds the lease.
            stale = self.lease
            clock.return_value += httpd.PAGE_TTL
            returning = self.poll()  # A hidden page can reclaim when alone.
            self.assertTrue(returning['active'])
            self.assertEqual(returning['label'], 'Tab 1')
            self.assertNotEqual(stale, returning['lease'])
            self.request(409, {'action': 'talk'}, **{'X-Voice-Lease': stale})
            self.request(200, {'action': 'talk'})

    def test_watchers_cannot_ask(self):
        self.login()
        self.poll()
        self.request(200, {'action': 'agent_test', 'text': 'hi', 'speak': True})
        self.page = 'b' * 32
        self.poll()
        self.request(409, {'action': 'agent_test', 'text': 'hi', 'speak': True})
        self.assertEqual(self.web.action.call_count, 1)
        self.request(200, {'action': 'stop'})

    def test_sole_owner_after_hidden_timeout(self):
        clock = Mock(return_value=100)
        with patch.object(httpd, 'time', SimpleNamespace(monotonic=clock)):
            self.login()
            first = self.poll()
            clock.return_value += httpd.PAGE_TTL
            self.request(409, {'action': 'talk'})
            self.request(409, {'action': 'release'})
            again = self.poll()
            self.assertTrue(again['active'])
            self.assertEqual(again['count'], 1)
            self.assertNotEqual(first['lease'], again['lease'])
            for action in ('talk', 'release', 'takeover'):
                self.request(409, {'action': action}, **{'X-Voice-Lease': first['lease']})
            self.request(200, {'action': 'talk'})
            clock.return_value += httpd.PAGE_TTL
            self.lease = ''
            self.assertTrue(self.poll()['active'])

    def test_release_reload_and_late_poll(self):
        self.login()
        self.poll()
        old = {'X-Voice-Page': self.page, 'X-Voice-Lease': self.lease}
        self.request(200, {'action': 'release'})
        self.request(409, {'action': 'release'})
        self.request(409, {'action': 'poll'})  # In flight before pagehide.
        self.request(409, {'action': 'talk'})
        self.page = 'b' * 32
        self.lease = ''
        reloaded = self.poll()
        self.assertEqual(reloaded['count'], 1)
        self.assertTrue(reloaded['active'])
        self.assertNotEqual(reloaded['lease'], old['X-Voice-Lease'])
        self.request(409, {'action': 'release'}, **old)
        self.request(409, {'action': 'release'}, **{'X-Voice-Lease': old['X-Voice-Lease']})
        self.assertEqual(self.poll(), reloaded)
        self.web.action.assert_not_called()

    def test_release_after_new_document_poll(self):
        self.login()
        self.poll()
        old = {'X-Voice-Page': self.page, 'X-Voice-Lease': self.lease}
        self.page = 'b' * 32
        self.lease = ''
        self.assertFalse(self.poll()['active'])  # Cannot distinguish a duplicate yet.
        self.request(409, {'action': 'talk'})
        self.request(200, {'action': 'release'}, **old)
        self.request(409, {'action': 'talk'})  # Must poll for a fresh lease.
        self.assertTrue(self.poll()['active'])
        self.request(409, {'action': 'release'}, **old)
        self.request(200, {'action': 'talk'})

    def test_release_guards_and_takeover_race(self):
        self.login()
        self.poll()
        release = {'action': 'release'}
        old = {'X-Voice-Page': self.page, 'X-Voice-Lease': self.lease}
        for status, headers in [(403, {'Origin': 'null'}), (403, {'Origin': 'http://localhost:1'}),
                                (403, {'X-Lapis-Voice': ''}), (415, {'Content-Type': 'text/plain'}),
                                (400, {'X-Voice-Page': ''}), (409, {'X-Voice-Lease': ''}),
                                (409, {'X-Voice-Page': 'b' * 32})]:
            self.request(status, release, **headers)
        with self.web.EDIT:
            self.request(409, release)
        self.page = 'b' * 32
        self.assertFalse(self.poll()['active'])
        self.request(409, release, **{'X-Voice-Lease': old['X-Voice-Lease']})
        self.takeover()
        self.request(409, release, **old)
        self.assertTrue(self.poll()['active'])
        self.page = 'a' * 32
        self.poll()
        self.takeover()
        self.request(409, release, **old)  # A -> B -> A cannot revive an old release.
        self.assertTrue(self.poll()['active'])
        self.web.action.assert_not_called()

    def test_multiple_watchers_no_automatic_takeover(self):
        self.login()
        self.poll()
        old = {'X-Voice-Page': self.page, 'X-Voice-Lease': self.lease}
        for page in ('b', 'c'):
            self.page = page * 32
            self.assertFalse(self.poll()['active'])
        self.request(200, {'action': 'release'}, **old)
        watching = self.poll()
        self.assertFalse(watching['active'])
        self.assertIsNone(watching['controller'])
        self.assertEqual(watching['count'], 2)
        self.request(409, {'action': 'talk'})
        self.takeover(409, confirmed=False)
        self.takeover()
        owner = self.poll()
        self.page = 'b' * 32
        self.assertFalse(self.poll()['active'])
        self.request(200, {'action': 'release'})  # Watcher can only retire itself.
        self.page = 'c' * 32
        self.assertEqual(self.poll(), dict(owner, count=1))
        self.web.action.assert_not_called()

    def test_stale_watcher_confirmation_and_release(self):
        clock = Mock(return_value=100)
        with patch.object(httpd, 'time', SimpleNamespace(monotonic=clock)):
            self.login()
            self.poll()
            self.page = 'b' * 32
            self.assertFalse(self.poll()['active'])
            stale = self.lease
            clock.return_value += httpd.PAGE_TTL - 1
            self.page = 'a' * 32
            self.assertTrue(self.poll()['active'])
            clock.return_value += 1
            self.page = 'b' * 32
            self.assertFalse(self.poll()['active'])
            self.assertNotEqual(stale, self.lease)
            self.takeover(409, lease=stale)
            self.request(409, {'action': 'release'}, **{'X-Voice-Lease': stale})
            self.assertFalse(self.poll()['active'])

    def test_presence_bounded(self):
        self.login()
        with patch.object(httpd, 'MAX_PAGES', 1):
            self.poll()
            self.request(429, {'action': 'poll'}, **{'X-Voice-Page': 'b' * 32})
            self.assertTrue(self.poll()['active'])

    def test_busy_and_errors(self):
        self.login()
        self.poll()
        with self.web.EDIT:
            self.request(409, {'action': 'talk'})
            for action in ('pause', 'stop'):
                self.assertEqual(self.request(200, {'action': action})['message'], 'Saved.')
        self.web.action.side_effect = self.web.Invalid('Choose a provider.')
        self.assertEqual(self.request(400, {'action': 'talk'})['error'], 'Choose a provider.')
        self.web.action.side_effect = HTTPError('private', 403, 'private', {}, None)
        self.assertEqual(self.request(502, {'action': 'talk'})['error'], 'Provider unavailable.')
        self.web.action.side_effect = RuntimeError('private')
        self.assertNotIn('private', self.request(500, {'action': 'talk'})['error'])


if __name__ == '__main__':
    unittest.main()
