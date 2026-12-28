"""A short Gemini voice list, plus any other Google voice the user adds by name."""
import json, re, urllib.parse, urllib.request
from voice_security import DirectOnly

URL='https://generativelanguage.googleapis.com/v1beta/voices?type=prebuilt&page_size=1000'
DEFAULT='en-us-fola'
# Rows are [id, name, language].
STARTERS=[[DEFAULT,'Fola','en-US']]+[[n.lower(),n,'en-US'] for n in (
    'Achernar','Achird','Algenib','Algieba','Alnilam','Aoede','Autonoe','Callirrhoe','Charon','Despina','Enceladus','Erinome',
    'Fenrir','Gacrux','Iapetus','Kore','Laomedeia','Leda','Orus','Puck','Pulcherrima','Rasalgethi','Sadachbia','Sadaltager',
    'Schedar','Sulafat','Umbriel','Vindemiatrix','Zephyr','Zubenelgenubi')]

class NotFound(Exception):
    """Only fixed, locally written messages."""

def ident(value):
    """Accept names saved by the first version, such as Fola or Kore."""
    value=str(value or DEFAULT).lower()
    return DEFAULT if value=='fola' else value

def lookup(key,wanted):
    """Find one voice by name or ID. Google accepts unknown voices and only fails later, so check first."""
    wanted=wanted.strip().lower();token='';found=[]
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),DirectOnly())
    try:
        for _ in range(10):
            url=URL+('&page_token='+urllib.parse.quote(token,safe='') if token else '')
            with opener.open(urllib.request.Request(url,headers={'x-goog-api-key':key}),timeout=15) as r:data=json.loads(r.read(4_000_000))
            for v in data.get('voices') or []:
                row=[str(v.get(k) or '') for k in ('id','display_name','language_code')]
                if not (re.fullmatch('[a-z0-9-]{2,64}',row[0]) and row[1].isprintable() and re.fullmatch('[A-Za-z]{2,3}-[A-Za-z0-9]{2,4}',row[2])):continue
                if row[0]==wanted:return [row[0],row[1][:60],row[2]]
                if row[1].lower()==wanted:found.append([row[0],row[1][:60],row[2]])
            token=data.get('next_page_token') or ''
            if not token:break
    except (OSError,ValueError):raise NotFound('Google’s voices could not be checked. Try again later.') from None
    if not found:raise NotFound('Google has no voice with that name. Check the spelling in Google AI Studio.')
    if len(found)>1:raise NotFound('Several voices share that name. Use the voice ID, such as '+found[0][0]+'.')
    return found[0]
