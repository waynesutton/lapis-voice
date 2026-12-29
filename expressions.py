"""Native 1-bit expression layers; design reference https://github.com/joshkim456/visi."""
from math import sin, pi
from time import monotonic
import re

# height, eye angle, arch, smile, tilt, asymmetry, vertical lift
POSES = {
    'neutral': (9,.19,0,9,0,0,0),
    'warm': (7,.10,4,15,0,0,1),
    'curious': (12,.08,0,6,.105,4,4),
    'delighted': (4,0,15,23,0,0,5),
    'unsure': (8,-.20,0,-3,-.08,3,0),
    'surprised': (19,0,0,0,0,0,7),
    'calm': (4,.05,-5,8,0,0,-3),
    'listening': (15,.03,2,3,-.14,-2,2),
    'thinking': (6,-.05,0,0,.08,3,0),
    'speaking': (10,.14,3,12,0,0,2),
    'reading': (5,.02,-3,2,0,0,-8),
    'done': (8,.05,7,18,.05,-3,3),
    'error': (4,.34,-4,-14,0,0,0),
}
PHASE_POSES = {'listen': 'listening', 'think': 'thinking', 'speaking': 'speaking'}
cue=('neutral',0)

def feel(name,seconds=2.5):
    global cue
    if name in POSES:cue=(name,monotonic()+seconds)

def reply(text):
    words=text.lower().replace('’',"'")
    for pattern,name in [(r"\b(sorry|not sure|unsure|unfortunately|couldn't|can't|unable)\b",'unsure'),
                         (r'\b(wow|whoa|surprise)\b','surprised'),
                         (r'\b(congratulations|fantastic|awesome|great news|amazing|wonderful|hooray)\b','delighted'),
                         (r'\b(good night|goodnight|sleep well)\b','calm'),
                         (r'\b(hello|hey there|good morning|thanks|thank you|welcome)\b','warm'),
                         (r'\?\s*$','curious')]:
        if re.search(pattern,words):return name
    return 'neutral'

IDLE_LIMIT=15*60
preview_at=0

def preview_sleep():
    global preview_at,cue
    preview_at=monotonic();cue=('neutral',0)

def ease(x):
    x=min(1,max(0,x))
    return x*x*(3-2*x)

def doze(age):
    # Only pixels: droop, open into a yawn, scrunch, then breathe quietly.
    shut=ease(age/1.25)
    yawn=ease((age-.45)/1.3)*(1-ease((age-2.2)/1.05))
    groan=ease((age-2.65)/.55)*(1-ease((age-3.35)/.85))
    rest=ease((age-3.3)/1.45)
    breath=sin((age-4.75)*pi/2.5)*rest
    return (200+round(groan*3*sin(age*17)),104+round(11*rest-7*yawn+2*breath),
            round(-.055*yawn+.075*rest,2),10-round(8*shut),round(9-9*yawn-16*groan-4*rest),
            (),round(22*yawn+3*groan),round(.19*(1-shut),2),round(-10*shut+15*groan),0,round(45-24*yawn-10*rest))

class Expression:
    def __init__(self):
        self.active_at=monotonic();self.before_sleep=None;self.seen_preview=0
        self.last=0;self.pose=POSES['neutral'];self.phase='idle';self.nod=-10;self.look=0;self.lift=0
        self.name = 'neutral'
        self.since = self.active_at
        self.cue_end = 0
        self.failed = False
        self.error_until = 0

    def frame(self,t,motion,phase,busy,mouth,failed=False):
        # Only the rising edge of the worker's error flag, never its text.
        if failed and not self.failed and t-self.active_at < IDLE_LIMIT:
            self.error_until = t + 2
        self.failed = failed
        if preview_at>self.seen_preview:
            self.seen_preview=preview_at;self.active_at=preview_at-IDLE_LIMIT
        # Work wakes the face and keeps it awake, but doesn't cut a sleep preview short.
        if phase!='idle' or cue[1]>t or busy and t-self.seen_preview>6:self.active_at=t
        age=t-self.active_at-IDLE_LIMIT
        if age>=0:
            if self.last<self.active_at+IDLE_LIMIT:self.before_sleep=getattr(self,'previous',None)
            self.last=t
            state=doze(age)
            if age<.65 and self.before_sleep:
                u=ease(age/.65);prev=self.before_sleep+(45,)
                state=tuple(() if i==5 else round(a+(b-a)*u,2) if i in (2,7) else round(a+(b-a)*u) for i,(a,b) in enumerate(zip(prev,state)))
            return state
        dt=min(.12,max(0,t-self.last));self.last=t
        if phase!=self.phase:
            if phase=='listen' and t-self.nod>1.8:self.nod=t
            self.phase=phase
        name,end=cue
        if t >= end:
            name = PHASE_POSES.get(phase, 'neutral')
            if phase == 'idle':
                if t < self.error_until:
                    name = 'error'
                elif busy:
                    name = 'reading'
        if name != self.name or end != self.cue_end:
            self.name, self.since, self.cue_end = name, t, end
            if name == 'listening' and phase == 'idle':
                self.nod = t
        # An explicit preview takes priority over unrelated worker activity.
        busy = name == 'thinking' or phase == 'think'
        blend=1-0.001**dt
        self.pose=tuple(a+(b-a)*blend for a,b in zip(self.pose,POSES[name]))
        h,slope,arch,smile,lean,asym,lift=self.pose
        self.look+=blend*((13*sin(2.3*t) if busy else 0)-self.look)
        self.lift+=blend*((10 if busy else 0)-self.lift)
        age=t-self.nod
        nod=9*sin(pi*age/.52)**2 if 0<=age<.52 else 0
        blink=min(1,abs(t%5.3-2.5)*9)
        x=motion.x+self.look
        y=motion.y+2*sin(1.7*t)+nod-lift-self.lift-(mouth*.14 if phase=='speaking' else 0)
        elapsed = t - self.since
        if name == 'reading':
            # A preview gesture only. No content or worker type is inferred.
            line = elapsed % 1.65
            x += 32*(ease(line/1.3) - ease((line-1.3)/.35)) - 16
            if line > 1.3:
                y += 4*sin(pi*(line-1.3)/.35)**2
        elif name == 'done':
            beat = elapsed % 2.2
            if beat < .66:
                wink = sin(pi*beat/.66)**2
                y += 12*wink
                asym -= 5*wink
        elif name == 'error':
            beat = elapsed % 2
            if beat < .85:
                x += 10*sin(4*pi*beat/.85)*sin(pi*beat/.85)
        elif name == 'speaking' and phase == 'idle':
            # Simulate syllables only in the silent preview, never in a call.
            mouth = round(4 + 13*sin(8*elapsed)**2)
            y -= mouth*.14
        dots=tuple(round(3.5+1.6*sin(t*7-i*1.4)) for i in range(3)) if busy else ()
        self.previous=(200+round(x),104+round(y),round(motion.roll+lean,2),1+round(h*blink),round(smile),dots,max(mouth,9 if name=='surprised' else 0),round(slope,2),round(arch),round(asym*blink))
        return self.previous
