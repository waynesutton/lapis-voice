"""Install Lapis Voice for the current user. No root, no pip.

  python3 install.py              download checked dependencies into runtime/
  python3 install.py --service    also start Lapis Voice now and at every boot
  python3 install.py --uninstall  remove the service and shortcut, keep settings
"""
import hashlib, io, os, platform, re, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / 'runtime'
UNIT = Path.home() / '.config/systemd/user/lapis-voice-face.service'
SHORTCUT = Path.home() / '.local/bin/lapis-voice-code'
PYPI = 'https://files.pythonhosted.org/packages/'
# Every file is checked against its SHA-256 before anything is unpacked.
FILES = [
    ('Vosk 0.3.45', PYPI + 'a4/23/3130a69fa0bf4f5566a52e415c18cd854bf561547bb6505666a6eb1bb625/vosk-0.3.45-py3-none-manylinux2014_aarch64.whl',
     '54efb47dd890e544e9e20f0316413acec7f8680d04ec095c6140ab4e70262704', ('vosk/libvosk.so', 'vosk-0.3.45.dist-info/')),
    ('websocket-client 1.8.0', PYPI + '5a/84/44687a29792a70e111c5c477230a72c4b957d88d16141199bf9acb7537a3/websocket_client-1.8.0-py3-none-any.whl',
     '17b44cc997f5c498e809b22cdf2d9c7a9e71c02c8cc2b6c56e7c2d1239bfa526', ('websocket/', 'websocket_client-1.8.0.dist-info/')),
    ('dbus-fast 4.0.4', 'https://files.pythonhosted.org/packages/e9/3e/d8b733cca2dc03746496c2ea799125414cd875830a8cb384f1395ab6993d/dbus_fast-4.0.4-cp313-cp313-manylinux2014_aarch64.manylinux_2_17_aarch64.manylinux_2_28_aarch64.whl',
     '1fe60ce3a97e265a3ad117b7f40fc8c08357781b1a2ed3e853f29f9e35d24af7', ('dbus_fast/', 'dbus_fast-4.0.4.dist-info/')),
    ('Vosk English speech model', 'https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip',
     '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498', ('vosk-model-small-en-us-0.15/',)),
]


def fetch(url, limit=60_000_000):
    with urllib.request.urlopen(url, timeout=60) as response:
        if not response.geturl().startswith('https://'):
            raise ValueError('Insecure redirect')
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Download too large')
    return data


def dependencies():
    if platform.machine() != 'aarch64' or sys.version_info[:2] != (3, 13):
        sys.exit('Lapis Voice needs a Lapis with CPython 3.13. Run: /usr/bin/python3 install.py')
    if RUNTIME.exists():
        print('Dependencies are already installed.')
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        stage = Path(tmp) / 'runtime'
        for name, url, digest, wanted in FILES:
            print('Downloading', name, flush=True)
            data = fetch(url)
            if hashlib.sha256(data).hexdigest() != digest:
                sys.exit(name + ' did not match its expected checksum. Nothing was installed.')
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                archive.extractall(stage, [n for n in archive.namelist() if n.startswith(wanted)])
        stage.rename(RUNTIME)
    print('Dependencies installed in', RUNTIME)


def systemctl(*args):
    return subprocess.run(['systemctl', '--user', *args]).returncode == 0


def service():
    if re.search(r'[\s%"\\\\]', str(ROOT)):
        sys.exit('Move this folder to a path without spaces or % signs first.')
    text = f"""[Unit]
Description=Lapis Voice
StartLimitIntervalSec=0

[Service]
WorkingDirectory={ROOT}
ExecStart=/usr/bin/python3 -u {ROOT}/lapis_face.py --resume-voice
Restart=on-failure
RestartSec=10s

[Install]
WantedBy=default.target
"""
    if UNIT.exists() and f'WorkingDirectory={ROOT}\n' not in UNIT.read_text():
        sys.exit(f'Another copy of Lapis Voice is installed. Uninstall it first, or remove {UNIT}.')
    if SHORTCUT.exists() and SHORTCUT.resolve() != ROOT / 'voice_code.py':
        sys.exit(f'{SHORTCUT} belongs to another copy. Remove it first.')
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    SHORTCUT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(text)
    SHORTCUT.unlink(missing_ok=True)
    SHORTCUT.symlink_to(ROOT / 'voice_code.py')
    if not (systemctl('daemon-reload') and systemctl('enable', '--now', UNIT.name)):
        sys.exit(f'The service file is ready, but it did not start. In a Lapis terminal, run:\n  systemctl --user enable --now {UNIT.name}')
    print('Lapis Voice is running. Get your setup code in a private terminal:\n  python3 ~/.local/bin/lapis-voice-code show\nThen open http://localhost:8765')


def uninstall():
    if UNIT.exists():
        if f'WorkingDirectory={ROOT}\n' not in UNIT.read_text():
            sys.exit('The installed service belongs to another copy. Nothing was removed.')
        if not systemctl('disable', '--now', UNIT.name):
            sys.exit('Could not stop the service. Try again in a Lapis terminal. Nothing was removed.')
        UNIT.unlink()
        systemctl('daemon-reload')
    if SHORTCUT.is_symlink() and SHORTCUT.resolve() == ROOT / 'voice_code.py':
        SHORTCUT.unlink()
    print('Service removed. Your keys, notes and tasks are still in ~/.config/lapis-face. Delete that folder to erase them.')


if __name__ == '__main__':
    if sys.argv[1:] not in ([], ['--service'], ['--uninstall']):
        sys.exit(__doc__)
    if sys.argv[1:] == ['--uninstall']:
        uninstall()
    else:
        dependencies()
        if sys.argv[1:] == ['--service']:
            service()
        else:
            print('Next: python3 install.py --service')
