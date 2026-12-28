"""Transient reply lights. Never claim an LED until this window is presented."""
import asyncio
import contextlib
import math
from time import monotonic

SERVICE = 'ai.pamir.Lapis1'
PATH = '/ai/pamir/Lapis1/LedControl'
COLORS = {'amber': (255, 93, 12), 'blue': (35, 115, 255),
          'mint': (38, 238, 153), 'violet': (163, 74, 255), 'white': (255, 237, 210)}
DEFAULT = {'mode': 'off', 'color': 'amber', 'brightness': '30'}
MODES = ('off', 'steady', 'breathe', 'speech')


def checked(data):
    if not isinstance(data,dict) or data.get('mode') not in MODES or data.get('color') not in tuple(COLORS):
        raise ValueError('Unknown light setting')
    if data.get('brightness') not in ('10','20','30','40','50','60','70','80','90','100'):
        raise ValueError('Invalid brightness')
    return {key:data[key] for key in DEFAULT}


def pixels(config, elapsed, level):
    brightness = int(config['brightness']) / 100
    if config['mode'] == 'breathe':
        brightness *= .25 + .75 * math.sin(math.pi * elapsed / 2.6)**2
    elif config['mode'] == 'speech':
        brightness *= .12 + .88 * min(1, max(0, level / 21))
    elif config['mode'] == 'off':
        brightness = 0
    return [[round(ch * brightness) for ch in COLORS[config['color']]] for _ in range(8)]


class Strip:
    def __init__(self):
        self.config = DEFAULT.copy()
        self.preview = None
        self.shown = False
        self.error = ''
        self.task = None
        self.preview_state = 'idle'
        self.output = False
        self.last_ok = None

    def report(self):
        recent = None if self.last_ok is None else int(max(0,monotonic()-self.last_ok))
        return dict(preview=self.preview_state,output=self.output,last_ok_seconds=recent)

    def configure(self, settings):
        self.config = checked(settings)
        self.preview = None
        self.preview_state = 'idle'
        self.error = ''

    def demo(self, settings):
        if not self.shown or settings['mode'] == 'off':return False
        self.error = ''
        self.preview_state = 'starting'
        self.preview = (monotonic(),checked(settings))
        return True

    def effect(self, voice, now):
        if not self.shown or not voice.visible:return None
        preview = self.preview
        if preview:
            t = now - preview[0]
            if not voice.active() and 0 <= t < 3:
                return preview[1], 10.5 + 9.5 * math.sin(6*t) * math.sin(3.4*t), preview[0]
            if self.preview is preview:
                self.preview = None
                if self.preview_state in ('starting','playing'):
                    self.preview_state = 'finishing' if t>=3 and self.preview_state=='playing' else 'interrupted'
        call = voice.current
        if self.config['mode']!='off' and voice.phase=='speaking' and call and not call.stopped():
            return self.config,voice.mouth,None
        return None

    def presented(self, bus, window, generation, voice):
        if self.task is not None:return
        self.shown = True
        self.task = asyncio.create_task(self.run(bus,window,generation,voice))

    async def hide(self):
        self.shown = False
        self.preview = None
        if self.preview_state in ('starting','playing','finishing'):self.preview_state='interrupted'
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):await self.task
            self.task = None

    async def run(self,bus,window,generation,voice):
        led = None
        while self.shown:
            effect = self.effect(voice,monotonic())
            if not effect:
                await asyncio.sleep(.1)
                continue
            config,_,stamp = effect
            grant = None
            failed = False
            try:
                if led is None:
                    async with asyncio.timeout(1):
                        iface = await bus.introspect(SERVICE,PATH)
                        led = bus.get_proxy_object(SERVICE,PATH,iface).get_interface(SERVICE+'.LedControl')
                async with asyncio.timeout(1):
                    while self.shown:
                        try:
                            grant = await led.call_acquire(window,generation,2500)
                            break
                        except Exception as exc:
                            if not str(getattr(exc,'text','')).startswith('no app window holds the screen: acquire after'):raise
                            await asyncio.sleep(.1)
                            retry=self.effect(voice,monotonic())
                            if not retry or retry[2]!=stamp:break
                if grant is None:continue
                start = renewed = monotonic()
                self.error = ''
                previous = None
                while self.shown:
                    now = monotonic()
                    current = self.effect(voice,now)
                    if not current or current[0] != config or current[2]!=stamp:break
                    if now-renewed >= 1.2:
                        async with asyncio.timeout(.5):await led.call_renew(grant,2500)
                        renewed = now
                    frame = pixels(config,now-start,current[1])
                    if frame != previous:
                        async with asyncio.timeout(.5):await led.call_set_pixels(grant,frame)
                        self.output = True
                        self.last_ok = monotonic()
                        if stamp is not None and self.preview and self.preview[0]==stamp:
                            self.preview_state = 'playing'
                        previous = frame
                    await asyncio.sleep(.08)
            except Exception as exc:
                reason=str(getattr(exc,'text','')).lower()
                if 'stealth' in reason and ' or ' not in reason:
                    self.error = 'Stealth is blocking the light strip. Turn off Stealth on Lapis to see the light, then preview again.'
                elif isinstance(exc,PermissionError) or str(getattr(exc,'type','')).endswith('AccessDenied'):
                    self.error = 'Lapis blocked the light. Stealth disables app lights. Check Stealth, close any overlay or system alert, then preview again.'
                else:
                    self.error = 'The strip did not confirm the light. Check Stealth and keep Lapis Voice in front, then retry the preview.'
                if stamp is not None and self.preview and self.preview[0]==stamp:
                    self.preview_state='blocked';self.preview=None
                failed = True
            finally:
                self.output=False
                if grant is not None:
                    try:
                        async with asyncio.timeout(.45):await led.call_release(grant)
                    except Exception:
                        if not failed:
                            self.error='System handoff not confirmed. The light grant expires within 2.5 seconds.'
                            if stamp is not None:self.preview_state='interrupted'
                    else:
                        if stamp is not None and self.preview_state=='finishing':self.preview_state='complete'
            if failed:
                led = None
                # A revoked effect must not be reclaimed during this reply or preview.
                while self.shown:
                    current = self.effect(voice,monotonic())
                    if not current or current[2]!=stamp:break
                    await asyncio.sleep(.1)

strip=Strip()
