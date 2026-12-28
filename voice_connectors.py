"""Only connector availability and opt-in service names, never account contents."""
import json
import subprocess
import time
import voice_code as store

LABELS = {'gmail':'Gmail', 'calendar':'Google Calendar', 'drive':'Google Drive',
          'notion':'Notion', 'github':'GitHub'}
GOOGLE = ('gmail','calendar','drive')
MAX_AGE = 86400


def probe():
    """Run only inside the workbench bridge, never the device service."""
    result = {key:None for key in (*GOOGLE, 'github')}
    try:
        r = subprocess.run(['lapis','gws','list'], capture_output=True, text=True, timeout=4, check=True)
        obj = json.loads(r.stdout)
        if obj.get('ok') and obj['data']['status'] in ('connected','disconnected','not_connected'):
            services = {name for account in obj['data']['accounts'] if account['status']=='connected'
                        for name in account['services'] if isinstance(name,str)}
            result.update({k:k in services for k in GOOGLE})
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        pass
    try:
        r = subprocess.run(['gh','auth','status','--hostname','github.com'], capture_output=True,
                           text=True, timeout=4, stdin=subprocess.DEVNULL)
        if r.returncode==0:result['github']=True
        elif 'not logged' in (r.stderr+r.stdout).lower():result['github']=False
    except (OSError,subprocess.SubprocessError):pass
    store.save(store.DATA/'connector-status.json',{'at':time.time(),'services':result})
    return 'checked' if any(v is not None for v in result.values()) else 'unavailable'


def remember_notion(connected):
    # The authenticated Notion tool exists in chat only. Never copy its raw result.
    if type(connected) is not bool:raise ValueError('Expected a verified boolean')
    store.save(store.DATA/'notion-status.json',{'at':time.time(),'services':{'notion':connected}})


def status():
    result={}
    for name,keys in [('connector-status',(*GOOGLE,'github')),('notion-status',('notion',))]:
        try:
            record=store.load(store.DATA/(name+'.json'),{})
            at=record.get('at',0);flags=record.get('services',{})
            if not isinstance(at,(float,int)) or not 0<at<=time.time() or not isinstance(flags,dict):at=0;flags={}
        except (ValueError,OSError,AttributeError):at=0;flags={}
        for key in keys:
            val=flags.get(key)
            state='unknown' if type(val) is not bool else 'stale' if time.time()-at>=MAX_AGE else 'connected' if val else 'disconnected'
            result[key]=dict(label=LABELS[key],state=state,at=int(at))
    return {key:result[key] for key in LABELS}


def enabled(prefs,states=None):
    choices=prefs.get('voice_connectors',[])
    if type(choices)!=list or not choices:return []
    states=status() if states is None else states
    return [key for key in LABELS if key in choices and states[key]['state']=='connected']


def context(prefs):
    names=', '.join(LABELS[k] for k in enabled(prefs))
    if not names:return ''
    return ('The user selected these Lapis services for task planning only: '+names+'. '
            'You cannot access their data or perform actions. Never claim to have checked an account. '
            'Offer a draft for review in Lapis chat. Never include account details in web searches.')
