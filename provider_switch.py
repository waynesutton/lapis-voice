"""Device controls: swipe sideways for the call provider or up for "Hey Lapis", then press to confirm.

A swipe only changes what is shown. A press counts only when its button goes down and up
while the same name is on the screen. The sensor is used as a button, never to identify anyone.
"""
import base64, zlib
from functools import lru_cache
import expressions

A_DOWN, A_UP, PAD_DOWN, PAD_UP, UP, LEFT, RIGHT = 1, 2, 3, 4, 5, 7, 8
CANCELED = 256
ORDER = ('gemini', 'openai', 'elevenlabs')  # Duplex 1 is chosen only in Setup.
NAMES = {'gemini': 'Gemini Live', 'openai': 'OpenAI Live', 'elevenlabs': 'ElevenLabs'}
WAKE = {'on': True, 'off': False}  # What a press will do, never "the opposite of now".
# Why "Hey Lapis" can't work, in words that fit the screen. Shown until it is fixed.
SOUND = {'mic': ('Mic muted', 'Turn on Onboard mic in menu', False),
         'speaker': ('Speaker muted', 'Turn up Speaker in menu', False),
         'both': ('Muted', 'Turn on mic and speaker', False),
         'source': ('Check the mic', 'Choose Onboard mic in menu', False)}
WAIT, SAID, STALE, LIFT = 4, 2.4, 1.5, 40


class Chooser:
    def __init__(self, voice):
        self.voice = voice
        self.lift = 0
        self.close()

    def close(self):
        self.choice = self.seen = self.held = self.note = None
        self.sent = {}
        self.until = 0
        self.waking = False

    def options(self):
        return [p for p in ORDER if self.voice.configured(p)]

    def say(self, name, hint, t):
        self.close()
        self.note, self.until = (name, hint, False), t + SAID

    def view(self, t):
        """What to show now: name, hint and whether to draw arrows."""
        if self.until and (t >= self.until or self.voice.active()):
            self.close()
        if self.waking and not self.voice.enabled or self.choice in WAKE and WAKE[self.choice] == self.voice.enabled:
            self.close()  # Changed somewhere else, so what is shown is no longer true.
        warning = SOUND.get(self.voice.blocked) if self.voice.enabled and not self.voice.active() else None
        if self.waking and not warning:
            return 'Hey Lapis: On', 'Say "Hey Lapis"' if self.voice.status.startswith('Ready') else 'Starting...', False
        if self.choice in WAKE:
            return ('Hey Lapis: Off', 'Press to turn on', False) if WAKE[self.choice] else ('Hey Lapis: On', 'Press to turn off', False)
        if not self.choice:
            return self.note or warning
        return NAMES[self.choice], 'In use now' if self.choice == self.voice.panel.selected() else 'Press to use', True

    def drawn(self, sequence):
        self.sent = {**{k: v for k, v in self.sent.items() if k > sequence - 8}, sequence: self.choice}

    def presented(self, sequence):
        self.seen = self.sent.get(sequence)

    def input(self, flags, t, age=0):
        code = flags & 255
        if flags & CANCELED or age > STALE:
            self.held = None
            return
        self.view(t)  # Drops an expired choice first.
        if self.voice.active():
            return
        if code in (LEFT, RIGHT):
            self.swipe(1 if code == LEFT else -1, t)
        elif code == UP:
            self.wake(t)
        elif code in (A_DOWN, PAD_DOWN):
            self.held = (code, self.choice) if self.choice and self.seen == self.choice else None
        elif code in (A_UP, PAD_UP):
            held, self.held = self.held, None
            if self.choice and held == (code - 1, self.choice):
                self.confirm(t)

    def swipe(self, step, t):
        options = self.options()
        self.held = None
        if not options:
            return self.say('No provider', 'Add one in Setup', t)
        now = self.choice if self.choice in options else self.voice.panel.selected()
        self.waking = False
        if options == [now]:
            return self.say(NAMES[now], 'Add another in Setup', t)
        at = options.index(now) if now in options else (-1 if step > 0 else 0)
        self.note, self.choice, self.until = None, options[(at + step) % len(options)], t + WAIT
        expressions.feel('curious', WAIT)

    def wake(self, t):
        self.close()
        if not self.voice.configured(self.voice.panel.selected()):
            return self.say('Hey Lapis: Off', 'Set up a provider first', t)
        self.choice, self.until = 'off' if self.voice.enabled else 'on', t + WAIT
        expressions.feel('curious', WAIT)

    def confirm_wake(self, t):
        on, panel = WAKE[self.choice], self.voice.panel
        try:
            panel.device_wake(self.voice, on)
        except panel.Invalid as error:
            return self.say('Hey Lapis', str(error), t)
        except Exception:
            return self.say('Hey Lapis', 'Not saved. Try again', t)
        if on:  # The listener reports within a second whether it can hear.
            self.close()
            self.waking, self.until = True, t + WAIT
        else:
            self.say('Hey Lapis: Off', 'Not listening', t)
        expressions.feel('listening' if on else 'calm', SAID)

    def confirm(self, t):
        if self.choice in WAKE:
            return self.confirm_wake(t)
        choice, panel = self.choice, self.voice.panel
        try:
            panel.device_switch(self.voice, choice)
        except panel.Invalid as error:
            return self.say(NAMES[choice], str(error), t)
        except Exception:
            return self.say(NAMES[choice], 'Not saved. Try again', t)
        self.say(NAMES[choice], 'Selected. Wake is paused' if not self.voice.enabled else 'Selected' if self.voice.blocked else 'Selected. Say "Hey Lapis"', t)
        expressions.feel('done', SAID)

    def raise_face(self, shown):
        """Slide the face up to make room, then back."""
        self.lift += ((LIFT if shown else 0) - self.lift) * .45
        return round(self.lift)


def overlay(pixels, view):
    """Draw above the 25 rows the system status bar covers."""
    name, hint, arrows = view
    pixels[138*50:215*50] = bytes(77*50)
    text(pixels, name, 64, 176)
    text(pixels, hint, 32, 208)
    if arrows:
        for i in range(12):
            for y in range(158 - i, 159 + i):
                for x in (12 + i, 387 - i):
                    pixels[y*50 + x//8] |= 128 >> x % 8


def text(pixels, words, size, baseline):
    top = baseline - round(size*.8)
    for j, row in enumerate(line(words, size)):
        if row:
            at = (top + j)*50
            pixels[at:at + 50] = (int.from_bytes(pixels[at:at + 50]) | row).to_bytes(50)


@lru_cache(16)
def line(words, size):
    width, data = FONT[size]
    bits = int.from_bytes(zlib.decompress(base64.b64decode(data)))
    total, step = 95*width*size, size*.4
    left = round((400 - len(words)*step)/2)
    rows = [0]*size
    for i, char in enumerate(words):
        glyph = (ord(char) - 32)*width*size
        for j in range(size):
            cell = bits >> total - glyph - (j + 1)*width & (1 << width) - 1
            rows[j] |= cell << 400 - left - round(i*step) - width
    return tuple(rows)


# VT323, SIL Open Font License 1.1 (static/fonts/vt323-OFL.txt), as 1-bit ASCII cells: size: (cell width, data).
FONT = {
    64: (26,
     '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'
     'qWZnto2LuCzpKef3Bxoog6M='),
    32: (13,
     'eNqlWEGL20YUHkXF04OxcnRAWecnuOQQuXbW+SkOC9lbK2OIXbqstRjWl3b3ugen+QeF0ktCoZERrC5b91RI6XYjxxBfylaLoZ2wU7vvjSxj2R'
     'ppneggGHlG773vfe+9TybkIy9KDMXOEVO1dOKFC/zBhsX6dr02onmjf7qxnbv2pcZm41nOa6ovlhf52O0q0Yld7U8L/HL8pHxwThkslJOct1su'
     '/elyXFg5cm/9oFF3jo3fD890+51ao6SoGnfsQZbtnlbAc4lvGmlRr6GeUKPkXJbrf/TMUXe79MMv3bPt+sRa920O1Ubx2xlyWyV5xcqSWgRzeE'
     'ge4a2mkk8jRz4h9xSSIUU8W4wmCd7yCB7eIreJFWsO0akVzFmXQ3Dai7bzRLXyKS6GJiivDmcLe5teC3TAaxPjktvzC/b0g4mbkAVAN4u/of8Y'
     'BwIutkNIAnsBe2wtUP+zg290yL9uDN0ckOkoW9tJyja+2t5W/Ej9wEJFwkrOQNgae+yIjZhLPCN8Q+CTztSDM4za28ISOsrlIKr2lurfsc4ghF'
     'v5Yv+wwGejqWCcAsmJv8ADzQcb8FbKKsMx1KGXyZtOlxUsLsPA3qZeUQGC2RnzQf/nADdzx/KpVUmww0TgQXIEboLaYFBWp9YeYnAEYR/4sBB2'
     'woW8tjV/p6PnfbdzXvBmQYY8qrICYem1sEnVJ5yJrwU84CPpkEMAHm6v4cMW3pIvCEVF/zW/fcBT9sKrKXqyeDX4VAyNyvlWYMMoR2vyuUCxBm'
     'AuZFvuu+r90rOzwW7j/gl3325hrTHN3pfnR/UgFTAKYLAMXY21nalR6g9yZqMT39sI7Chwbwztuv8rh4WuLy1kdux9yqBcItMOitzhct/aHV7w'
     'h91s6E4P7GSMxw5g3pFhDlUv6gffjy1gYSyhH0jPIFnl8WjcHB1iPJX65Bh9oxBPPwHreQgCqml7MgsXSVgDD1RvVR9gvSY0b81rK2xVWIAZ6l'
     'cVluAbtlzYpnn7qi9cC+pb6luMcgkWvHo1k5xpTdzvKtfjN5+//G3wfbPx07Pzy3ETNMVgILfTajjPdTZ2q6X3gwGc6fHxuGq8d5NwC3tVhDsp'
     'vWqN18txkQ+xU0QdsEYitMOGYw21EgcqB/MuGWuhxZD+ih1QOQ/OgVGhxWTxTGbHLD5D0j66xNFFPGl2ls9kgUTURMUIMzLBzlNIfS9MfbPx47'
     'evv3D+2fL/7eTz9qnczhHClLOfKj6KxlpZ6QF4h1k5bqFvsA3aoLV3EwyWZ2MrnA8Br+P0gdAfMpiDhbc67AxUAJjL+S1o6978ps9vUZEAw1wR'
     'clXoURSyqwsQHMSP10joAXw8ZBKgutn3CgdWWfGfMZtq8pV+Cr3JzojeDj0esK5fy3I6B7fcv9BYyznVw7nAvlRbaf57VZUDiXqow1LmT2iIGg'
     '+di+JV90S339J8y3EuNLNhpdpRGNh5jpovZQZDqUDDJZ7QFEvcUf1qqraAZuBOMR7dG2l6awTt2/zaAkZwLEAJbsM3GoemepP5IyRh0OeUm+pr'
     'oaNCUbI2uOyc4q1rv0XQV+5RBb4FQe1Sv3RwltuD4SqbjYSpcRMoybfwejB8pfFm0IR2yy+DJpSS001wiwqzoQscHeH3QofJ58/CzhKvc6HeSd'
     'EjwAMn5MHxggfJhx5e/d3lW+akO4eO2m2VpdWp16YMa92vwveIqXYS5kKYGuiaNDKH2Do317TF8vypfDVypwXz2ko9c6rfcP4ssN5g/iz+hMF5'
     'fde+xHbLUTij0RvEg9sy4NtrbAVzwirxLTvgtz/rctiDlPbk80fxNDGmFvRHykXnnE9X/klQiXRWrf4RFS235W2w3IqcEfNVEgx8yxaM/9y/mq'
     'NXuu8exnyX/g8pCeB7'),
}
