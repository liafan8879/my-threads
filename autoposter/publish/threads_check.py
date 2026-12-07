#!/usr/bin/env python3
"""Offline checks for Threads caching, pagination, limits, and partial failures."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
HERE = Path(__file__).resolve().parent
V = Path(tempfile.mkdtemp(prefix='autoposter-threads-check-'))
(V / 'autoposter.yaml').write_text('', encoding='utf-8', newline='\n')
(V / 'conf').mkdir()
(V / 'conf' / 'threads-token').write_text('SECRET-threads\n', encoding='utf-8', newline='\n')
os.environ['AUTOPOSTER_ROOT'] = str(V)
os.environ['AUTOPOSTER_CONF'] = str(V / 'conf')
sys.path.insert(0, str(HERE.parent))
import _path
import threads as T
(FAILS, COUNT) = ([], [0])
T.PAUSE = 0
NOW = time.time()
DAY = 86400

def iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%S+0000', time.gmtime(t))
POSTS = [{'id': 'p1', 'timestamp': iso(NOW - 2 * DAY), 'text': 'Recent post'}, {'id': 'p2', 'timestamp': iso(NOW - 180 * DAY), 'text': 'Old popular post'}] + [{'id': f'p{i}', 'timestamp': iso(NOW - 100 * DAY), 'text': f'Older post {i}'} for i in range(3, 8)]
VIEWS = {'p1': 120, 'p2': 50000, 'p3': 100, 'p4': 110, 'p5': 90, 'p6': 100, 'p7': 105, 'r1': 40, 'r2': 30, 'r3': 35}
REPLIES = [{'id': 'r1', 'timestamp': iso(NOW - 1 * DAY), 'root_post': {'id': 'x1'}, 'text': 'Recent reply'}, {'id': 'r3', 'timestamp': iso(NOW - 30 * DAY), 'root_post': {'id': 'x3'}, 'text': 'Older reply'}, {'id': 'r2', 'timestamp': iso(NOW - 60 * DAY), 'root_post': {'id': 'x2'}, 'text': 'Oldest reply'}]
(CALLS, LOCK, BREAK) = ([], threading.Lock(), {})

def fake_get(path, params=None, token=None):
    with LOCK:
        CALLS.append(path)
    if path in BREAK:
        raise RuntimeError(BREAK[path])
    if path == 'me':
        return {'id': '1', 'username': 'ya'}
    if path == 'me/threads':
        return {'data': [dict(p) for p in POSTS]}
    if path == 'me/replies':
        return {'data': [dict(r) for r in REPLIES[:2]], 'paging': {'next': 'replies-page2'}}
    if path == 'replies-page2':
        return {'data': [dict(REPLIES[2])]}
    if path.endswith('/insights'):
        if '*' in BREAK:
            raise RuntimeError(BREAK['*'])
        i = path.split('/')[0]
        return {'data': [{'name': 'views', 'values': [{'value': VIEWS[i]}]}, {'name': 'likes', 'values': [{'value': 1}]}]}
    if path.endswith('/conversation'):
        return {'data': [{'id': 'c1', 'username': 'ya', 'text': 'Continuation', 'timestamp': POSTS[1]['timestamp'], 'replied_to': {'id': 'p2'}}]}
    return {'id': path, 'username': 'author', 'text': 'Root post'}
T._get = fake_get

def ok(cond, what):
    COUNT[0] += 1
    print(('  ✓ ' if cond else '  ✗ ') + what)
    if not cond:
        FAILS.append(what)

def run():
    CALLS.clear()
    with contextlib.redirect_stderr(io.StringIO()):
        T.fetch()
    return json.load(open(T.THREADS_STATE, encoding='utf-8'))

def asked(kind):
    return sorted((c.split('/')[0] for c in CALLS if c.endswith('/' + kind)))
st = run()
ok(asked('insights') == ['p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'r1', 'r2', 'r3'], 'first fetch requests every insight')
ok('replies-page2' in CALLS, 'reply pagination follows the next page')
legacy = json.load(open(T.THREADS_STATE, encoding='utf-8'))
legacy['fetched'] = time.strftime('%Y-%m-%d %H:%M', time.localtime(NOW - 3600))
for p in legacy['posts']:
    p.pop('stats_at', None)
json.dump(legacy, open(T.THREADS_STATE, 'w', encoding='utf-8', newline='\n'))
run()
ok(asked('insights') == ['p1', 'p2', 'r1'], 'legacy cache refreshes only current and important records')
ok(all((p.get('stats_at') for p in st['posts'])) and st['posts'][1].get('continuation') == ['Continuation'], 'fetch stores timestamps and continuation text')
st = run()
ok(asked('insights') == ['p1', 'p2', 'r1'], 'fresh cache limits insight requests')
ok(all(((p.get('stats') or {}).get('views') == VIEWS[p['id']] for p in st['posts'])) and st['replies'][2]['stats']['views'] == 30, 'cached metrics remain complete')
ok(not asked('conversation'), 'fresh conversations are reused')
ok('replies-page2' not in CALLS and [r['id'] for r in st['replies']] == ['r1', 'r3', 'r2'], 'fresh reply pages are reused in stable order')
prev = json.load(open(T.THREADS_STATE, encoding='utf-8'))
for p in prev['posts']:
    if p['id'] == 'p3':
        p['stats_at'] = int(NOW - 8 * DAY)
json.dump(prev, open(T.THREADS_STATE, 'w', encoding='utf-8', newline='\n'))
run()
ok('p3' in asked('insights') and 'p4' not in asked('insights'), 'stale metric timestamps refresh selectively')
BREAK['*'] = '400: Application request limit reached'
st = run()
n = len([c for c in CALLS if c.endswith('/insights')])
ok(n <= T.WORKERS, f'rate-limit fan-out stops within one worker batch ({n})')
ok('me/replies' not in CALLS and 'limit' in st['errors'], 'rate limit stops optional requests and is recorded')
ok(all(((p.get('stats') or {}).get('views') == VIEWS[p['id']] for p in st['posts'])) and len(st['replies']) == 3, 'rate-limit fallback preserves cached data')
BREAK.clear()
BREAK['p1/insights'] = 'temporary failure'
st = run()
ok(st['posts'][0]['stats']['views'] == 120 and 'p1' in st['errors'] and ('r1' in asked('insights')), 'one failed insight preserves cache without stopping others')
BREAK.clear()
T.STATUS_POLL_S = {'IMAGE': (0, 0, 1), 'VIDEO': (0, 0, 1)}
T._get = lambda path, params=None, token=None: {'status': 'ERROR', 'error_message': 'UNKNOWN'}
try:
    T._ready(['box1'], True, 'token')
    why = ''
except RuntimeError as e:
    why = str(e)
ok('ERROR UNKNOWN' in why and 'could not download' in why and 'Meta' in why, 'a reasonless rejection says Meta could not download the media')
T._get = fake_get
print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else str(COUNT[0]) + ' checks passed'}")
sys.exit(1 if FAILS else 0)
