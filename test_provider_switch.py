"""Offline checks for choosing a provider with the sensor. No device, network or saved settings."""
import asyncio, os, socket, threading, time, unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
import voice
import provider_switch as ps, voice_web as web, lapis_face as face, expressions

def rig(saved=ps.ORDER,selected='gemini',busy=False,enabled=True):
    v=SimpleNamespace(control=threading.RLock(),enabled=enabled,status='Paused',blocked='',error='old',active=lambda:v.busy,busy=busy,configured=lambda p:p in saved,panel=web)
    prefs={'provider':selected}
    return v,prefs,patch.multiple(web,prefs=lambda:prefs,setting=lambda **k:prefs.update(k))

class Switch(unittest.TestCase):
    def setUp(self):
        p=patch.object(expressions,'cue',('neutral',0));p.start();self.addCleanup(p.stop)
    def use(self,**kw):
        self.v,self.prefs,p=rig(**kw);p.start();self.addCleanup(p.stop);self.c=ps.Chooser(self.v);self.seq=0
    def show(self,t=1):
        self.c.view(t);self.seq+=1;self.c.drawn(self.seq);self.c.presented(self.seq)
    def press(self,t=1,down=ps.PAD_DOWN):self.c.input(down,t);self.c.input(down+1,t)
    def test_swipe_only_looks(self):
        self.use();names=[]
        for _ in range(3):self.c.input(ps.LEFT,1);self.show();names.append(self.c.view(1)[:2])
        self.assertEqual(names,[('OpenAI Live','Press to use'),('ElevenLabs','Press to use'),('Gemini Live','In use now')])
        self.c.input(ps.RIGHT,1);self.assertEqual(self.c.choice,'elevenlabs');self.assertEqual(self.prefs,{'provider':'gemini'})
    def test_press_confirms_with_either_button_and_keeps_wake(self):
        for down in (ps.PAD_DOWN,ps.A_DOWN):
            for enabled in (True,False):
                self.use(enabled=enabled);self.c.input(ps.LEFT,1);self.show();self.press(down=down)
                self.assertEqual(self.prefs,{'provider':'openai'});self.assertIs(self.v.enabled,enabled);self.assertEqual(self.v.error,'')
                self.assertIn('Hey Lapis' if enabled else 'paused',self.c.view(1)[1])
                self.press();self.assertEqual(self.prefs,{'provider':'openai'});self.assertIsNone(self.c.view(9))
    def test_unsafe_presses_do_nothing(self):
        def nothing():self.assertEqual(self.prefs,{'provider':'gemini'})
        self.use();self.press();nothing()                                         # Nothing chosen.
        self.c.input(ps.LEFT,1);self.press();nothing()                            # Name not on screen yet.
        self.show();self.c.input(ps.PAD_UP,1);nothing()                           # Release without a press.
        self.c.input(ps.PAD_DOWN,1);self.c.input(ps.A_UP,1);nothing()             # Different buttons.
        self.c.input(ps.PAD_DOWN,1);self.c.input(ps.PAD_UP|ps.CANCELED,1);self.c.input(ps.PAD_UP,1);nothing()
        self.c.input(ps.PAD_DOWN,1);self.c.input(ps.LEFT,1);self.show();self.c.input(ps.PAD_UP,1);nothing()  # Changed mid-press.
        self.c.input(ps.PAD_DOWN,1);self.c.input(ps.PAD_UP,1,age=9);nothing()     # Old event.
        for code in (6,9,10):self.c.input(code,1)
        nothing();self.c.input(ps.PAD_DOWN,1);self.c.input(ps.PAD_UP,30);nothing();self.assertIsNone(self.c.choice)  # Timed out.
        self.c.input(ps.LEFT,31);self.show(31);self.c.input(ps.PAD_DOWN,31);self.c.close();self.c.input(ps.PAD_UP,31);nothing()  # Left the screen.
    def test_never_during_a_call(self):
        self.use();self.c.input(ps.LEFT,1);self.show();self.c.input(ps.PAD_DOWN,1);self.v.busy=True;self.c.input(ps.PAD_UP,1)
        self.assertIsNone(self.c.view(1));self.c.input(ps.LEFT,1);self.assertIsNone(self.c.choice);self.assertEqual(self.prefs,{'provider':'gemini'})
        with self.assertRaises(web.Invalid):web.device_switch(self.v,'openai')
    def test_only_saved_providers(self):
        self.use(saved=());self.c.input(ps.LEFT,1);self.assertEqual(self.c.view(1)[0],'No provider')
        self.use(saved=('gemini',));self.c.input(ps.LEFT,1);self.assertIn('Add another',self.c.view(1)[1]);self.assertIsNone(self.c.choice)
        self.use(saved=('gemini','duplex','elevenlabs'),selected='duplex');seen=[]
        for _ in range(4):self.c.input(ps.LEFT,1);seen.append(self.c.choice)
        self.assertEqual(seen,['gemini','elevenlabs']*2)
        with self.assertRaises(web.Invalid):web.device_switch(self.v,'openai')
    def real(self,enabled,**kw):
        """The app's own begin and cancel, so pausing is saved exactly as it is from the web."""
        self.use(enabled=enabled,**kw);saved=self.v.configured
        p=patch.multiple(voice,enabled=enabled,visible=True,trigger=False,once=False,current=None,status='Paused',blocked='',configured=lambda p=None:saved(p or self.prefs['provider']));p.start();self.addCleanup(p.stop)
        self.v=voice;self.c=ps.Chooser(voice)
    def test_wake_on_and_off(self):
        self.real(False);self.c.input(ps.UP,1);self.assertEqual(self.c.view(1),('Hey Lapis: Off','Press to turn on',False));self.assertFalse(voice.enabled)
        self.press();self.assertFalse(voice.enabled)                              # Not on screen yet.
        self.show();self.press();self.assertTrue(voice.enabled);self.assertEqual(self.prefs,{'provider':'gemini','paused':False});self.assertFalse(voice.active())
        self.assertEqual(self.c.view(1)[1],'Starting...')
        voice.blocked='mic';self.assertEqual(self.c.view(1)[0],'Mic muted');voice.blocked=''
        voice.status='Ready · say “Hey Lapis”';self.assertEqual(self.c.view(1)[1],'Say "Hey Lapis"')
        self.press();self.assertTrue(voice.enabled)                               # A second press does nothing.
        self.c.input(ps.UP,2);self.assertEqual(self.c.view(2)[1],'Press to turn off');self.show(2);self.press(2,ps.A_DOWN)
        self.assertFalse(voice.enabled);self.assertTrue(self.prefs['paused']);self.assertEqual(self.c.view(2)[:2],('Hey Lapis: Off','Not listening'))
        self.c.input(ps.UP,10);self.show(10);self.press(30);self.assertFalse(voice.enabled)  # Timed out.
    def test_wake_press_only_does_what_was_shown(self):
        self.real(False);self.c.input(ps.UP,1);self.show();self.c.input(ps.PAD_DOWN,1)
        voice.enabled=True;self.c.input(ps.PAD_UP,1);self.assertTrue(voice.enabled);self.assertIsNone(self.c.view(1))  # Resumed on the web mid-press.
        self.c.input(ps.UP,1);self.show();self.c.input(ps.LEFT,1);self.assertEqual(self.c.choice,'openai');self.press();self.assertTrue(voice.enabled);self.assertEqual(self.prefs,{'provider':'gemini'})
        self.c.input(ps.UP,1);self.show();voice.trigger=True;self.press();self.assertTrue(voice.enabled)  # A call began.
        with self.assertRaises(web.Invalid):web.device_wake(voice,False)
    def test_mute_warning_stays_until_fixed(self):
        self.real(True)
        for blocked,title in (('mic','Mic muted'),('speaker','Speaker muted'),('both','Muted'),('source','Check the mic')):
            voice.blocked=blocked
            for t in (1,60,9999):self.assertEqual(self.c.view(t)[0],title)
        self.c.input(ps.LEFT,1);self.assertEqual(self.c.view(1)[0],'OpenAI Live');self.show();self.press()  # Controls still work.
        self.assertEqual(self.c.view(1)[1],'Selected');self.assertEqual(self.c.view(9)[0],'Check the mic')
        voice.blocked='';self.assertIsNone(self.c.view(10))
        voice.blocked='mic';voice.enabled=False;self.assertIsNone(self.c.view(11))  # Only while wake is on.
        voice.enabled=True;voice.trigger=True;self.assertIsNone(self.c.view(12))    # Never over a call.
    def test_sound_problems(self):
        self.real(True);good=['b false','b false','s "Builtin"','y 40'];cases={'':{},'mic':{0:'b true'},'speaker':{1:'b true'},'both':{0:'b true',3:'y 0'},'source':{2:'s "Bluetooth"'}}
        for want,change in cases.items():
            props=[change.get(i,x) for i,x in enumerate(good)]
            with patch.object(voice.subprocess,'check_output',return_value='\n'.join(props)+'\n'),patch.object(voice,'begin') as begin:
                self.assertIs(voice.ready(),not want);self.assertEqual(voice.blocked,want)
                if not want:self.assertEqual(web.action(voice,dict(action='talk')),'Call requested.');continue
                with self.assertRaisesRegex(web.Invalid,'can’t start.*swipe right'):web.action(voice,dict(action='talk'))
                begin.assert_not_called();self.assertIn('won’t work yet',web.action(voice,dict(action='resume')));begin.assert_called_once_with(False)
        def reading(*a,**k):self.assertEqual(voice.blocked,'mic');return 'b true\nb false\ns "Builtin"\ny 40\n'  # No blink while rechecking.
        voice.blocked='mic'
        with patch.object(voice.subprocess,'check_output',side_effect=reading):self.assertFalse(voice.ready())
        with patch.object(voice.subprocess,'check_output',side_effect=OSError),patch.object(voice,'begin') as begin:
            web.action(voice,dict(action='talk'));begin.assert_called_once_with(True)  # Unknown isn't a problem.
        voice.enabled=False;voice.blocked='mic';self.assertFalse(voice.ready());self.assertEqual(voice.blocked,'')
    def test_agent_activity(self):
        with patch('builtins.print'):a=face.Activity()
        cpu=[0]
        def at(t,used=0):
            cpu[0]+=used
            with patch.object(a,'usage',return_value={'w':cpu[0]}):return a.busy(t)
        at(0);self.assertFalse(at(1,50000));self.assertFalse(at(7));self.assertFalse(at(8,50000))  # Lone blips.
        self.assertTrue(at(9,50000));self.assertTrue(at(18));self.assertTrue(at(18.7,50000));self.assertTrue(at(28));self.assertFalse(at(29))
    def test_wake_needs_a_provider_and_a_free_app(self):
        self.real(False,saved=());self.c.input(ps.UP,1);self.assertIn('Set up',self.c.view(1)[1]);self.assertIsNone(self.c.choice)
        with self.assertRaises(web.Invalid):web.device_wake(voice,True)
        self.real(False);self.c.input(ps.UP,1);self.show()
        with patch.object(web,'EDIT',Mock(acquire=Mock(return_value=False))):self.press()
        self.assertIn('Busy',self.c.view(1)[1]);self.assertFalse(voice.enabled)
    def test_busy_web_edit_is_not_waited_for(self):
        self.use();self.c.input(ps.LEFT,1);self.show();held,done=threading.Event(),threading.Event()
        def edit():
            with web.EDIT:held.set();done.wait(5)
        worker=threading.Thread(target=edit);worker.start();held.wait(5);start=time.monotonic();self.press();done.set();worker.join()
        self.assertLess(time.monotonic()-start,2);self.assertIn('Busy',self.c.view(1)[1]);self.assertEqual(self.prefs,{'provider':'gemini'})
    def test_text_fits_above_the_status_bar(self):
        hints=('In use now','Press to use','Selected. Say "Hey Lapis"','Selected. Wake is paused','Add another in Setup','Not saved. Try again','Press to turn off','Set up a provider first','Not listening','Starting...','Selected',*(s[1] for s in ps.SOUND.values()))
        for name in (*ps.NAMES.values(),'No provider','Hey Lapis: On','Hey Lapis: Off',*(s[0] for s in ps.SOUND.values())):
            for hint in hints:
                pixels=bytearray(12000);ps.overlay(pixels,(name,hint,name in ps.NAMES.values()))
                self.assertEqual(len(pixels),12000);self.assertTrue(any(pixels));self.assertFalse(any(pixels[:138*50])+any(pixels[215*50:]))
                self.assertFalse(any(pixels[y*50]|pixels[y*50+49] for y in range(240)))
    def test_window_protocol(self):
        """The real window loop, with a stand-in for the device's window service."""
        self.use();asyncio.run(asyncio.wait_for(self.window(),20))
    async def window(self):
        ends=[];manager=Mock(call_get_input_capabilities=AsyncMock(return_value=3),call_list_icons=AsyncMock(return_value=['chat']),
            call_create_window=AsyncMock(side_effect=lambda title,icon,fd:ends.append(socket.socket(fileno=os.dup(fd)))),
            get_mount_matrix=AsyncMock(return_value='1,0,0;0,1,0;0,0,1'),call_claim_sensor=AsyncMock(return_value=1),call_release_sensor=AsyncMock())
        bus=Mock(introspect=AsyncMock());bus.get_proxy_object.return_value.get_interface.return_value=manager
        fake=SimpleNamespace(**vars(self.v),phase='idle',mouth=0,start=lambda:None,visibility=lambda x:None)
        self.v=fake;fake.active=lambda:False
        strip=Mock(hide=AsyncMock(),config={})
        with patch.object(face,'MessageBus',return_value=Mock(connect=AsyncMock(return_value=bus))),patch.object(face,'voice',fake),patch.object(face,'strip',strip),patch.object(face.Activity,'busy',return_value=False),patch('builtins.print'):
            task=asyncio.create_task(face.main())
            while not ends:await asyncio.sleep(.01)
            end=ends[0];end.setblocking(False);loop=asyncio.get_running_loop();request=[0]
            async def send(kind,flags=0,sequence=0,token=7,age=0):
                await loop.sock_sendall(end,face.HEADER.pack(b'LPFW',1,kind,face.HEADER.size,flags,1,1,1,sequence,token,int((time.monotonic()-age)*1e9),0,0))
            async def frame():
                request[0]+=1;await send(face.REQUEST,sequence=request[0]);got=await loop.sock_recv(end,20000)
                head=face.HEADER.unpack(got[:face.HEADER.size]);await send(face.PRESENTED,sequence=head[8]);return head[4],got[face.HEADER.size:]
            await send(face.VISIBILITY,1|1<<8);flags,plain=await frame()
            self.assertEqual(flags,face.FULL_FRAME|face.LEAVES_BACK|face.TAKES_INPUT)
            await send(face.INPUT,ps.LEFT,token=8);await send(face.INPUT,ps.PAD_DOWN,token=8);await send(face.INPUT,ps.PAD_UP,token=8);await frame()
            self.assertEqual(self.prefs,{'provider':'gemini'})
            await send(face.INPUT,ps.LEFT);_,card=await frame();self.assertNotEqual(card[190*50:212*50],plain[190*50:212*50]);self.assertEqual(self.prefs,{'provider':'gemini'})
            await send(face.INPUT,ps.PAD_DOWN);await send(face.VISIBILITY,2<<8,token=0);await send(face.VISIBILITY,1|1<<8);await send(face.INPUT,ps.PAD_UP);await frame()
            self.assertEqual(self.prefs,{'provider':'gemini'})
            await send(face.INPUT,ps.LEFT);await frame();await send(face.INPUT,ps.PAD_DOWN);await send(face.INPUT,ps.PAD_UP);await frame()
            self.assertEqual(self.prefs,{'provider':'openai'});self.assertTrue(fake.enabled)
            await send(face.CLOSING);await task
            for end in ends:end.close()

if __name__=='__main__':unittest.main()
