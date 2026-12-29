"""Authenticated local controller; HTTP authentication is in voice_http."""
import json, re, threading, time, urllib.error, urllib.parse, urllib.request
import voice_security as security
import voice_connectors as connectors
import agent_test
import voice_tasks as tasks
from response_light import strip, checked
import voice_code as store, voice_bridge as bridge, openai_live, gemini_live, gemini_voices, face_tools, expressions

SETTINGS=store.DATA/'preferences.json'
OPENAI=store.OPENAI
GEMINI=store.GEMINI
PROVIDERS={'elevenlabs':'ElevenLabs','openai':'OpenAI Live','gemini':'Gemini Live 1','duplex':'Gemini Live Duplex 1'}
MEMORY=store.DATA/'memory.md'
EDIT=threading.RLock()

def prefs():return store.load(SETTINGS,{})
def selected():return prefs().get('provider','elevenlabs')
def account(provider):return 'gemini' if provider=='duplex' else provider  # Both Gemini models share one key.
def vault(provider):return OPENAI if provider=='openai' else GEMINI
def quiet_seconds():return 45 if prefs().get('quiet_seconds')==45 else 20
def memory():return store.read(MEMORY)[:2000] if prefs().get('memory_enabled') is True else ''

def setting(**updates):
    with EDIT:store.save(SETTINGS,{**prefs(),**updates})

# What is wrong with the sound, and how to fix it. Lapis Voice never changes these settings itself.
SOUND={'mic':('Your Lapis mic is muted','On the Lapis home screen, swipe right and turn on Onboard mic.'),
       'speaker':('Your Lapis speaker is muted','On the Lapis home screen, swipe right and turn up Speaker.'),
       'both':('Your Lapis mic and speaker are muted','On the Lapis home screen, swipe right, then turn on Onboard mic and turn up Speaker.'),
       'source':('Your Lapis is using a different mic','On the Lapis home screen, swipe right and choose Onboard mic.')}

class Invalid(Exception):pass

def sound(v):
    """The current sound problem in words, or nothing if there is none or it can't be read."""
    try:return '. '.join(SOUND[v.sound_problem()])
    except Exception:return ''

def device_switch(v,provider):
    """Select a saved provider from the device. Wake listening stays as it was."""
    # Never wait here: the caller also draws the face, and a web edit can take seconds.
    if not EDIT.acquire(blocking=False):raise Invalid('Busy. Try again')
    try:
        with v.control:
            if v.active():raise Invalid('In a call')
            if provider not in PROVIDERS or not v.configured(provider):raise Invalid('Not set up')
            if provider!=selected():setting(provider=provider);v.error=''
    finally:EDIT.release()

def device_wake(v,on):
    """Turn wake listening on or off from the device, saved like Pause and Resume wake."""
    if not EDIT.acquire(blocking=False):raise Invalid('Busy. Try again')
    try:
        with v.control:
            if v.active():raise Invalid('In a call')
            if not on:return v.cancel(True)
            if not v.configured(selected()):raise Invalid('Set up a provider first')
            v.begin(False)
    finally:EDIT.release()

def field(obj,key,limit=512):
    val=obj.get(key,'')
    if not isinstance(val,str) or len(val)>limit or chr(0) in val:raise Invalid('Check the text and length.')
    return val.strip()

def boolean(obj,key):
    if type(obj.get(key))!=bool:raise Invalid('Choose on or off.')
    return obj[key]

def state(v):
    conf=prefs();op=store.load(OPENAI,{});gem=store.load(GEMINI,{})
    saved=dict(elevenlabs=bool(v.profile),openai=bool(op),gemini=bool(gem),duplex=bool(gem))
    services=connectors.status()
    current=getattr(v,'current',None)
    return dict(provider=selected(),**saved,
        sound=SOUND.get(getattr(v,'blocked','')) if v.enabled and v.visible else None,
        eleven_agent=v.profile['agent'][-4:] if v.profile else '',
        security=security.status(v.profile,op,gem),
        gemini_settings=dict(voice=gemini_voices.ident(gem.get('voice')),search=gem.get('search',False),drafts=gem.get('drafts',False),voices=gemini_voices.STARTERS,added=conf.get('gemini_added',[])),
        agent_tools=conf.get('agent_tools') if v.profile else None,typed_tests={k:r for k,r in agent_test.last.items() if saved[k]},
        typed_job=agent_test.progress(),
        services=services,selected_services=connectors.enabled(conf,services),
        voice=op.get('voice',openai_live.DEFAULT_VOICE),voices=openai_live.VOICES,search=op.get('search',False),drafts=op.get('drafts',False),
        enabled=v.enabled,paused=not v.enabled,visible=v.visible,active=v.active(),status=v.status,
        light=strip.config,light_error=strip.error,light_ready=strip.shown,light_report=strip.report(),
        quiet_seconds=quiet_seconds(),ending=bool(current and current.stop.is_set()),
        phase=v.phase,error=v.error,poses=list(expressions.POSES),memory=store.read(MEMORY)[:2000],
        memory_enabled=conf.get('memory_enabled',False),eleven_memory=True,
        tasks=[{k:r[k] for k in ('id','created','request','sent','done')} for r in tasks.items()],bridge=bridge.available())

def send_task(row):
    if row['done']:raise Invalid('Reopen this task before sending it.')
    if row['sent']:raise Invalid('This task was already sent. Check the chat.')
    if not bridge.available():raise Invalid('Chat is unavailable. Copy the task and paste it into chat instead.')
    store.save(bridge.DRAFT,dict(created=time.time(),request=row['request']))
    ident=bridge.draft()[1]
    # Record the attempt first, so an interrupted send can never go out twice.
    tasks.update(row['id'],sent='unknown',sent_at=int(time.time()),review=ident)
    try:result=bridge.exchange(ident)
    except OSError:result='unknown'
    if result=='stale':tasks.update(row['id'],sent='',review='')
    if result!='sent':raise Invalid('Delivery not confirmed. Check the chat before trying again.')
    tasks.update(row['id'],sent='sent')
    return 'Sent for review. Confirm in the Lapis chat before any work starts.'

def gemini_key(key):
    if not re.fullmatch('[!-~]{20,512}',key) or key.startswith('sk'):raise Invalid('Enter a Gemini API key from Google AI Studio.')
    return key

def add_gemini_voice(wanted):
    """Check a voice with Google, keep it in the list and select it."""
    saved=store.load(GEMINI)
    if not saved:raise Invalid('Save a Gemini key first.')
    try:row=gemini_voices.lookup(saved['key'],wanted)
    except gemini_voices.NotFound as ex:raise Invalid(str(ex)) from None
    if row[0] not in [r[0] for r in gemini_voices.STARTERS]:
        setting(gemini_added=[row]+[r for r in prefs().get('gemini_added',[]) if r[0]!=row[0]][:9])
    store.save(GEMINI,dict(saved,voice=row[0],language=row[2]))
    return row

def set_eleven_voice(key,agent,voice):
    """Change only the voice of an ElevenLabs agent, then read it back."""
    url='https://api.elevenlabs.io/v1/convai/agents/'+urllib.parse.quote(agent,safe='')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),security.DirectOnly())
    def call(body=None):
        request=urllib.request.Request(url,body and json.dumps(body).encode(),{'xi-api-key':key,'Content-Type':'application/json'},method='PATCH' if body else 'GET')
        with opener.open(request,timeout=15) as reply:return json.loads(reply.read(4_000_000))
    try:
        call({'conversation_config':{'tts':{'voice_id':voice}}});now=call()['conversation_config']['tts']['voice_id']
    except urllib.error.HTTPError as error:
        error.close()
        raise Invalid('ElevenLabs refused the voice change. Check the voice ID, and that your key has Agents write access.') from None
    except (OSError,ValueError,KeyError):raise Invalid('ElevenLabs did not confirm the voice change. Check the agent in its dashboard.') from None
    if now!=voice:raise Invalid('ElevenLabs did not confirm the voice change. Check the agent in its dashboard.')

def duplex_note(obj):
    try:security.check('duplex',obj);return ''
    except security.CheckFailed:return ' This key can’t use Duplex 1 right now.'

def forget_answers(provider):
    for key in list(agent_test.last):
        if account(key)==provider:agent_test.last.pop(key)

def action(v,data):
    try:return _action(v,data)
    except (security.CheckFailed,store.VaultError,agent_test.TestError) as ex:raise Invalid(str(ex)) from None

def _action(v,data):
    name=field(data,'action',24)
    provider=field(data,'provider',24)
    if name in ('provider','agent_test') and provider not in PROVIDERS:raise Invalid('Choose a provider.')
    if name in ('forget','test_key','replace_key','sample') and provider not in ('elevenlabs','openai','gemini'):raise Invalid('Choose a provider.')
    if name in ('pause','stop'):
        v.cancel(name=='pause')
        return 'Wake listening paused.' if name=='pause' else ('Stopping…' if v.active() else 'Call ended.')
    if name=='stop_answer':return 'Stopping…' if agent_test.stop() else 'Nothing is playing.'
    if name in ('talk','resume'):
        if not v.configured():raise Invalid('Connect the selected provider in Setup.')
        if name=='talk' and not v.visible:raise Invalid('Open Lapis Voice on the device first.')
        problem='' if v.active() else sound(v)
        if name=='talk' and problem:raise Invalid('The call can’t start. '+problem)
        v.begin(name=='talk')
        if problem:return '“Hey Lapis” is on, but it won’t work yet. '+problem
        return 'Call requested.' if name=='talk' else 'Wake listening enabled while Lapis Voice is visible.'
    if name=='quiet':
        seconds=field(data,'seconds',2)
        if seconds not in ('20','45'):raise Invalid('Choose a silence limit.')
        setting(quiet_seconds=int(seconds))
        return 'Silence limit saved for new calls.'
    if name=='check_services':
        try:result=bridge.exchange('check-services')
        except OSError:raise Invalid('Review bridge unavailable. Reconnect it in Lapis chat.')
        if result!='checked':raise Invalid('Could not check connections. See Settings → Connectors in Lapis.')
        keep=connectors.enabled(prefs())
        if prefs().get('voice_connectors',[])!=keep:setting(voice_connectors=keep)
        return 'Google and GitHub checked. Notion is verified separately in chat.'
    if name=='services':
        raw=field(data,'services',100)
        choices=raw.split(',') if raw else []
        states=connectors.status()
        if any(key not in states or states[key]['state']!='connected' for key in choices):
            raise Invalid('A service is unavailable. Refresh connections and check your choices.')
        setting(voice_connectors=[key for key in connectors.LABELS if key in choices])
        return 'Service names saved for future calls.' if choices else 'Connector sharing is off.'
    if name in ('light','preview_light'):
        try:config=checked(data)
        except ValueError:raise Invalid('Choose an effect, color and brightness from the list.')
        if name=='light':
            setting(light=config);strip.configure(config)
            return 'Response light saved.' if config['mode']!='off' else 'Response light off. System lighting is unchanged.'
        if v.active():raise Invalid('End the call before previewing the light.')
        if config['mode']=='off':raise Invalid('Choose an effect to preview.')
        if not v.visible or not strip.demo(config):raise Invalid('Keep Lapis Voice in front on Lapis. Stealth disables app lights.')
        return 'Three-second preview requested on Lapis.'
    if name in ('look','doze'):
        if not v.visible:raise Invalid('Open Lapis Voice on the device first.')
        if v.active():raise Invalid('End the call before previewing a face.')
        if name=='doze':expressions.preview_sleep()
        elif field(data,'look') in expressions.POSES:expressions.feel(data['look'],4)
        else:raise Invalid('Choose a face.')
        return 'Preview requested for the device screen.'
    if name=='memory':
        text=field(data,'text',2000);use=boolean(data,'enabled') and bool(text)
        if not use:setting(memory_enabled=False)
        if text:store.write(MEMORY,text)
        else:MEMORY.unlink(missing_ok=True)
        if use:setting(memory_enabled=True)
        return 'Notes saved for future calls.' if use else ('Saved privately on Lapis.' if text else 'Notes cleared.')
    if name=='draft':
        value=field(data,'text',1500)
        if not value:raise Invalid('Write a task first.')
        try:tasks.add(value)
        except tasks.Full as ex:raise Invalid(str(ex)) from None
        return 'Task saved on Lapis. Nothing was sent.'
    if name=='tasks_clear':
        tasks.clear_done();return 'Completed tasks deleted.'
    if name in ('send','dismiss','task_done'):
        with face_tools.draft_lock,tasks.lock:
            row=tasks.get(field(data,'id',32))
            if not row:raise Invalid('That task is no longer saved. Refresh the list.')
            if name=='send':return send_task(row)
            # A finished or deleted task must no longer be readable from its review notice.
            finished=name=='dismiss' or boolean(data,'done')
            if finished and row.get('review') and bridge.draft()[1]==row['review']:bridge.DRAFT.unlink(missing_ok=True)
            if name=='dismiss':
                tasks.remove(row['id']);return 'Task deleted.'
            tasks.update(row['id'],done=finished)
            return 'Task completed.' if finished else 'Task reopened.'
    if v.active():raise Invalid('End the call before changing providers or settings.')
    if name=='provider':
        if not v.configured(provider):raise Invalid('Save that provider first.')
        v.cancel(True);setting(provider=provider);v.error=''
        return 'Provider selected. Resume wake listening when ready.'
    if name=='forget':
        if account(selected())==provider:v.cancel(True)
        if provider=='elevenlabs':v.config.unlink(missing_ok=True);v.profile=None;setting(agent_tools=None)
        else:vault(provider).unlink(missing_ok=True)
        forget_answers(provider)
        return 'Local key removed. No cloud data was changed.'
    if name=='agent_test':
        saved=v.profile if provider=='elevenlabs' else store.load(vault(provider))
        if not saved:raise Invalid('Connect that provider in Setup first.')
        question=field(data,'text',300);speak=boolean(data,'speak')
        if not question:raise Invalid('Type a question first.')
        agent_test.begin(v,question,provider,dict(saved),speak,memory())
        return 'Question sent. '+('Listen on your Lapis.' if speak else 'The answer will appear here.')
    if name=='sample':
        # OpenAI and Gemini can play a listed voice before it is saved. ElevenLabs plays its agent's voice.
        saved=v.profile if provider=='elevenlabs' else store.load(vault(provider))
        if not saved:raise Invalid('Connect that provider first.')
        obj=dict(saved)
        if provider!='elevenlabs':
            voice=field(data,'voice',64) or saved.get('voice','')
            if provider=='gemini':
                row=next((r for r in gemini_voices.STARTERS+prefs().get('gemini_added',[]) if r[0]==gemini_voices.ident(voice)),None)
                if not row:raise Invalid('Choose a listed voice.')
                obj.update(voice=row[0],language=row[2])
            elif voice not in openai_live.VOICES:raise Invalid('Choose a listed voice.')
            else:obj['voice']=voice
        agent_test.begin(v,'',provider,obj,True,trial=True)
        return 'Playing a sample on your Lapis.'
    if name=='agent_tools':
        if not v.profile:raise Invalid('Connect ElevenLabs in Setup first.')
        names=agent_test.tools(v)
        setting(agent_tools=dict(at=int(time.time()),names=names,exa='exa_search' in names))
        return 'Exa web search is added to this agent.' if 'exa_search' in names else 'Exa isn’t added to this agent yet. See the guide.'
    if name in ('test_key','replace_key'):
        eleven=provider=='elevenlabs'
        old=v.profile if eleven else store.load(vault(provider))
        if not old:raise Invalid('Save a provider first.')
        obj=dict(old)
        if name=='replace_key':
            key=field(data,'key')
            if eleven:key,_=v.credentials(key,'')
            elif provider=='gemini':key=gemini_key(key)
            elif not re.fullmatch(r'sk-[!-~]{12,509}',key):raise Invalid('Enter an OpenAI project API key.')
            if key==old['key']:raise Invalid('That key is already saved.')
            obj['key']=key
        verified=security.check(provider,obj)
        obj['tested_at']=verified
        if provider=='openai':obj['live_checked_at']=verified
        if name=='replace_key':
            obj['key_updated']=verified;obj.pop('imported_at',None)
        store.save(v.config if eleven else vault(provider),obj)
        if eleven:v.profile=obj
        if provider==account(selected()) and v.error.startswith(('OpenAI','Google','Gemini')):v.error=''
        extra=duplex_note(obj) if provider=='gemini' else ''
        if name=='replace_key':return 'Connection checked. New key saved; provider settings kept.'+extra
        if provider=='gemini':return 'Key and Gemini Live 1 access verified. No voice session was started.'+extra
        return 'Read access verified. No voice call was made.' if eleven else 'Model and Live connection verified. No voice session was started.'
    if name=='add_voice':
        wanted=field(data,'text',64)
        if not wanted:raise Invalid('Type a Google voice name first.')
        row=add_gemini_voice(wanted)
        return row[1]+' is now your Gemini voice.'
    if name=='gemini':
        old=store.load(GEMINI,{});key=gemini_key(field(data,'key') or old.get('key',''))
        voice=field(data,'voice',64);row=next((r for r in gemini_voices.STARTERS+prefs().get('gemini_added',[]) if r[0]==voice),None)
        if not row:raise Invalid('Choose a listed voice.')
        obj=dict(old,key=key,voice=voice,language=row[2],search=boolean(data,'search'),drafts=boolean(data,'drafts'));extra=''
        if old.get('key')!=key:
            obj['key_updated']=obj['tested_at']=security.check('gemini',obj);extra=duplex_note(obj)
        store.save(GEMINI,obj);forget_answers('gemini')
        return ('Gemini saved. Your next call uses it.' if account(selected())=='gemini' else 'Gemini saved. Choose Live 1 or Duplex 1 under Use for calls.')+extra
    if name=='openai':
        old=store.load(OPENAI,{})
        key=field(data,'key') or old.get('key','')
        voice=field(data,'voice',64);search=boolean(data,'search')
        if not re.fullmatch(r'sk-[!-~]{12,509}',key):raise Invalid('Enter an OpenAI project API key beginning with sk-.')
        if voice not in openai_live.VOICES:raise Invalid('Choose a listed voice.')
        obj=dict(old,key=key,voice=voice,search=search,drafts=boolean(data,'drafts'))
        if old.get('key')!=key:
            obj['key_updated']=obj['tested_at']=obj['live_checked_at']=security.check('openai',obj)
            obj.pop('imported_at',None)
        store.save(OPENAI,obj);agent_test.last.pop('openai',None)
        return 'OpenAI saved. '+('Your next call uses it.' if selected()=='openai' else 'Choose it under Use for calls.')
    if name=='eleven':
        # Blank fields keep what is saved. A new agent is made only on request, or when none is saved.
        old=v.profile or {};typed=field(data,'key');agent=field(data,'agent',120);voice=field(data,'voice_id',100)
        fresh=boolean(data,'new_agent') if old else not agent
        if fresh and agent:raise Invalid('Clear the agent ID, or turn off Create a new agent.')
        if agent and not re.fullmatch('[a-zA-Z0-9_-]{5,120}',agent):raise Invalid('Check the ElevenLabs agent ID.')
        key,voice=v.credentials(typed or old.get('key',''),voice)
        agent=agent or ('' if fresh else old['agent'])
        same_key=old.get('key')==key;same_agent=not fresh and old.get('agent')==agent
        if same_key and same_agent and not voice:raise Invalid('Nothing to change. Enter a new agent ID, voice ID or key.')
        obj=dict(old) if same_key else dict(key=key,key_updated=int(time.time()))
        if fresh:agent=v.create(key,voice);obj['tested_at']=None
        else:
            if not (same_key and same_agent):obj['tested_at']=security.check('elevenlabs',dict(key=key,agent=agent))
            if voice:set_eleven_voice(key,agent,voice)
        obj['agent']=agent
        store.save(v.config,obj);v.profile=obj;agent_test.last.pop('elevenlabs',None)
        if not same_agent:setting(agent_tools=None)
        done='New ElevenLabs agent created.' if fresh else 'Voice changed.' if voice and same_agent and same_key else 'ElevenLabs saved.'
        return done+(' Your next call uses it.' if selected()=='elevenlabs' else ' Choose ElevenLabs under Use for calls.')
    if name=='tune' and v.profile:
        v.tune(v.profile);return 'Cloud silence limit disabled. Lapis manages long replies.'
    raise Invalid('Unknown action or missing provider.')
