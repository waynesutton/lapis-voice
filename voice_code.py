"""Private Lapis Voice storage and terminal-only code recovery."""
import os, secrets, stat, sys, tempfile, re, json, subprocess
from pathlib import Path

DATA = Path.home()/'.config/lapis-face'
CODE = DATA/'setup-code.cred'
ELEVEN = DATA/'elevenlabs.cred'
OPENAI = DATA/'openai.cred'
GEMINI = DATA/'gemini.cred'

class VaultError(Exception):pass

def transform(path, value, *, encrypt):
    # The system service holds the host key. The secret never enters argv or a temporary file.
    cmd=['/usr/bin/systemd-creds','--user','--name=lapis-voice-'+path.stem]
    if encrypt:cmd.append('--with-key=host')
    cmd.extend(['encrypt' if encrypt else 'decrypt','-','-'])
    try:
        result=subprocess.run(cmd,input=value.encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              timeout=6,check=True,env={'PATH':'/usr/bin:/bin','LC_ALL':'C'})
        return result.stdout.decode()
    except (OSError,subprocess.SubprocessError,UnicodeError):
        raise VaultError('Linux credential storage is unavailable. Check this device before retrying.') from None


def check():
    DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    info=DATA.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077:
        raise PermissionError('Voice settings must be a private directory')

def read(path, fallback=''):
    check()
    try: info=path.lstat()
    except FileNotFoundError: return fallback
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077 or info.st_size>64000:
        raise PermissionError('Check private settings permissions')
    value=path.read_text()
    return transform(path,value,encrypt=False) if path.suffix=='.cred' else value

def write(path, data):
    check()
    if path.suffix=='.cred':
        sealed=transform(path,data,encrypt=True)
        if not sealed or transform(path,sealed,encrypt=False)!=data:
            raise VaultError('Credential verification failed. Existing data was not replaced.')
        data=sealed
    fd,tmp=tempfile.mkstemp(dir=DATA)
    try:
        with os.fdopen(fd,'w') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
        parent=os.open(DATA,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(parent)
        finally:os.close(parent)
    finally: Path(tmp).unlink(missing_ok=True)

def load(path, default=None):
    return json.loads(read(path) or 'null') or default

def save(path, value):write(path,json.dumps(value,ensure_ascii=False))

def migrate():
    """Offline upgrade only. Verify all replacements before unlinking legacy files."""
    check()
    pending=[]
    for legacy,new in [('voice.json',ELEVEN),('openai.json',OPENAI),('setup-code',CODE)]:
        old=DATA/legacy
        if not old.exists():continue
        raw=read(old)
        if new==CODE:
            if not re.fullmatch('[0-9]{8}',raw.strip()):raise VaultError('Invalid legacy code')
            value=raw
        else:
            profile=json.loads(raw)
            if not profile.get('key') or not profile.get('agent' if new==ELEVEN else 'voice'):
                raise VaultError('Invalid provider profile')
            profile['imported_at']=int(old.stat().st_mtime)
            value=json.dumps(profile,ensure_ascii=False)
        if not new.exists():write(new,value)
        if read(new)!=value:raise VaultError('Credential conflict; retained both files')
        pending.append((old,new,raw,value))
    for old,new,raw,value in pending:
        if read(old)!=raw or read(new)!=value:raise VaultError('Concurrent settings change')
    for old,_,_,_ in pending:old.unlink()
    return len(pending)

def code():
    value=read(CODE).strip()
    if not re.fullmatch('[0-9]{8}',value):raise PermissionError('Reset the setup code in Terminal')
    return value

def reset():
    if (DATA/'setup-code').exists():raise VaultError('Finish the encrypted upgrade before rotating the setup code.')
    try:old=read(CODE).strip()
    except VaultError:old=''
    new=old
    while new==old:new=str(10000000+secrets.randbelow(90000000))
    write(CODE,new+'\n');return new

if __name__=='__main__':
    if not sys.stdin.isatty() or not sys.stdout.isatty() or sys.argv[1:] not in (['show'],['reset']):
        sys.exit('Run python3 voice_code.py show or reset in a private Lapis terminal.')
    if sys.argv[1]=='reset' and input('Invalidate the old code and all sessions? Type RESET: ')!='RESET':sys.exit('Cancelled.')
    # The first "show" on a new install creates the code.
    value=reset() if sys.argv[1]=='reset' or not CODE.exists() else code()
    print('\033[?1049h\033[2J\033[HPrivate Lapis Voice setup code:',value)
    try: input('Save it in your password manager. Press Enter to hide. ')
    finally:print('\033[?1049l',end='',flush=True)
