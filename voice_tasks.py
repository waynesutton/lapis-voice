"""Saved task requests. Kept privately on this device until the user removes them."""
import json, secrets, threading, time
import voice_code as store

FILE=store.DATA/'voice-tasks.json'
LIMIT=60000  # Stay below the private-file read limit.
lock=threading.RLock()

class Full(Exception):pass

def items():return store.load(FILE,[])

def _save(rows):store.save(FILE,rows)

def add(text):
    with lock:
        rows=[dict(id=secrets.token_hex(12),created=int(time.time()),request=text,sent='',done=False)]+items()
        while len(rows)>50 or len(json.dumps(rows,ensure_ascii=False).encode())>LIMIT:
            old=[r for r in rows if r['done']]
            if not old:raise Full('Your task list is full. Complete or delete a task first.')
            rows.remove(old[-1])  # Newest first, so this is the oldest finished task.
        _save(rows);return rows[0]

def get(ident):return next((r for r in items() if r['id']==ident),None)

def update(ident,**changes):
    with lock:
        rows=items()
        for row in rows:
            if row['id']==ident:row.update(changes);_save(rows);return row

def remove(ident):
    with lock:_save([r for r in items() if r['id']!=ident])

def clear_done():
    with lock:_save([r for r in items() if not r['done']])

def reviewable(review):
    """Text of a recently sent, unfinished task, for the chat that received its review ID."""
    for r in items():
        if review and r.get('review')==review and not r['done'] and 0<=time.time()-r.get('sent_at',0)<3600:return r['request']
    return ''
