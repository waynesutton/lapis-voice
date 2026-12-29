
import asyncio
import voice
from response_light import strip
from expressions import Expression
from provider_switch import Chooser, overlay
import socket
import struct

from dbus_fast import BusType
from dbus_fast.aio import MessageBus

SERVICE = "ai.pamir.Lapis1"
INTERFACE = f"{SERVICE}.AppWindowManager"
PATH = "/ai/pamir/Lapis1/AppWindowManager"
HEADER = struct.Struct("<4sHHHHIIIQQQII")

CLIENT_FRAME, VISIBILITY, REQUEST, PRESENTED = 1, 2, 3, 4
DROPPED, CLOSING, INPUT = 5, 6, 8
FULL_FRAME, LEAVES_BACK, TAKES_INPUT = 1, 4, 8
STRIDE, HEIGHT = 50, 240
from math import sin, sqrt
from pathlib import Path
from time import monotonic


class Activity:
    # Read only aggregate CPU counters, never task arguments or chat content.
    def __init__(self):
        self.own = Path(Path('/proc/self/cgroup').read_text().strip()).name
        self.last = None
        self.until = self.check = 0
        self.hit = float('-inf')
        print('Screen worker:', self.own, flush=True)

    def usage(self):
        usage = {}
        for p in Path('/sys/fs/cgroup/system.slice').glob('lapis-worker-*.service'):
            if p.name == self.own:
                continue
            try:
                usage[p.name] = int((p/'cpu.stat').read_text().split()[1])
            except (OSError, ValueError, IndexError):
                continue
        return usage

    def busy(self, t):
        if t >= self.check:
            self.check = t + .65
            usage = self.usage()
            if self.last is not None and any(v-self.last.get(k,0)>12000 for k,v in usage.items()):
                # One brief blip isn't work. Once working, hold through short pauses.
                if t - self.hit < 5 or t < self.until:
                    self.until = t + 10
                self.hit = t
            self.last = usage
        return t < self.until


class Motion:
    x = y = roll = count = 0
    def __init__(self, matrix):
        self.rows = [[float(n) for n in row.split(',')] for row in matrix.split(';')]

    def transform(self, v):
        return [sum(a*b for a,b in zip(row,v)) for row in self.rows]

    def samples(self, batch):
        for _, a, g, _ in batch:
            ax, ay, az = self.transform(a)
            gx, gy, gz = self.transform(g)
            if not self.count:
                print('IMU streaming', flush=True)
            self.count += 1
            def smooth(old, target, limit):
                return .79*old + .21*max(-limit,min(limit,target))
            self.x = smooth(self.x, -ax*72 + gy*.13, 68)
            self.y = smooth(self.y, ay*39 + gx*.09, 31)
            self.roll = smooth(self.roll, -.0017*gz - .13*ax, .21)


def draw(x,y,roll,h,smile,dots,opening=0,slope=.19,arch=0,asym=0,width=45):
    pixels = bytearray(12000)
    def bar(px,py,r):
        for j in range(max(0,round(py-r)),min(240,round(py+r)+1)):
            pixels[j*50+px//8] |= 128 >> (px%8)
    for side in (-1,1):
        for i in range(-29,30):
            dx = side*66+i
            height=max(1,h+side*asym)
            r = min(height,3) * sqrt(max(0,1-(max(0,abs(i)-26)/3)**2))
            bar(x+dx,y-31+dx*roll-side*i*slope+arch*((i/29)**2-.5),height-min(height,3)+r)
    for i in range(-width,width+1):
        bar(x+i-round(roll*51),y+51+i*roll-smile*(i/(width-3))**2,
            sqrt(12.25-max(0,abs(i)-width+3)**2)+opening*sqrt(1-(i/width)**2))
    if dots:
        for n,r in enumerate(dots):
            for i in range(-r,r+1):
                bar(182+18*n+i,196,sqrt(r*r-i*i))
    return pixels


async def main():
    activity = Activity()
    expression = Expression()
    claim = None
    chooser = Chooser(voice)
    grant = None
    frame_flags, frame_sequence = FULL_FRAME, 0
    last, next_tick, busy = None, 0, None
    client, daemon = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with client, daemon:
        client.setblocking(False)
        bus = await MessageBus(bus_type=BusType.SYSTEM, negotiate_unix_fd=True).connect()
        try:
            proxy = bus.get_proxy_object(SERVICE, PATH, await bus.introspect(SERVICE, PATH))
            manager = proxy.get_interface(INTERFACE)
            get_input = getattr(manager, "call_get_input_capabilities", None)
            capabilities = await get_input() if get_input else 0
            if capabilities & 1:
                frame_flags |= LEAVES_BACK
            if capabilities & 2:
                frame_flags |= TAKES_INPUT
            path = '/ai/pamir/Lapis1/Imu'
            imu = bus.get_proxy_object(SERVICE,path,await bus.introspect(SERVICE,path)).get_interface(SERVICE+'.Imu')
            motion = Motion(await imu.get_mount_matrix())
            imu.on_samples(motion.samples)
            icons = await manager.call_list_icons()
            await manager.call_create_window("Lapis Voice", next((i for i in ("chat", "microphone", "mic", "voice", "speaker") if i in icons), icons[0]), daemon.fileno())
            daemon.close()
            try:strip.configure(voice.panel.prefs().get('light',strip.config))
            except ValueError:pass
            voice.start()
            first_frame = None

            loop = asyncio.get_running_loop()
            while True:
                packet = await loop.sock_recv(client, HEADER.size + 1)
                if not packet:
                    return
                if len(packet) != HEADER.size:
                    raise ValueError("Unexpected control packet size")
                magic, version, kind, size, flags, window, generation, visibility, sequence, token, argument, payload, reserved = HEADER.unpack(packet)
                if (magic, version, size, payload, reserved) != (b"LPFW", 1, HEADER.size, 0, 0):
                    raise ValueError("Unexpected control packet header")

                identity = (window,generation,visibility,token)
                if kind == VISIBILITY:
                    last = None
                    chooser.close()  # A choice never survives leaving the screen.
                    grant = identity if flags & 1 else None
                    voice.visibility(bool(flags & 1))
                    first_frame = identity if flags & 1 else None
                    await strip.hide()
                    if flags & 1 and claim is None:
                        claim = await imu.call_claim_sensor(40)
                    elif not flags & 1 and claim is not None:
                        await imu.call_release_sensor(claim)
                        claim = None
                elif kind == PRESENTED and identity == grant:
                    chooser.presented(sequence)
                    if identity == first_frame:
                        first_frame = None
                        strip.presented(bus,window,generation,voice)
                elif kind == INPUT and identity == grant:
                    now = monotonic()
                    chooser.input(flags, now, now - argument/1e9)
                elif kind == CLOSING:
                    return
                elif kind == REQUEST:
                    start = monotonic()
                    while True:
                        await asyncio.sleep(max(0,next_tick-monotonic()))
                        t = monotonic()
                        next_tick = t + .05
                        working = activity.busy(t)
                        active = voice.phase=="think" or (voice.phase=="idle" and working)
                        if busy != active:
                            busy = active
                            print('Working' if busy else 'Idle', flush=True)
                        state = expression.frame(t,motion,voice.phase,busy,voice.mouth,failed=bool(voice.error))
                        view = chooser.view(t)
                        state = (state[0], state[1]-chooser.raise_face(view), *state[2:])
                        shown = (state, view)
                        # Periodically yield even if stationary to process visibility events.
                        if shown != last or t-start > .18:
                            break
                    last = shown
                    pixels = draw(*state)
                    if view:
                        overlay(pixels, view)
                    frame_sequence += 1
                    chooser.drawn(frame_sequence)
                    header = HEADER.pack(
                        b"LPFW", 1, CLIENT_FRAME, HEADER.size, frame_flags,
                        window, generation, visibility, frame_sequence, token,
                        0, len(pixels), 0,
                    )
                    await loop.sock_sendall(client, header + pixels)

        finally:
            voice.visibility(False)
            await strip.hide()
            if claim is not None:
                await imu.call_release_sensor(claim)
            bus.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
