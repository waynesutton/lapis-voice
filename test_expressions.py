"""Offline face regressions: no worker, settings, D-Bus, mic or display."""
import hashlib
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import expressions as faces
import voice_web as web

# Import just the drawing function without loading the audio runtime or credentials.
with patch.dict(sys.modules, voice=SimpleNamespace()):
    import voice  # noqa: F401  Adds runtime/ to the path before dbus-fast is needed.
from lapis_face import draw


class Expressions(unittest.TestCase):
    def setUp(self):
        state = patch.multiple(faces, monotonic=lambda: 100, cue=('neutral', 0), preview_at=0)
        state.start()
        self.addCleanup(state.stop)
        self.motion = SimpleNamespace(x=0, y=0, roll=0)
        self.face = faces.Expression()

    def frame(self, t=0, phase='idle', busy=False, mouth=0, failed=False):
        return self.face.frame(100+t, self.motion, phase, busy, mouth, failed)

    def test_original_pixels(self):
        # Device renderer snapshots from before the new poses, including yawn/rest.
        expected = {
            'neutral': '9536a0dd9ded062750f8', 'warm': 'b40cdfe93d7be5a72615',
            'curious': '862f9448b2645da44e81', 'delighted': 'dc2dfe1c9242b3f66e2c',
            'unsure': 'de05b30e5dd02a1e7468', 'surprised': '01cff1f52e7bc68229e3',
            'calm': '26a6d08ec4782884ec7d', 'doze': '1f4c677c70aba52f5039',
        }
        for name, snapshot in expected.items():
            self.face = faces.Expression()
            if name == 'doze':
                faces.preview_sleep()
            else:
                faces.feel(name, 8)
            digest = hashlib.sha256()
            for i in (0, 1, 3, 6, 9, 12, 16, 19, 21, 27, 35, 44, 51, 60, 66, 80, 105, 135):
                digest.update(draw(*self.frame(.05*i)))
            self.assertEqual(digest.hexdigest()[:20], snapshot, name)

    def test_gallery_matches_device(self):
        src = (Path(__file__).parent / 'static/faces.js').read_text()
        rows = re.findall(r'^    (\w+):\s*\[([-0-9., ]+)\]', src, re.M)
        self.assertEqual([key for key, _ in rows], list(faces.POSES))
        for key, params in rows:
            self.assertEqual(tuple(map(float, params.split(','))), faces.POSES[key])

    def test_previews(self):
        for name in ('reading', 'done', 'error', 'thinking', 'listening', 'speaking'):
            self.face = faces.Expression()
            faces.feel(name, 4)
            samples = [self.frame(i/20, busy=True) for i in range(40)]
            self.assertEqual(self.face.name, name)
            self.assertEqual(bool(samples[0][5]), name == 'thinking')
            self.assertGreater(len(set(samples)), 5, name)
            if name == 'reading':
                self.assertLess(samples[0][0], samples[25][0])
                self.assertEqual(samples[0][0], samples[33][0])
            if name == 'speaking':
                self.assertGreater(len({s[6] for s in samples}), 5)
            for s in samples:
                self.assertEqual(len(draw(*s)), 12000)
            self.frame(4)
            self.assertEqual(self.face.name, 'neutral')

    def test_auto_cues_and_real_mouth(self):
        self.frame(phase='listen')
        self.assertEqual(self.face.name, 'listening')
        self.assertEqual(len(self.frame(1, 'think')[5]), 3)
        self.assertEqual(self.face.name, 'thinking')
        for t, level in enumerate([0, 19, 0], 2):
            self.assertEqual(self.frame(t, 'speaking', mouth=level)[6], level)
            self.assertEqual(self.face.name, 'speaking')
        self.frame(5, busy=True)
        self.assertEqual(self.face.name, 'reading')  # The agent is working. Thinking is for calls.
        xs = [self.frame(5+i/20, busy=True)[0] for i in range(1, 60)]
        self.assertGreater(max(xs)-min(xs), 25)
        self.frame(6, failed=True)
        self.assertEqual(self.face.name, 'error')
        self.frame(9, failed=True)
        self.assertEqual(self.face.name, 'neutral')

    def test_doze_and_wake(self):
        self.frame()
        self.assertEqual(self.frame(905, failed=True), faces.doze(5))
        self.assertEqual(len(self.frame(905.1, busy=True)), 10)  # Work wakes it and keeps it awake.
        self.frame(2500, busy=True)
        self.assertEqual(self.face.name, 'reading')
        self.assertEqual(len(self.frame(2500+899)), 10)
        self.assertEqual(self.frame(2500+905), faces.doze(5))
        with patch.object(faces, 'preview_at', 4100):  # A sleep preview still plays while the agent works.
            self.assertEqual(self.frame(4003, busy=True), faces.doze(3))
            self.assertEqual(len(self.frame(4007, busy=True)), 10)
        self.face = faces.Expression()
        self.frame()
        self.assertEqual(self.frame(905), faces.doze(5))
        self.assertEqual(len(self.frame(906, 'listen')), 10)
        self.assertEqual(self.face.name, 'listening')

    def test_preview_gate(self):
        v = SimpleNamespace(visible=False, active=lambda: False)
        look = dict(action='look', look='reading')
        for action in (look, dict(action='doze')):
            with self.assertRaises(web.Invalid):
                web.action(v, action)
            with patch.multiple(v, visible=True, active=lambda: True), self.assertRaises(web.Invalid):
                web.action(v, action)
        v.visible = True
        with self.assertRaises(web.Invalid):
            web.action(v, dict(action='look', look='unknown'))
        self.assertEqual(faces.cue, ('neutral', 0))
        self.assertEqual(faces.preview_at, 0)
        web.action(v, look)
        self.assertEqual(faces.cue, ('reading', 104))
        web.action(v, dict(action='doze'))
        self.assertEqual(self.frame(5), faces.doze(5))
