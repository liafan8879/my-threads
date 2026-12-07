#!/usr/bin/env python3
"""Threads publishing, account statistics, engagement summaries, and viral-post exports."""
import datetime
import json
import os
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _path
from metrics import STATE, _ssl
from paths import CONF as _CONF, cfg, path
API = 'https://graph.threads.net'
VERSION = 'v1.0'
CONF = str(_CONF)
SECRET_FILE = os.path.join(CONF, 'threads-app-secret')
APP_ID_FILE = os.path.join(CONF, 'threads-app-id')
ACCOUNT_NAME = re.compile('^[a-z0-9][a-z0-9_-]{0,30}$')

def token_file(account=None):
    if not account:
        return os.path.join(CONF, 'threads-token')
    if not ACCOUNT_NAME.match(account):
        raise SystemExit(f"Threads account name '{account}': use lowercase Latin letters, digits, - and _")
    return os.path.join(CONF, f'threads-token-{account}')

def use(account=None):
    global ACCOUNT, TOKEN_FILE, THREADS_STATE, THREADS_PREV, VIRAL_DIR
    ACCOUNT = account or None
    TOKEN_FILE = token_file(ACCOUNT)
    suffix = f'-{ACCOUNT}' if ACCOUNT else ''
    THREADS_STATE = os.path.join(STATE, f'threads{suffix}.json')
    THREADS_PREV = os.path.join(STATE, f'threads{suffix}.prev.json')
    VIRAL_DIR = path(f'threads_viral_{ACCOUNT}', f'threads/viral-{ACCOUNT}') if ACCOUNT else path('threads_viral', 'threads/viral')
POST_FIELDS = 'id,media_type,media_product_type,text,timestamp,permalink,shortcode,is_quote_post,reposted_post,quoted_post'
REPLY_FIELDS = 'id,text,timestamp,permalink,shortcode,replied_to,root_post'
OTHER_FIELDS = 'id,username,text,permalink,timestamp,media_type'
REPLY_FRESH_DAYS = 14
METRICS = ['views', 'likes', 'replies', 'reposts', 'quotes', 'shares']
PAUSE = 0.2
POST_FRESH_DAYS = 30
POST_RECHECK_DAYS = 7
WORKERS = 3
LIMIT = re.compile('limit reached|rate limit|too many (calls|requests)|^429:', re.I)
_limited = threading.Event()
VIRAL_TIERS = (10, 5)
use()
CONTINUATION_WINDOW_S = 15 * 60
NOTES_HEADING = '## Notes'

def _read(path, what):
    names = {'threads-token': 'THREADS_TOKEN', 'threads-app-secret': 'THREADS_APP_SECRET'}
    env_name = names.get(os.path.basename(path))
    if env_name:
        from paths import vault_env
        value = os.environ.get(env_name) or vault_env().get(env_name)
        if value:
            return value.strip()
    try:
        return open(path, encoding='utf-8').read().strip()
    except OSError:
        raise SystemExit(f'missing {what} in {path}; see docs/technical.md')

def _save_secret(path, value):
    os.makedirs(CONF, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 384)
    with os.fdopen(fd, 'w') as f:
        f.write(value + '\n')

def _get(path_or_url, params=None, token=None):
    url = path_or_url if path_or_url.startswith('http') else f'{API}/{VERSION}/{path_or_url}'
    if params or token:
        q = dict(params or {})
        if token:
            q['access_token'] = token
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(q)
    try:
        with urllib.request.urlopen(url, timeout=30, context=_ssl()) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'ignore')
        try:
            msg = json.loads(body)['error']['message']
        except (ValueError, KeyError, TypeError):
            msg = body[:300]
        raise RuntimeError(f'{e.code}: {msg}') from None

def _post(path, params, token):
    data = urllib.parse.urlencode({**params, 'access_token': token}).encode()
    req = urllib.request.Request(f'{API}/{VERSION}/{path}', data=data, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=60, context=_ssl()) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'ignore')
        try:
            msg = json.loads(body)['error']['message']
        except (ValueError, KeyError, TypeError):
            msg = body[:300]
        raise RuntimeError(f'{e.code}: {msg}') from None
PUBLISH_WAIT_S = {'TEXT': 3}
CAROUSEL_MAX = 20
VIDEO_EXT = ('.mp4', '.mov')
STATUS_POLL_S = {'IMAGE': (5, 10, 180), 'VIDEO': (30, 30, 600)}
VIDEO_ERRORS = {'UNKNOWN': 'Threads gives no reason; most often Meta could not download the file — check that its address opens from outside your network and that the host is reachable from Meta\'s servers', 'FAILED_DOWNLOADING_VIDEO': 'Threads could not download the video URL — check that its address is public and reachable from Meta\'s servers', 'FAILED_PROCESSING_VIDEO': 'Threads could not process the video (H264/HEVC, MP4/MOV, moov atom first)', 'FAILED_PROCESSING_AUDIO': 'Threads could not process the audio (AAC, up to 48 kHz, mono or stereo)', 'INVALID_DURATION': 'video duration must be over 0 and at most 5 minutes', 'INVALID_ASPEC_RATIO': 'video aspect ratio must be from 0.01:1 to 10:1', 'INVALID_FRAME_RATE': 'frame rate must be 23–60 fps', 'INVALID_BIT_RATE': 'video bitrate must be at most 100 Mbps', 'INVALID_AUDIO_CHANNELS': 'audio must be mono or stereo', 'INVALID_AUDIO_CHANNEL_LAYOUT': 'audio must be mono or stereo'}

class Unknown(Exception):
    pass

def is_video(url):
    return urllib.parse.urlsplit(url).path.lower().endswith(VIDEO_EXT)

def _item(url, token, **extra):
    kind = 'VIDEO' if is_video(url) else 'IMAGE'
    return (_post('me/threads', {'media_type': kind, 'video_url' if kind == 'VIDEO' else 'image_url': url, **extra}, token)['id'], kind)

def _ready(boxes, video, token):
    (first, every, cap) = STATUS_POLL_S['VIDEO' if video else 'IMAGE']
    (waiting, waited, pause) = (list(boxes), 0, first)
    while waiting:
        if waited >= cap:
            raise RuntimeError(f"Threads did not process the {('video' if video else 'image')} within {cap // 60} minutes (container {waiting[0]} is still IN_PROGRESS); retrying next run")
        time.sleep(pause)
        waited += pause
        pause = every
        for box in list(waiting):
            try:
                r = _get(box, {'fields': 'status,error_message'}, token)
            except (urllib.error.URLError, TimeoutError, OSError):
                continue
            (status, why) = (str(r.get('status') or ''), str(r.get('error_message') or ''))
            if status == 'FINISHED':
                waiting.remove(box)
            elif status in ('ERROR', 'EXPIRED'):
                raise RuntimeError(f'Threads rejected container {box}: {status}' + (f' {why} — {VIDEO_ERRORS[why]}' if why in VIDEO_ERRORS else f' {why}' if why else ''))
            elif status == 'PUBLISHED':
                raise Unknown(f'container {box} is already published although threads_publish was not called')

def _container(text, media, reply_to, token):
    params = {'text': text}
    if reply_to:
        params['reply_to_id'] = reply_to
    video = any((is_video(u) for u in media))
    if len(media) == 1:
        (box, kind) = _item(media[0], token, **params)
    elif media:
        kind = 'CAROUSEL'
        items = [_item(u, token, is_carousel_item='true')[0] for u in media]
        _ready(items, video, token)
        params.update({'media_type': kind, 'children': ','.join(items)})
        box = _post('me/threads', params, token)['id']
    else:
        kind = 'TEXT'
        box = _post('me/threads', {**params, 'media_type': kind}, token)['id']
    if kind == 'TEXT':
        time.sleep(PUBLISH_WAIT_S[kind])
    else:
        _ready([box], video, token)
    return (box, kind)

def publish(parts, image_url=None, done=(), on_part=None, account=None, media=None, gaps=None):
    token = _read(token_file(account), 'token' + (f' for account {account}' if account else ''))
    media = media or [[] for _ in parts]
    gaps = gaps or [(0, False) for _ in parts]
    (ids, fresh) = (list(done), False)
    for (i, text) in enumerate(parts):
        if i < len(ids):
            continue
        (delay, to_root) = gaps[i]
        if delay and fresh:
            time.sleep(delay)
        images = list(media[i]) or ([image_url] if image_url and i == 0 else [])
        reply_to = (ids[0] if to_root else ids[-1]) if ids else None
        (box, _) = _container(text, images, reply_to, token)
        ids.append(_post('me/threads_publish', {'creation_id': box}, token)['id'])
        fresh = True
        if on_part:
            on_part(ids[-1])
    try:
        url = _get(ids[0], {'fields': 'permalink'}, token).get('permalink') or ''
    except Exception:
        url = ''
    return (ids[0], url or f'threads:{ids[0]}')

def _metric_value(item):
    if 'total_value' in item:
        return item['total_value'].get('value')
    vals = item.get('values') or []
    return vals[0].get('value') if vals else None

def check():
    token = _read(TOKEN_FILE, 'token')
    me = _get('me', {'fields': 'id,username,name'}, token)
    print(f"account: @{me.get('username')} ({me.get('id')})")
    try:
        dbg = _get(f'{API}/debug_token', {'input_token': token}, token).get('data', {})
        exp = dbg.get('expires_at')
        if exp:
            print(f'token expires in {(exp - time.time()) / 86400:.0f} days')
    except RuntimeError:
        pass

SCOPES = ('threads_basic', 'threads_content_publish', 'threads_manage_insights', 'threads_read_replies',
          'threads_manage_replies')
AUTHORIZE_URL = 'https://threads.com/oauth/authorize'


def authorize():
    """Sign in through Meta's authorization window and save a long-lived token; secrets never pass through a chat."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit('threads authorize is interactive: run it in a terminal, without --json')
    fresh = []  # files saved from this run's answers; dropped again if Meta refuses them
    app_id = str(os.environ.get('THREADS_APP_ID') or cfg.get('threads_app_id') or '').strip()
    if not app_id and os.path.exists(APP_ID_FILE):
        app_id = open(APP_ID_FILE, encoding='utf-8').read().strip()
    if not app_id:
        print('Meta for Developers → your app → Use cases → Access the Threads API → Settings.')
        app_id = input('Threads app ID (digits, the field "Threads app ID"): ').strip()
        if not app_id.isdigit():
            raise SystemExit('the Threads app ID is digits only; run threads authorize again')
        _save_secret(APP_ID_FILE, app_id)
        fresh.append(APP_ID_FILE)
    redirect = str(cfg.get('threads_redirect_uri') or 'https://localhost/').strip()
    try:
        secret = _read(SECRET_FILE, 'app secret')
    except SystemExit:
        import getpass
        print('Next to "Threads app secret" click "Show" and copy it. Pasting shows nothing — that is expected.')
        secret = getpass.getpass('Threads app secret, then Enter: ').strip()
        if not secret:
            raise SystemExit('no app secret entered; run threads authorize again')
        _save_secret(SECRET_FILE, secret)
        fresh.append(SECRET_FILE)
    import secrets as _secrets
    state = _secrets.token_urlsafe(16)
    url = AUTHORIZE_URL + '?' + urllib.parse.urlencode({'client_id': app_id, 'redirect_uri': redirect,
                                                         'scope': ','.join(SCOPES), 'response_type': 'code',
                                                         'state': state})
    print('1. Open this address, sign in to the Threads account you are connecting and allow access:')
    print('   ' + url)
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass
    print(f'2. The browser then goes to {redirect} — the page may fail to load, that is expected.')
    answer = input('3. Copy the whole address from the browser\'s address bar and paste it here: ').strip()
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(answer).query)
    if query.get('error'):
        raise SystemExit(f"access was not granted: {query.get('error_description', query['error'])[0]}")
    if query.get('state', [''])[0] != state:
        raise SystemExit('the address does not belong to this sign-in (state differs); run threads authorize again')
    code = query.get('code', [''])[0].split('#')[0]
    if not code:
        raise SystemExit('no code in the address; copy it right after allowing access (the code lives one hour)')
    data = urllib.parse.urlencode({'client_id': app_id, 'client_secret': secret, 'code': code,
                                   'grant_type': 'authorization_code', 'redirect_uri': redirect}).encode()
    req = urllib.request.Request(f'{API}/oauth/access_token', data=data, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl()) as r:
            short = json.loads(r.read().decode('utf-8'))['access_token']
    except urllib.error.HTTPError as e:
        for f in fresh:
            os.remove(f)
        hint = '; the app ID or secret entered just now was forgotten, run threads authorize again' if fresh else ''
        raise RuntimeError(f"{e.code}: {e.read().decode('utf-8', 'ignore')[:300]}{hint}") from None
    r = _get(f'{API}/access_token', {'grant_type': 'th_exchange_token', 'client_secret': secret, 'access_token': short})
    _save_secret(TOKEN_FILE, r['access_token'])
    print(f"long-lived token saved to {TOKEN_FILE}; valid for {r.get('expires_in', 0) / 86400:.0f} days")
    check()


def exchange():
    short = _read(TOKEN_FILE, 'token')
    secret = _read(SECRET_FILE, 'app secret')
    r = _get(f'{API}/access_token', {'grant_type': 'th_exchange_token', 'client_secret': secret, 'access_token': short})
    _save_secret(TOKEN_FILE, r['access_token'])
    print(f"long-lived token saved; valid for {r.get('expires_in', 0) / 86400:.0f} days")

def refresh():
    r = _get(f'{API}/refresh_access_token', {'grant_type': 'th_refresh_token'}, _read(TOKEN_FILE, 'token'))
    _save_secret(TOKEN_FILE, r['access_token'])
    print(f"token extended for {r.get('expires_in', 0) / 86400:.0f} days")

def fetch():
    token = _read(TOKEN_FILE, 'token')
    me = _get('me', {'fields': 'id,username'}, token)
    (posts, page) = ([], _get('me/threads', {'fields': POST_FIELDS, 'limit': 100}, token))
    while True:
        posts += page.get('data', [])
        nxt = (page.get('paging') or {}).get('next')
        if not nxt or not page.get('data'):
            break
        page = _get(nxt)
    print(f"@{me['username']}: {len(posts)} posts; fetching statistics...", file=sys.stderr)
    _limited.clear()
    (errors, now) = ({}, time.time())
    prev = _load(THREADS_STATE)
    old = {p['id']: p for p in prev.get('posts', [])}
    prev_median = _median_views(prev.get('posts', []))
    try:
        prev_at = time.mktime(time.strptime(prev.get('fetched', ''), '%Y-%m-%d %H:%M'))
    except ValueError:
        prev_at = 0

    def stale(p):
        o = old.get(p['id']) or {}
        if not o.get('stats') or now - _ts(p) < POST_FRESH_DAYS * 86400:
            return True
        if prev_median and o['stats'].get('views', 0) >= min(VIRAL_TIERS) * prev_median:
            return True
        return now - o.get('stats_at', prev_at) >= POST_RECHECK_DAYS * 86400
    own = [p for p in posts if p.get('media_type') != 'REPOST_FACADE']
    ask = [p for p in own if stale(p)]
    got = _gather(ask, lambda p: _insights(p['id'], token), errors)
    for p in own:
        o = old.get(p['id']) or {}
        if p['id'] in got:
            (p['stats'], p['stats_at']) = (got[p['id']], int(now))
        elif o.get('stats'):
            (p['stats'], p['stats_at']) = (o['stats'], o.get('stats_at', int(prev_at)))
    print(f'  statistics: requested {len(ask)} of {len(own)}; reusing the previous fetch for the rest', file=sys.stderr)
    median = _median_views(posts)
    viral = [p for p in posts if median and (p.get('stats') or {}).get('views', 0) >= min(VIRAL_TIERS) * median]
    for p in viral:
        o = old.get(p['id']) or {}
        if 'continuation' in o and now - _ts(p) > CONTINUATION_WINDOW_S + 3600:
            p['continuation'] = o['continuation']
    need = [p for p in viral if 'continuation' not in p]
    cont = _gather(need, lambda p: fetch_continuation(p, me['username'], token), errors, ':continuation')
    for p in need:
        if p['id'] in cont:
            p['continuation'] = cont[p['id']]
    (replies, others) = fetch_engaged(posts, token, errors, prev)
    state = {'fetched': time.strftime('%Y-%m-%d %H:%M'), 'username': me['username'], 'errors': errors, 'posts': posts, 'replies': replies, 'others': others}
    os.makedirs(STATE, exist_ok=True)
    tmp = THREADS_STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    if os.path.exists(THREADS_STATE):
        os.replace(THREADS_STATE, THREADS_PREV)
    os.replace(tmp, THREADS_STATE)
    print(f'saved to {THREADS_STATE}; without statistics: {len(errors)}', file=sys.stderr)

def _load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def _gather(items, ask, errors, suffix=''):
    out = {}

    def one(item):
        if _limited.is_set():
            return
        try:
            out[item['id']] = ask(item)
        except RuntimeError as e:
            errors[item['id'] + suffix] = str(e)
            if LIMIT.search(str(e)):
                _limited.set()
                errors['limit'] = 'Meta returned a rate limit; remaining requests were skipped and previous data was kept'
        time.sleep(PAUSE)
    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(one, items))
    return out

def _pages(path, params, token):
    (out, page) = ([], _get(path, params, token))
    while True:
        out += page.get('data', [])
        nxt = (page.get('paging') or {}).get('next')
        if not nxt or not page.get('data'):
            return out
        page = _get(nxt)

def _insights(item_id, token):
    ins = _get(f'{item_id}/insights', {'metric': ','.join(METRICS)}, token)
    return {it['name']: _metric_value(it) for it in ins.get('data', [])}

def fetch_engaged(posts, token, errors, prev=None):
    prev = _load(THREADS_STATE) if prev is None else prev
    prev_stats = {r['id']: r.get('stats') for r in prev.get('replies', []) if r.get('stats')}
    others = dict(prev.get('others', {}))
    own = {p['id'] for p in posts}
    if _limited.is_set():
        return (prev.get('replies', []), others)
    fresh_from = time.time() - REPLY_FRESH_DAYS * 86400
    kept = {r['id']: r for r in prev.get('replies', [])}
    try:
        (got_all, page) = ([], _get('me/replies', {'fields': REPLY_FIELDS, 'limit': 100}, token))
        while True:
            got_all += page.get('data', [])
            nxt = (page.get('paging') or {}).get('next')
            if not nxt or not page.get('data') or (kept and _ts(page['data'][-1]) < fresh_from):
                break
            page = _get(nxt)
    except RuntimeError as e:
        errors['replies'] = str(e)
        if LIMIT.search(str(e)):
            _limited.set()
        return (prev.get('replies', []), others)
    seen = {r['id'] for r in got_all}
    if got_all and nxt and kept:
        oldest = _ts(got_all[-1])
        got_all += sorted((r for (i, r) in kept.items() if i not in seen and _ts(r) < oldest), key=_ts, reverse=True)
    replies = [r for r in got_all if (r.get('root_post') or {}).get('id') and r['root_post']['id'] not in own]
    ask = [r for r in replies if not (r['id'] in prev_stats and _ts(r) < fresh_from)]
    print(f'{len(replies)} replies under other accounts; requesting statistics for {len(ask)}...', file=sys.stderr)
    got = _gather(ask, lambda r: _insights(r['id'], token), errors)
    for r in replies:
        if r['id'] in got:
            r['stats'] = got[r['id']]
        elif r['id'] in prev_stats:
            r['stats'] = prev_stats[r['id']]
    ids = {r['root_post']['id'] for r in replies}
    ids |= {(p.get(k) or {}).get('id') for p in posts for k in ('reposted_post', 'quoted_post')}
    others.update(_gather([{'id': i} for i in sorted((x for x in ids if x and x not in others))], lambda o: _get(o['id'], {'fields': OTHER_FIELDS}, token), errors, ':other'))
    return (replies, others)

def _other_line(o, width=70):
    if not o:
        return '(post unavailable)'
    return f"@{o.get('username', '?')}: " + ' '.join((o.get('text') or '').split())[:width]

def _median_views(posts):
    views = [p['stats']['views'] for p in posts if (p.get('stats') or {}).get('views') is not None]
    return statistics.median(views) if views else 0

def _ts(p):
    return datetime.datetime.strptime(p['timestamp'][:19], '%Y-%m-%dT%H:%M:%S').timestamp()

def fetch_continuation(post, username, token):
    (own, page) = ([], _get(f"{post['id']}/conversation", {'fields': 'id,text,username,timestamp,replied_to', 'limit': 100}, token))
    while True:
        own += [r for r in page.get('data', []) if r.get('username') == username]
        nxt = (page.get('paging') or {}).get('next')
        if not nxt or not page.get('data'):
            break
        page = _get(nxt)
    (start, chain, current) = (_ts(post), [], post['id'])
    while True:
        nexts = [r for r in own if (r.get('replied_to') or {}).get('id') == current and _ts(r) - start <= CONTINUATION_WINDOW_S]
        if not nexts:
            return chain
        r = min(nexts, key=_ts)
        chain.append(r.get('text') or '')
        current = r['id']

def _load_state():
    if not os.path.exists(THREADS_STATE):
        raise SystemExit('no data; run autoposter threads fetch')
    return json.load(open(THREADS_STATE, encoding='utf-8'))

def _front_value(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v).lower() if isinstance(v, bool) else str(v)

def _existing_notes():
    out = {}
    for f in VIRAL_DIR.glob('*.md'):
        m = re.search('^id: \\"?(\\d+)\\"?$', f.read_text(encoding='utf-8'), re.M)
        if m:
            out[m.group(1)] = f
    return out

def export_viral():
    st = _load_state()
    own = [p for p in st['posts'] if (p.get('stats') or {}).get('views') is not None]
    median = _median_views(own)
    others = st.get('others', {})
    replies = [dict(r, kind='reply') for r in st.get('replies', []) if (r.get('stats') or {}).get('views') is not None]
    viral = sorted((p for p in own + replies if p['stats']['views'] >= min(VIRAL_TIERS) * median), key=lambda p: -p['stats']['views'])
    VIRAL_DIR.mkdir(parents=True, exist_ok=True)
    existing = _existing_notes()
    (rows, fresh) = ([], [])
    for p in viral:
        s = p['stats']
        ratio = s['views'] / median
        tier = max((t for t in VIRAL_TIERS if ratio >= t))
        text = (p.get('text') or '').strip()
        parent = others.get((p.get('root_post') or p.get('quoted_post') or p.get('reposted_post') or {}).get('id'))
        front = {'id': p['id'], 'date': p['timestamp'][:10], 'url': p['permalink'], 'media': p.get('media_type', 'REPLY') if p.get('kind') != 'reply' else 'REPLY', 'tier': f'x{tier}', **{f'x{t}': ratio >= t for t in VIRAL_TIERS}, 'ratio': round(ratio, 1), 'median_at_export': round(median), **{k: s.get(k) or 0 for k in METRICS}, 'length': len(text), 'fetched': st['fetched']}
        if parent:
            front.update({'on': 'reply' if p.get('kind') == 'reply' else 'quote', 'parent_author': parent.get('username', ''), 'parent_url': parent.get('permalink', '')})
        body = [text]
        if parent:
            body += ['', '## ' + ('Reply to a post' if p.get('kind') == 'reply' else 'Quote'), '', f"@{parent.get('username', '?')} · {parent.get('permalink', '')}", '', *(parent.get('text') or '').strip().split('\n')]
        if p.get('continuation'):
            body += ['', '## Continuation', '', *'\n\n'.join(p['continuation']).split('\n')]
        path = existing.get(p['id']) or VIRAL_DIR / f"{p['timestamp'][:10]}-{p.get('shortcode') or p['id']}.md"
        if p['id'] not in existing:
            fresh.append(path)
        notes = ''
        if path.exists():
            old = path.read_text(encoding='utf-8')
            i = old.find(NOTES_HEADING)
            notes = old[i:].rstrip() if i >= 0 else ''
        note = '---\n' + '\n'.join((f'{k}: {_front_value(v)}' for (k, v) in front.items())) + '\n---\n\n' + '\n'.join(body).rstrip() + '\n\n' + (notes or NOTES_HEADING) + '\n'
        path.write_text(note, encoding='utf-8', newline='\n')
        rows.append((p, s, ratio, tier, path))
    first_line = lambda p: ' '.join((p.get('text') or '').split('\n')[0].split())[:60]
    lines = ['# Viral Threads posts', '', f"@{st['username']} · fetched {st['fetched']} · median views {median:.0f} across {len(own)} posts. Thresholds: ×{VIRAL_TIERS[1]} (from {VIRAL_TIERS[1] * median:.0f}) and ×{VIRAL_TIERS[0]} (from {VIRAL_TIERS[0] * median:.0f}). Patterns: [[insights]].", '', 'Rebuild: `autoposter threads{acc} fetch && autoposter threads{acc} viral`. '.format(acc=f' --account {ACCOUNT}' if ACCOUNT else '') + 'Post notes are matched by `id`; file names may change and the Notes section is preserved.', '']
    for t in VIRAL_TIERS:
        tier_rows = [r for r in rows if r[3] == t]
        lines += [f'## ×{t}' + (' and above' if t == max(VIRAL_TIERS) else f' — ×{min((x for x in VIRAL_TIERS if x > t))}'), '', '| date | views | × | ♥ | ↩ | ⟳ | ↗ | post |', '|---|---|---|---|---|---|---|---|']
        lines += [f"| {p['timestamp'][:10]} | {s['views']} | {ratio:.0f} | {s.get('likes') or 0} | {s.get('replies') or 0} | {s.get('reposts') or 0} | {s.get('shares') or 0} | [[{path.stem}\\|{('↳ ' if p.get('kind') == 'reply' else '')}{first_line(p).replace('|', '/')}]] |" for (p, s, ratio, _, path) in tier_rows]
        lines.append('')
    lines.append('♥ likes · ↩ replies · ⟳ reposts · ↗ shares · ↳ your reply under another account (source post is in the note)')
    (VIRAL_DIR / 'README.md').write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'{len(rows)} posts -> {VIRAL_DIR} (×{VIRAL_TIERS[0]}: {sum((r[3] == VIRAL_TIERS[0] for r in rows))})')
    for path in fresh:
        print(f'  new note; rename it by meaning: {path.name}')

def summary(top=20):
    st = _load_state()
    own = [p for p in st['posts'] if p.get('stats') and p['stats'].get('views') is not None]
    if not own:
        raise SystemExit('no post has view statistics; see errors in ' + THREADS_STATE)
    views = [p['stats']['views'] for p in own]
    med = statistics.median(views) or 1
    days = sorted((p['timestamp'][:10] for p in own))
    print(f"@{st['username']} · fetched {st['fetched']} · {len(own)} posts with statistics ({days[0]} — {days[-1]}) · median views {med:.0f} · errors {len(st['errors'])}")
    changes(own, med)
    print(f'\ntop {top} by views (× is the ratio to the median):')
    for p in sorted(own, key=lambda p: -p['stats']['views'])[:top]:
        s = p['stats']
        text = ' '.join((p.get('text') or '').split())[:70]
        print(f"  {p['timestamp'][:10]}  {s['views']:>7} ×{s['views'] / med:<5.1f} ♥{s.get('likes') or 0:<4} ↩{s.get('replies') or 0:<3} ⟳{s.get('reposts') or 0:<3} ❝{s.get('quotes') or 0:<3} {text}")

def changes(own, med, top=5):
    if not os.path.exists(THREADS_PREV):
        return
    prev = json.load(open(THREADS_PREV, encoding='utf-8'))
    was = {p['id']: (p.get('stats') or {}).get('views') or 0 for p in prev['posts']}
    old_views = [v for v in was.values() if v]
    new = sorted((p for p in own if p['id'] not in was), key=lambda p: p['timestamp'])
    grown = sorted(((p['stats']['views'] - was[p['id']], p) for p in own if p['id'] in was), key=lambda x: -x[0])
    total = sum((p['stats']['views'] for p in own)) - sum(was.values())
    line = lambda p: ' '.join((p.get('text') or '').split())[:60]
    print(f"\nsince the previous fetch ({prev['fetched']}): {len(new)} new posts, views +{total}, median {(statistics.median(old_views) if old_views else 0):.0f} -> {med:.0f}")
    for p in new:
        print(f"  new    {p['timestamp'][:10]} {p['stats']['views']:>7} ×{p['stats']['views'] / med:<5.1f} {line(p)}")
    for (d, p) in [g for g in grown if g[0] > 0][:top]:
        print(f"  +{d:<6} {p['timestamp'][:10]} {was[p['id']]} → {p['stats']['views']}  {line(p)}")
    if 'replies' not in prev:
        return
    st = _load_state()
    others = st.get('others', {})
    was_r = {r['id']: (r.get('stats') or {}).get('views') or 0 for r in prev['replies']}
    reps = [r for r in st.get('replies', []) if (r.get('stats') or {}).get('views') is not None]
    new_r = sorted((r for r in reps if r['id'] not in was_r), key=lambda r: r['timestamp'])
    grown_r = sorted(((r['stats']['views'] - was_r[r['id']], r) for r in reps if r['id'] in was_r), key=lambda x: -x[0])
    prev_ids = {p['id'] for p in prev['posts']}
    shared = [p for p in st['posts'] if p['id'] not in prev_ids and (p.get('reposted_post') or p.get('quoted_post'))]
    if new_r or shared or any((d > 0 for (d, _) in grown_r)):
        print(f'\nother accounts: {len(new_r)} new replies, {len(shared)} reposts and quotes')
    for r in new_r:
        print(f"  reply  {r['timestamp'][:10]} {r['stats']['views']:>7} ×{r['stats']['views'] / med:<5.1f} {line(r)[:40]}  ↳ {_other_line(others.get(r['root_post']['id']), 40)}")
    for (d, r) in [g for g in grown_r if g[0] > 0][:top]:
        print(f"  +{d:<6} reply {r['timestamp'][:10]} {was_r[r['id']]} -> {r['stats']['views']}  {line(r)[:40]}  ↳ {_other_line(others.get(r['root_post']['id']), 40)}")
    for p in shared:
        k = 'reposted_post' if p.get('reposted_post') else 'quoted_post'
        print(f"  {('repost' if k == 'reposted_post' else 'quote')} {p['timestamp'][:10]}  {_other_line(others.get(p[k]['id']))}")

def engaged(top=15):
    st = _load_state()
    if 'replies' not in st:
        raise SystemExit('the fetch has no engagement data; run autoposter threads fetch')
    others = st.get('others', {})
    med = _median_views([p for p in st['posts'] if p.get('stats')]) or 1
    reps = [r for r in st['replies'] if (r.get('stats') or {}).get('views') is not None]
    rmed = _median_views(reps)
    print(f"{len(st['replies'])} replies under {len({r['root_post']['id'] for r in st['replies']})} posts · median reply views {rmed:.0f}, post views {med:.0f} · × is relative to post median")
    print(f'\ntop {top} replies by views:')
    for r in sorted(reps, key=lambda r: -r['stats']['views'])[:top]:
        s = r['stats']
        print(f"  {r['timestamp'][:10]} {s['views']:>6} ×{s['views'] / med:<4.1f} ♥{s.get('likes') or 0:<3} ↩{s.get('replies') or 0:<3} {' '.join((r.get('text') or '').split())[:50]}\n             ↳ {_other_line(others.get(r['root_post']['id']))}")
    by_author = {}
    for r in st['replies']:
        a = (others.get(r['root_post']['id']) or {}).get('username', '?')
        by_author[a] = by_author.get(a, 0) + 1
    print('\nmost frequent reply targets: ' + ' · '.join((f'@{a} {n}' for (a, n) in sorted(by_author.items(), key=lambda x: -x[1])[:10])))
    for (k, name) in (('reposted_post', 'reposts'), ('quoted_post', 'quotes')):
        items = [p for p in st['posts'] if p.get(k)]
        if items:
            print(f'\n{name}:')
            for p in items:
                extra = f" · your quote {p['stats']['views']} views" if k == 'quoted_post' and p.get('stats') else ''
                print(f"  {p['timestamp'][:10]}  {_other_line(others.get(p[k]['id']))}{extra}")

def split_account(argv):
    (rest, account, i) = ([], None, 0)
    while i < len(argv):
        a = argv[i]
        if a == '--account':
            if i + 1 >= len(argv):
                raise SystemExit('--account requires an account name')
            (account, i) = (argv[i + 1], i + 2)
            continue
        if a.startswith('--account='):
            account = a.split('=', 1)[1]
        else:
            rest.append(a)
        i += 1
    return (account, rest)

def main(argv=None):
    (account, args) = split_account(list(sys.argv[1:] if argv is None else argv))
    use(account)
    cmd = (args or ['summary'])[0]
    commands = {'authorize': authorize, 'check': check, 'fetch': fetch, 'exchange': exchange, 'refresh': refresh, 'summary': summary, 'viral': export_viral, 'engaged': engaged}
    if cmd not in commands:
        raise SystemExit(__doc__)
    try:
        commands[cmd]()
    except RuntimeError as e:
        raise SystemExit(f'Threads API: {e}')
if __name__ == '__main__':
    main()
