"""Typed questions to either saved provider. Never uses the microphone."""
import base64, contextlib, json, threading, time, urllib.parse
from runtime import websocket
import face_tools, openai_live, gemini_live

LABELS={'exa_search':'Exa web search','lapis_assistant':'Lapis weather and device info'}
QUIET=4      # A reply may be a short preamble before a tool runs, so wait for more.
clock=time.monotonic
running=threading.Lock()
job=None     # Progress of the current or latest question, without its text.
sink_now=None  # Where the running answer goes. Stopping it ends the question.
last={}      # Latest result per provider, in memory only. Never written to disk or logs.

class TestError(Exception):
    """Only fixed, locally written messages."""

class Stopped(TestError):
    """The person stopped it, so this is not a fault."""

class Quiet:
    """Stands in for the speaker when an answer is text only, so it can still be stopped."""
    speaks=failed=False
    def __init__(self):self.stop=threading.Event()
    def finish(self):self.stop.set()
    def stopped(self):return self.stop.is_set()
    def play(self,b):pass
    def drain(self):pass

SAMPLE='Say exactly this and nothing else: Hi, I’m Lapis. This is how I sound.'

def stop():
    """End only the typed answer or voice sample. Never touches a call."""
    sink=sink_now
    if sink:sink.finish()
    return bool(sink)

def progress():
    sink=sink_now
    return job and dict(job,stopping=bool(job['running'] and sink and sink.stopped()))

def label(name):return LABELS.get(name,name[:60])

def tools(v):
    """Names only, from a read-only lookup of the saved agent."""
    prompt=v.api(v.profile['key'],'agents/'+urllib.parse.quote(v.profile['agent'],safe=''))['conversation_config']['agent']['prompt']
    names=[t['name'] for t in prompt.get('tools') or [] if isinstance(t.get('name'),str)]
    return [n[:60] for n in names[:20]]

def _local(call):
    # A test must never leave a task draft behind.
    if (call.get('parameters') or {}).get('action')=='handoff':
        return {'type':'client_tool_result','tool_call_id':call['tool_call_id'],'is_error':True,
                'result':'Task drafts are off in typed tests. Nothing was saved.'}
    return face_tools.handle(call)

def _talk(v,question,end,sink=None,notes='',sample=False):
    url=v.signed(v.profile);parts=urllib.parse.urlsplit(url)
    if (parts.scheme,parts.netloc,parts.path)!=('wss','api.elevenlabs.io','/v1/convai/conversation') or not parts.query:
        raise TestError('Unexpected ElevenLabs address. Nothing was sent.')
    ws=websocket.create_connection(url,timeout=8,redirect_limit=0,http_no_proxy=['*'],suppress_origin=True)
    ident='';replies=[];sent=None;heard=clock();greeting=0;sounded=False
    def send(msg):ws.send(json.dumps(msg))
    try:
        send({'type':'conversation_initiation_client_data',**({} if sink and sink.speaks else {'conversation_config_override':{'conversation':{'text_only':True}}})})
        ws.settimeout(.5)
        while clock()<end and not (sink and sink.stopped()):
            try:raw=ws.recv()
            except websocket.WebSocketTimeoutException:raw=None
            if raw=='':break
            if raw:
                if len(raw)>1048576:break
                msg=json.loads(raw);kind=msg['type']
                if kind=='ping':send({'type':'pong','event_id':msg['ping_event']['event_id']});continue
                heard=clock()
                if kind=='conversation_initiation_metadata':ident=msg['conversation_initiation_metadata_event']['conversation_id']
                elif kind=='client_tool_call':send(_local(msg['client_tool_call']))
                elif kind=='audio' and sink:
                    # Skip the greeting, unless a sample was asked for. It is the agent's own voice.
                    if sample or sent and msg['audio_event'].get('event_id',0)>greeting:
                        sink.play(base64.b64decode(msg['audio_event']['audio_base_64'],validate=True));sounded=True
                elif kind=='agent_response':
                    if sent or sample:replies.append(msg['agent_response_event']['agent_response'].strip())
                    else:greeting=msg['agent_response_event'].get('event_id',0);heard=float('-inf')  # Ask now.
            if sample and sounded and clock()-heard>=2:break
            if not sent and ident and clock()-heard>=3:
                if notes:send({'type':'contextual_update','text':v.NOTES+notes})
                send({'type':'user_message','text':question});sent=heard=clock()
            elif replies and clock()-heard>=QUIET:break
    finally:
        with contextlib.suppress(Exception):ws.close(timeout=.3)
        with contextlib.suppress(Exception):ws.shutdown()
    return ident,'\n'.join(r for r in replies if r)[:4000]

def _used(v,ident,end,sink=None):
    """What the agent really ran, from ElevenLabs' own record. None if unknown."""
    while ident and clock()<end and not (sink and sink.stopped()):
        time.sleep(1.5)
        try:data=v.api(v.profile['key'],'conversations/'+urllib.parse.quote(ident,safe=''))
        except Exception:return None
        if data.get('status')=='done':
            return [dict(name=label(str(r.get('tool_name'))),ok=not r.get('is_error'))
                    for turn in data.get('transcript') or [] for r in turn.get('tool_results') or []][:8]
        if data.get('status')=='failed':return None
    return None

def ask(v,question,provider='elevenlabs',saved=None,sink=None,notes=''):
    start=clock();ident=None
    extra=dict(sink=sink,**({'seconds':75} if sink.speaks else {})) if sink else {}
    if provider=='openai':
        try:reply,used=openai_live.ask_typed(saved['key'],saved['voice'],question,search=saved.get('search') is True,notes=notes,**extra)
        except openai_live.LiveError as exc:raise TestError(str(exc)) from None
    elif provider in gemini_live.MODELS:
        try:reply,used=gemini_live.ask_typed(provider,saved['key'],saved['voice'],question,language=saved.get('language',''),search=saved.get('search') is True,notes=notes,**extra)
        except openai_live.LiveError as exc:raise TestError(str(exc)) from None
    else:
        used=None
        try:ident,reply=_talk(v,question,start+24,sink,notes)
        except (TestError,v.InputError):raise
        except v.urllib.error.HTTPError:raise
        except Exception:raise TestError('The question could not reach your agent. Check the connection. If only text answers fail, allow the text-only override in the agent’s Security settings.') from None
    if not reply:
        if sink and sink.failed:raise TestError('Playback failed on Lapis. Check its sound output.')
        if sink and sink.stopped():raise Stopped('Stopped before an answer arrived.')
        raise TestError(('Your agent' if provider=='elevenlabs' else 'OpenAI' if provider=='openai' else 'Gemini')+' did not answer in time. Try again.')
    result=dict(question=question,reply=reply,used=used,at=int(time.time()))
    last[provider]=dict(result,checking=ident is not None)  # Show the text while it is still being spoken.
    if ident is not None:last[provider]=dict(result,used=_used(v,ident,clock()+8,sink))
    if sink:
        sink.drain()
        if sink.stopped() and not sink.failed:last[provider]=dict(last[provider],stopped=True)
    return last[provider]

def sample(v,provider,saved,sink):
    """Speak one short line in the provider's own voice. No notes, search or saved answer."""
    try:
        if provider=='openai':reply,_=openai_live.ask_typed(saved['key'],saved['voice'],SAMPLE,search=False,sink=sink,seconds=25,quiet=2)
        elif provider=='gemini':reply,_=gemini_live.ask_typed('gemini',saved['key'],saved['voice'],SAMPLE,language=saved.get('language',''),search=False,sink=sink,seconds=25)
        else:_,reply=_talk(v,SAMPLE,clock()+24,sink,sample=True)
    except openai_live.LiveError as exc:raise TestError(str(exc)) from None
    except (TestError,v.InputError,v.urllib.error.HTTPError):raise
    except Exception:raise TestError('The sample could not reach the provider. Check the connection.') from None
    if not reply and not sink.stopped():raise TestError('No sample came back. Try again.')
    sink.drain()

def begin(v,question,provider,saved,speak,notes='',trial=False):
    """Start in the background, so Pause and End call keep working."""
    global job,sink_now
    if not running.acquire(blocking=False):raise TestError('Lapis is still answering. Stop it first.')
    sink=None
    try:
        sink=v.speak_typed(gemini_live.RATE if provider in gemini_live.MODELS else 16000) if speak else Quiet()
        sink_now=sink
        job=dict(id=time.time_ns()//1000000,provider=provider,speak=speak,sample=trial,running=True,error='',note='')
        threading.Thread(target=_run,args=(v,question,provider,saved,sink,notes,trial),daemon=True).start()
    except BaseException:
        if speak and sink:v.end_typed(sink)
        job=sink_now=None;running.release();raise

def _run(v,question,provider,saved,sink,notes,trial=False):
    global job,sink_now
    error=note=''
    try:
        if trial:sample(v,provider,saved,sink)
        else:ask(v,question,provider,saved,sink,notes)
        if sink.failed:error='Lapis couldn’t play the answer. Check its sound output.'
    except Stopped as exc:note=str(exc)
    except (TestError,v.InputError) as exc:error=str(exc)
    except v.urllib.error.HTTPError as exc:error=v.api_error(exc)
    except Exception:error='That didn’t work. Try again.'
    finally:
        if sink.speaks:v.end_typed(sink)
        sink_now=None;job=dict(job,running=False,error=error,note=note);running.release()
