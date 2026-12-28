import asyncio,unittest
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock, patch
import response_light as light
import voice_web as web

CFG = dict(mode='speech',color='mint',brightness='40')

class ResponseLight(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.strip=light.Strip()
        self.v=SimpleNamespace(visible=True,current=SimpleNamespace(stopped=lambda:False),phase='speaking',mouth=12,active=lambda:False)
        self.bus=Mock();self.bus.introspect=AsyncMock()
        self.led=AsyncMock();self.led.call_acquire.return_value=74
        self.bus.get_proxy_object.return_value.get_interface.return_value=self.led
    def test_levels(self):
        for mode in light.MODES:
            frames=[light.pixels({**CFG,'mode':mode},t,t*40) for t in (0,1,2)]
            for frame in frames:
                self.assertEqual(len(frame),8)
                self.assertTrue(all(0<=v<=102 for rgb in frame for v in rgb))
            self.assertEqual(frames[0]==frames[1],mode in ('off','steady'))
    def test_preview(self):
        self.assertFalse(self.strip.demo(CFG));self.strip.shown=True
        self.v.current=None;self.v.phase='idle'
        with patch.object(light,'monotonic',return_value=10):self.assertTrue(self.strip.demo(CFG))
        self.assertTrue(self.strip.effect(self.v,12.9));self.assertIsNone(self.strip.effect(self.v,13))
        self.assertEqual(self.strip.config['mode'],'off')
    def test_controls(self):
        with patch.object(web,'strip',self.strip),patch.object(web,'setting') as save:
            for field,val in [('mode','bad'),('color','other'),('brightness','101')]:
                with self.assertRaises(web.Invalid):web.action(self.v,{'action':'light',**CFG,field:val})
            self.strip.shown=True;self.v.visible=False
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='preview_light',**CFG))
            self.v.visible=True;self.v.active=lambda:True
            with self.assertRaises(web.Invalid):web.action(self.v,dict(action='preview_light',**CFG))
            save.assert_not_called();web.action(self.v,dict(action='light',**CFG));save.assert_called_once_with(light=CFG)
    async def test_stealth(self):
        err=PermissionError();err.text='Stealth is enabled'
        self.led.call_acquire.side_effect=err
        self.strip.presented(self.bus,1,5,self.v);self.strip.demo(CFG)
        await asyncio.sleep(.16)
        self.assertEqual(self.strip.report()['preview'],'blocked')
        self.assertIn('Stealth is blocking',self.strip.error)
        self.assertFalse(self.strip.report()['output'])
        self.led.call_set_pixels.assert_not_awaited();self.led.call_acquire.assert_awaited_once()
        await self.strip.hide()
    async def test_uncertain_denial(self):
        err=PermissionError();err.text='Stealth or protected output'
        self.led.call_acquire.side_effect=err
        self.strip.presented(self.bus,1,5,self.v);self.strip.demo(CFG);await asyncio.sleep(.15)
        self.assertIn('Check Stealth',self.strip.error);self.assertNotIn('Stealth is blocking',self.strip.error)
        await self.strip.hide()
    async def test_late_first_frame_and_completion(self):
        transient=PermissionError();transient.text='no app window holds the screen: acquire after presentation'
        self.led.call_acquire.side_effect=[transient,74]
        with patch.object(light,'monotonic',return_value=10) as timer:
            self.strip.presented(self.bus,1,5,self.v);self.strip.demo(CFG);await asyncio.sleep(.23)
            self.assertEqual(self.strip.report()['preview'],'playing');self.assertTrue(self.strip.output)
            timer.return_value=11.4;await asyncio.sleep(.14);self.led.call_renew.assert_awaited_once_with(74,2500)
            timer.return_value=13.01;await asyncio.sleep(.14)
            self.assertEqual(self.strip.report()['preview'],'complete');self.assertFalse(self.strip.output)
            self.led.call_release.assert_awaited_once();self.assertEqual(self.strip.config['mode'],'off')
            await self.strip.hide()
    async def test_default_off(self):
        self.strip.presented(self.bus,1,5,self.v);await asyncio.sleep(.03);await self.strip.hide()
        self.bus.introspect.assert_not_called()
    async def test_release(self):
        self.strip.configure(CFG);self.strip.presented(self.bus,1,5,self.v)
        await asyncio.sleep(.06);self.led.call_acquire.assert_awaited_once_with(1,5,2500)
        self.led.call_set_pixels.assert_awaited_once();self.v.phase='listen'
        await asyncio.sleep(.12);self.led.call_release.assert_awaited_once_with(74)
        await self.strip.hide();self.assertFalse(self.strip.shown)
    async def test_revoked(self):
        self.led.call_set_pixels.side_effect=PermissionError
        self.strip.configure(CFG);self.strip.presented(self.bus,1,5,self.v);await asyncio.sleep(.27)
        self.led.call_acquire.assert_awaited_once();self.led.call_release.assert_awaited_once();self.assertTrue(self.strip.error)
        await self.strip.hide()
    async def test_hide(self):
        self.strip.configure(CFG);self.strip.presented(self.bus,1,5,self.v);await asyncio.sleep(.06);await self.strip.hide()
        self.led.call_release.assert_awaited_once_with(74);self.assertIsNone(self.strip.task)
