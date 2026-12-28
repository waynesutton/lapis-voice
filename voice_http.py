"""Loopback companion for Lapis Voice. Only bundled assets are public."""
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError

import voice_code as store

STATIC = Path(__file__).resolve().parent / 'static'
PAGES = {'/': 'index.html', '/controls': 'index.html', '/guide': 'guide.html'}
ASSETS = {
    'index.html': 'text/html; charset=utf-8',
    'guide.html': 'text/html; charset=utf-8',
    'app.js': 'text/javascript; charset=utf-8',
    'app.css': 'text/css; charset=utf-8',
    'control.js': 'text/javascript; charset=utf-8',
    'control.css': 'text/css; charset=utf-8',
    'faces.js': 'text/javascript; charset=utf-8',
    'faces.css': 'text/css; charset=utf-8',
    'fonts/dm-sans-bold.woff2': 'font/woff2',
    'fonts/dm-sans-regular.woff2': 'font/woff2',
    'fonts/vt323.woff2': 'font/woff2',
    'fonts/dm-sans-OFL.txt': 'text/plain; charset=utf-8',
    'fonts/vt323-OFL.txt': 'text/plain; charset=utf-8',
}
COOKIE = 'lapis_voice'
TTL = 12 * 3600
MAX_SESSIONS = 16
MAX_BODY = 16384
PAGE_TTL = 30  # Five missed six-second polls, independent of the session lifetime.
MAX_PAGES = 64


class Rejected(Exception):
    pass


def generation():
    info = store.CODE.lstat()
    return info.st_ino, info.st_mtime_ns


@dataclass
class Page:
    label: str
    expires: float  # Zero retires this ID on pagehide, unlike an ordinary timeout.
    lease: str


class Sessions:
    def __init__(self):
        self.lock = threading.Lock()
        self.version = None
        self.tokens = {}
        self.attempts = []
        self.pages = {}
        self.next_label = 1
        self.owner = None

    def transfer(self, owner):
        self.owner = owner
        # Invalidate writes, releases and pending confirmations, even for A -> B -> A.
        for page in self.pages.values():
            if page.expires:
                page.lease = secrets.token_hex(16)

    def control(self, now, key, lease, data):
        # Called under the session lock. Never expose page IDs or session IDs.
        # Keep a bounded history for returning tabs and late polls from retired pages.
        self.pages = {k: entry for k, entry in self.pages.items() if self.tokens.get(k[0], 0) > now}
        live = {k for k, entry in self.pages.items() if entry.expires > now}
        if self.owner and self.owner not in live:
            self.transfer(None)
        if not re.fullmatch('[0-9a-f]{32}', key[1] or ''):
            raise Rejected(400, 'Refresh Voice to identify this tab.')
        page = self.pages.get(key)
        if data['action'] == 'poll':
            if page is None:
                if len(live) >= MAX_PAGES:
                    raise Rejected(429, 'Close unused Voice tabs and try again in 30 seconds.')
                if len(self.pages) >= MAX_PAGES:
                    oldest = min(self.pages, key=lambda k: self.pages[k].expires)
                    del self.pages[oldest]
                page = self.pages[key] = Page(f'Tab {self.next_label}', now + PAGE_TTL, secrets.token_hex(16))
                self.next_label += 1
            elif not page.expires:
                raise Rejected(409, 'This page closed. Reload Voice.')
            elif key not in live:
                # A watcher can expire and return without a change of controller.
                page.lease = secrets.token_hex(16)
            page.expires = now + PAGE_TTL
            live.add(key)
            # Only a sole page can acquire automatically. Never infer a reload
            # from the cookie: duplicated tabs share it too.
            if self.owner is None and len(live) == 1:
                self.transfer(key)
            return dict(active=self.owner == key, count=len(live), label=page.label,
                        controller=self.pages[self.owner].label if self.owner else None,
                        lease=page.lease)
        if key not in live or lease != page.lease:
            raise Rejected(409, 'Control changed or expired. Refresh and check which tab controls Voice.')
        if data['action'] == 'release':
            page.expires = 0
            if key == self.owner:
                self.transfer(None)
            return {'ok': True}
        if data['action'] == 'takeover':
            if data.get('confirmed') is not True or data.get('lease') != page.lease or key == self.owner:
                raise Rejected(409, 'Check which tab controls Voice and confirm again.')
            self.transfer(key)
            return {'ok': True, 'message': 'This tab now controls Voice.'}
        if key != self.owner:
            raise Rejected(409, 'This tab is watching. Take control before making changes.')

    def check(self, token, data=None, page=None, lease=None):
        action = data['action'] if data else ''
        # Do not hold this lock across a provider call or a socket write.
        with self.lock:
            now = time.monotonic()
            try:
                version = generation()
            except OSError:
                self.tokens.clear()
                raise Rejected(401, 'Check the setup code in Terminal.')
            if self.version != version:
                self.tokens.clear()
                self.attempts.clear()
                self.version = version
            if action != 'login' and self.tokens.get(token, 0) <= now:
                raise Rejected(401, 'Sign in with your setup code.')
            if action == 'logout':
                del self.tokens[token]
                return {'ok': True, 'message': 'Signed out.'}, ''
            if not action:
                return
            if action != 'login':
                result = self.control(now, (token, page), lease, data)
                if action != 'rotate':
                    return result
            code = data.get('code')
            if not isinstance(code, str) or not re.fullmatch('[0-9]{8}', code):
                raise Rejected(400, 'Enter the 8-digit setup code.')
            self.attempts = [t for t in self.attempts if t > now - 60]
            if len(self.attempts) >= 6:
                raise Rejected(429, 'Too many attempts. Wait a minute and try again.')
            self.attempts.append(now)
            if not secrets.compare_digest(code, store.code()):
                raise Rejected(403 if action == 'rotate' else 401, 'Incorrect setup code.')
            # Never attach an old-code login to a concurrent Terminal reset.
            if version != generation():
                raise Rejected(401, 'Setup code changed. Sign in again.')
            result = {'ok': True, 'message': 'Signed in.'}
            if action == 'rotate':
                new_code = store.reset()
                self.tokens.clear()
                self.version = generation()
                if not secrets.compare_digest(new_code, store.code()):
                    raise Rejected(401, 'Setup code changed. Sign in again.')
                result.update(code=new_code, message='Setup code changed. Other sessions signed out.')
            self.tokens.pop(token, None)
            if len(self.tokens) >= MAX_SESSIONS:
                del self.tokens[next(iter(self.tokens))]
            fresh = secrets.token_urlsafe(32)
            self.tokens[fresh] = now + TTL
            return result, fresh


def fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


class VoiceServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Never emit request lines, provider errors, or tracebacks to service logs.
        pass


def server(v, port=8765):
    import voice_web
    sessions = Sessions()

    class Handler(BaseHTTPRequestHandler):
        timeout = 10
        server_version = 'LapisVoice'
        sys_version = ''

        def log_message(self, *args):
            pass

        def send_error(self, code, message=None, explain=None):
            self.reply(code, {'error': 'Unsupported request.'})

        def reply(self, status, body, kind='application/json', token=None):
            if not isinstance(body, bytes):
                body = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'same-origin')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; script-src 'self'; style-src 'self'; "
                             "font-src 'self'; img-src 'self' data:; connect-src 'self'; "
                             "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            if token is not None:
                self.send_header('Set-Cookie', f'{COOKIE}={token}; Path=/api; Max-Age={TTL if token else 0}; HttpOnly; SameSite=Strict')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def header(self, name):
            values = self.headers.get_all(name, [])
            if len(values) > 1:
                raise Rejected(400, 'Duplicate header.')
            return values[0] if values else None

        def guard(self):
            port = self.server.server_port
            host = self.header('Host')
            if host not in (f'localhost:{port}', f'127.0.0.1:{port}', f'[::1]:{port}'):
                raise Rejected(403, 'Open Voice from Lapis web apps.')
            origin = self.header('Origin')
            if (self.command == 'POST' or origin is not None) and origin != 'http://' + host:
                raise Rejected(403, 'Open Voice from its own page.')
            if 'Transfer-Encoding' in self.headers or self.headers.defects:
                raise Rejected(400, 'Invalid headers.')
            if self.command == 'POST' and self.header('X-Lapis-Voice') != '1':
                raise Rejected(403, 'Use the Voice controls.')

        def read_action(self):
            kind = self.header('Content-Type') or ''
            if not re.fullmatch(r'application/json(?:; *charset=utf-8)?', kind, re.I):
                raise Rejected(415, 'Send JSON.')
            size = self.header('Content-Length') or ''
            if not re.fullmatch('[0-9]{1,10}', size):
                raise Rejected(411, 'Send the request size.')
            size = int(size)
            if not 0 < size <= MAX_BODY:
                raise Rejected(413, 'Check request size.')
            raw = self.rfile.read(size)
            try:
                data = json.loads(raw.decode('utf-8'), object_pairs_hook=fields)
                if (len(raw) != size or not isinstance(data, dict)
                        or not isinstance(data.get('action'), str)
                        or not re.fullmatch('[a-z_]{1,32}', data['action'])
                        or not all(isinstance(x, (str, bool)) for x in data.values())):
                    raise ValueError
            except (ValueError, RecursionError):
                raise Rejected(400, 'Invalid request data.')
            return data

        def dispatch(self):
            self.guard()
            if self.command != 'POST' and self.path != '/api/state':
                name = PAGES.get(self.path, self.path[1:])
                path = STATIC / name
                if (not self.path.startswith('/') or name not in ASSETS
                        or path.resolve() != path or not path.is_file()):
                    raise Rejected(404, 'Not found.')
                return self.reply(200, path.read_bytes(), ASSETS[name])
            cookies = self.header('Cookie') or ''
            found = re.findall(r'(?:^|; *)' + COOKIE + r'=([A-Za-z0-9_-]{43})(?=;|$)', cookies)
            token = found[0] if len(found) == 1 else ''
            if self.command != 'POST':
                sessions.check(token)
                return self.reply(200, voice_web.state(v))
            if self.path != '/api/action':
                raise Rejected(404, 'Not found.')
            data = self.read_action()
            action = data['action']
            # Any signed-in page can stop or sign out, even during an edit.
            if action == 'logout':
                result, fresh = sessions.check(token, data)
                return self.reply(200, result, token=fresh)
            if action in ('pause', 'stop', 'stop_answer'):
                sessions.check(token)
                return self.reply(200, {'ok': True, 'message': voice_web.action(v, data)})
            page = self.header('X-Voice-Page')
            lease = self.header('X-Voice-Lease')
            if action == 'poll':
                control = sessions.check(token, data, page, lease)
                return self.reply(200, {**voice_web.state(v), 'ok': True, 'control': control})
            if not voice_web.EDIT.acquire(blocking=False):
                raise Rejected(409, 'Voice is busy. Try again shortly.')
            fresh = None
            try:
                result = sessions.check(token, data, page, lease)
                if action in ('login', 'rotate'):
                    result, fresh = result
                elif action not in ('takeover', 'release'):
                    result = {'ok': True, 'message': voice_web.action(v, data)}
            finally:
                voice_web.EDIT.release()
            self.reply(200, result, token=fresh)

        def do_GET(self):
            try:
                try:
                    self.dispatch()
                except Rejected as error:
                    status, message = error.args
                    self.reply(status, {'error': message})
                except (voice_web.Invalid, v.InputError) as error:
                    self.reply(400, {'error': str(error)})
                except HTTPError as error:
                    self.reply(502, {'error': v.api_error(error)})
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            except Exception:
                self.reply(500, {'error': 'Voice could not complete that request. Try again.'})

        do_HEAD = do_POST = do_GET

    return VoiceServer(('127.0.0.1', port), Handler)
