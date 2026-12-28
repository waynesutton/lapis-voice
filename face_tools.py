import threading
import voice_tasks
draft_lock=threading.RLock()
import datetime, json, subprocess, time, urllib.parse, urllib.request
from pathlib import Path

inbox=Path.home()/'.config/lapis-face/voice-request.json'

def fetch(host,path,**values):
    with urllib.request.urlopen('https://'+host+'.open-meteo.com/v1/'+path+'?'+urllib.parse.urlencode(values),timeout=5) as r:
        return json.load(r)

def weather(city,region=''):
    if not city or len(city)>85: return 'Ask for a city name.'
    places=fetch('geocoding-api','search',name=city,count=10,language='en').get('results',[])
    if region:
        places=[p for p in places if region.casefold() in [p.get(k,'').casefold() for k in ('admin1','country','country_code')]]
    if not places:return 'No match. Ask for the city and full state or country.'
    p=places[0]; name=', '.join(filter(None,[p['name'],p.get('admin1'),p.get('country')]))
    data=fetch('api','forecast',latitude=p['latitude'],longitude=p['longitude'],timezone='auto',temperature_unit='fahrenheit',wind_speed_unit='mph',current='temperature_2m,apparent_temperature,weather_code,wind_speed_10m',daily='weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max',forecast_days=7)
    def condition(n):
        return {0:'clear',1:'mostly clear',2:'partly cloudy',3:'overcast',45:'fog',48:'icy fog',56:'freezing drizzle',57:'freezing drizzle',66:'freezing rain',67:'freezing rain',85:'snow showers',86:'snow showers'}.get(n,'drizzle' if n<60 else 'rain' if n<70 else 'snow' if n<80 else 'showers' if n<90 else 'thunderstorms')
    now=data['current'];now['conditions']=condition(now.pop('weather_code'));days=data['daily'];days['conditions']=list(map(condition,days.pop('weather_code')))
    return json.dumps(dict(source='Open-Meteo',location=name,units='F, mph, precipitation probability percent',current=now,forecast=days))

def device():
    b=subprocess.check_output(['busctl','get-property','ai.pamir.Lapis1','/ai/pamir/Lapis1/Battery','ai.pamir.Lapis1.Battery','Percentage','State'],text=True,timeout=2).splitlines()
    return f'Battery {b[0][2:]}%, {b[1][2:]}. Device time: {datetime.datetime.now().astimezone():%A %Y-%m-%d %H:%M %Z}.'

def pending():
    try:
        d=json.loads(inbox.read_text());return d['request'] if time.time()-d['created']<3600 else ''
    except FileNotFoundError:return ''

def queue_request(request):
    with draft_lock:return _queue(request)

def _queue(request):
    if not request or len(request)>1500:return 'Ask for a shorter request.'
    try:voice_tasks.add(request)
    except voice_tasks.Full:return 'Not saved. The task list is full. Complete or delete a task in Lapis Voice first.'
    return 'Saved locally, not executed. Open Tasks in Lapis Voice and tap Send for review. Approval in Lapis chat is required.'

def handle(call):
    out={'type':'client_tool_result','tool_call_id':call['tool_call_id'],'is_error':False}
    try:
        if call['tool_name']!='lapis_assistant':raise ValueError()
        p=call['parameters'];action=p['action'];value=p.get('value','').strip()
        if action=='weather':result=weather(value,p.get('region','').strip())
        elif action=='device':result=device()
        elif action=='handoff':result=queue_request(value)
        else:raise ValueError()
        out['result']=result
    except Exception:
        out.update(is_error=True,result='Tool unavailable. Do not guess or report success.')
    return out

tool={'type':'client','name':'lapis_assistant','description':'Live local Lapis tools: weather for a named city, device battery/time, or save a draft for review in Lapis chat only on explicit request. Never executes commands.','expects_response':True,'response_timeout_secs':18,'parameters':{'type':'object','required':['action'],'properties':{'action':{'type':'string','enum':['weather','device','handoff'],'description':'Select one action.'},'value':{'type':'string','description':'Weather: city name only. Handoff: user request verbatim, without secrets. Device: omit.'},'region':{'type':'string','description':'Optional full state or country for the city, e.g. California.'}}}}
