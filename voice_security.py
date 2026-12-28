"""Local audit signals and read-only provider and transport checks. No audio, prompts or API writes."""
import hashlib, os, stat, time, urllib.request, urllib.error
from pathlib import Path
import voice_code as store

SYNC_REVIEWED=store.DATA/'sync-reviewed'  # SHA-256 of a backup script you checked. Optional.
SYNC_SCRIPT=Path.home()/'projects/lapis-sync/scripts/backup.py'

class CheckFailed(Exception):pass
class DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def check(provider,profile):
    if provider=='elevenlabs':
        from urllib.parse import quote
        url='https://api.elevenlabs.io/v1/convai/agents/'+quote(profile['agent'],safe='')
        headers={'xi-api-key':profile['key']}
    elif provider=='openai':
        url='https://api.openai.com/v1/models/gpt-live-1.2'
        headers={'Authorization':'Bearer '+profile['key']}
    elif provider in ('gemini','duplex'):
        url='https://generativelanguage.googleapis.com/v1beta/models/'+('gemini-live-1' if provider=='gemini' else 'gemini-live-duplex-1')
        headers={'x-goog-api-key':profile['key']}
    else:raise CheckFailed('Choose a saved provider.')
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),DirectOnly())
        with opener.open(urllib.request.Request(url,headers=headers),timeout=8) as result:
            if result.status!=200:raise CheckFailed('Unexpected provider response. No key was changed.')
    except urllib.error.HTTPError as err:
        err.close()
        reason={401:'Provider rejected this key.',403:'Check the key’s read permissions.',
                404:'The selected agent or model is unavailable to this key.',
                429:'Provider limit reached. Try later.'}.get(err.code,'Provider check failed.')
        if provider in ('gemini','duplex') and err.code in (400,401):
            reason='Google rejected this key. A new key can take a minute to start working.'
        raise CheckFailed(reason+' No key was changed.') from None
    except (OSError,ValueError):raise CheckFailed('Provider unavailable. No key was changed.') from None
    if provider=='openai':
        import openai_live
        try:openai_live.check_connection(profile['key'])
        except openai_live.LiveError as exc:raise CheckFailed(str(exc)+' No key was changed.') from None
    return int(time.time())

def private(path,mode):
    try:
        s=path.lstat()
        return s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==mode and (
            stat.S_ISDIR(s.st_mode) if mode==0o700 else stat.S_ISREG(s.st_mode))
    except OSError:return False

def status(eleven,op,gem=None):
    try:excluded=hashlib.sha256(SYNC_SCRIPT.read_bytes()).hexdigest()==store.read(SYNC_REVIEWED).strip()
    except FileNotFoundError:excluded=None  # Lapis Sync is not installed here.
    except OSError:excluded=False
    files=[store.CODE]+([store.ELEVEN] if eleven else [])+([store.OPENAI] if op else [])+([store.GEMINI] if gem else [])
    protected=private(store.DATA,0o700) and all(private(path,0o600) for path in files)
    legacy=any((store.DATA/name).exists() for name in ('voice.json','openai.json','setup-code'))
    def metadata(obj):
        return {k:obj.get(k) for k in ('key_updated','imported_at','tested_at','live_checked_at')} if obj else None
    return dict(protected=protected and not legacy,excluded=excluded,
                elevenlabs=metadata(eleven),openai=metadata(op),gemini=metadata(gem))
