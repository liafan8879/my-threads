#!/usr/bin/env python3
"""Approval-first publishing queue for Threads, VK, Telegram, and Instagram.

A post is sent only when its scheduled time has arrived, it is explicitly approved,
and the storage-wide post_send switch is enabled. Unknown outcomes are never retried blindly."""
import datetime
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _path
import networks
import social
from paths import CONFIG, STATE, VAULT, _parse, cfg, path
POSTS = path('posts', 'posts')
DONE = POSTS / 'published'
JOURNAL = STATE / 'posts.json'
LATE_H = float(cfg.get('post_late_hours', 12))
SEND = str(cfg.get('post_send', '')).strip().lower() in ('yes', 'true', '\u0434\u0430')
APPROVAL_MODE = str(cfg.get('approval_mode', 'explicit')).strip().lower()
ALLOW_UNAPPROVED = str(cfg.get('allow_unapproved', 'no')).strip().lower() in ('yes', 'true')
ALLOW_HIGH_FREQUENCY = str(cfg.get('allow_high_frequency', 'no')).strip().lower() in ('yes', 'true')
MIN_INTERVAL_MINUTES = int(cfg.get('minimum_post_interval_minutes', 30) or 30)
ALLOW_LINK_EVERY_POST = str(cfg.get('allow_link_every_post', 'no')).strip().lower() in ('yes', 'true')
NETS = networks.enabled()
LIMITS = {'threads': 500, 'vk': 15000, 'telegram': 4096, 'instagram': 2200}
TG_CAPTION = 1024
URL_ONLY = ('threads', 'instagram')
MEDIA_DIR = path('post_media_dir') if cfg.get('post_media_dir') else None
MEDIA_URL = str(cfg.get('post_media_url', '')).strip().rstrip('/')
_deny = cfg.get('post_media_deny') or []
MEDIA_DENY = {str(x).strip().lower() for x in (_deny if isinstance(_deny, list) else [_deny]) if str(x).strip()}
IMAGE_EXT = ('.jpg', '.jpeg', '.png')
MEDIA_MAX = {'image': 8 << 20, 'video': 1 << 30}
EMBED = re.compile('!\\[\\[([^\\]|#]+)(?:[|#][^\\]]*)?\\]\\]|!\\[[^\\]]*\\]\\(<?([^)>\\s]+)>?\\)')
SEP = re.compile('^[ \\t]*---[ \\t]*((?:comment|\\u043a\\u043e\\u043c\\u043c\\u0435\\u043d\\u0442\\u0430\\u0440\\u0438\\u0439)?[ \\t]*(?:(?:after|\\u0447\\u0435\\u0440\\u0435\\u0437)[ \\t]+\\d+[ \\t]*(?:min|sec|\\u043c\\u0438\\u043d|\\u0441\\u0435\\u043a)[\\u0430-\\u044f\\u0451]*)?)[ \\t]*$', re.M | re.I)
GAP_MAX_S = 15 * 60

def _gap(tail):
    """Return the delay in seconds and whether the part replies to the root post."""
    m = re.search('(?:after|\\u0447\\u0435\\u0440\\u0435\\u0437)\\s+(\\d+)\\s*(min|sec|\\u043c\\u0438\\u043d|\\u0441\\u0435\\u043a)', tail, re.I)
    delay = int(m.group(1)) * (60 if m and m.group(2).lower() in ('min', '\u043c\u0438\u043d') else 1) if m else 0
    return (delay, bool(re.match('(?:comment|\\u043a\\u043e\\u043c\\u043c\\u0435\\u043d\\u0442\\u0430\\u0440\\u0438\\u0439)', tail, re.I)))

def _media_url(ref, f):
    """Resolve an embed to a public media URL and an optional problem."""
    if ref.startswith('http'):
        return (ref, None)
    ref = urllib.parse.unquote(ref).strip()
    local = next((p for p in (VAULT / ref, f.parent / ref) if p.is_file()), None)
    if not local and MEDIA_DIR and MEDIA_DIR.is_dir():
        found = sorted(MEDIA_DIR.rglob(os.path.basename(ref)))
        if len(found) > 1:
            return (None, f"'{ref}' exists in several folders; specify the path: ![[{found[0].relative_to(VAULT).as_posix()}]]")
        local = found[0] if found else None
    if not local:
        return (None, f'file not found: {ref}')
    ext = local.suffix.lower()
    if ext not in IMAGE_EXT + _threads().VIDEO_EXT:
        return (None, f'{local.name}: Threads accepts JPEG/PNG images and MP4/MOV videos')
    what = 'video' if ext in _threads().VIDEO_EXT else 'image'
    if local.stat().st_size > MEDIA_MAX[what]:
        return (None, f'{local.name}: {local.stat().st_size / (1 << 20):.0f} MB; Threads accepts ' + ('videos up to 1 GB' if what == 'video' else 'images up to 8 MB'))
    if not (MEDIA_DIR and MEDIA_URL):
        return (None, f'{local.name}: Threads needs a public URL; set post_media_dir and post_media_url in {CONFIG.name}')
    try:
        rel = local.resolve().relative_to(MEDIA_DIR)
    except ValueError:
        return (None, f'{local.name} is outside {MEDIA_DIR.relative_to(VAULT).as_posix()} and has no public URL')
    return (MEDIA_URL + '/' + urllib.parse.quote(rel.as_posix()), None)

def _split(body, f):
    """Split a post into text, media, delays, reply targets, and problems."""
    bits = SEP.split(body)
    (texts, media, gaps, problems) = ([], [], [], [])
    for (tail, chunk) in zip([''] + bits[1::2], bits[0::2]):
        urls = []
        for m in EMBED.finditer(chunk):
            (url, problem) = _media_url(m.group(1) or m.group(2), f)
            name = os.path.splitext(os.path.basename(urllib.parse.unquote((m.group(1) or m.group(2)).split('?')[0])))[0]
            if name.lower() in MEDIA_DENY:
                problems.append(f'{name}: blocked by post_media_deny')
            elif problem:
                problems.append(problem)
            else:
                urls.append(url)
        text = re.sub('\\n{3,}', '\n\n', re.sub('[ \\t]*' + EMBED.pattern + '[ \\t]*', '', chunk)).strip()
        if not text and (not urls):
            continue
        texts.append(text)
        media.append(urls)
        gaps.append(_gap(tail))
    return (texts, media, gaps, problems)

def now():
    return datetime.datetime.now()

def _threads():
    import threads
    return threads

def net_ready(net, account=None):
    if net == 'threads':
        return os.path.exists(_threads().token_file(account))
    return social.configured(net, publish=True)

def _net_name(n, net):
    """Return a human-facing network name, including a named Threads account."""
    return social.TITLES[net] + (f" (account {n['account']})" if net == 'threads' and n.get('account') else '')

def journal():
    try:
        return json.loads(JOURNAL.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}

def save_journal(j):
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    tmp = JOURNAL.with_suffix('.tmp')
    tmp.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    tmp.replace(JOURNAL)

def read(f, validate_keys=True):
    """Parse a post note into schedule, networks, parts, media, outcomes, and problems."""
    text = f.read_text(encoding='utf-8')
    m = re.match('---\\n(.*?)\\n---\\n?(.*)', text, re.S)
    front = _parse(m.group(1)) if m else {}
    body = (m.group(2) if m else text).strip()
    (parts, media, gaps, media_problems) = _split(body, f)
    n = {'file': f, 'key': f.relative_to(VAULT).as_posix(), 'front': front, 'when': None, 'problems': [], 'image': None, 'parts': parts, 'media': media, 'gaps': gaps, 'nets': front.get('networks') if isinstance(front.get('networks'), list) else [x for x in [front.get('networks')] if x], 'out': {k[len('published_'):]: v for (k, v) in front.items() if k.startswith('published_')}, 'account': str(front.get('account') or '').strip() or None}
    raw = str(front.get('publish', '')).strip()
    if not raw:
        return n
    approved = str(front.get('approved', '')).strip().lower() in ('yes', 'true')
    if APPROVAL_MODE == 'explicit' and (not approved) and (not ALLOW_UNAPPROVED):
        n['problems'].append('not approved: the owner must set approved: yes')
    if n['account']:
        if not _threads().ACCOUNT_NAME.match(n['account']):
            n['problems'].append(f"account: '{n['account']}' — use lowercase Latin letters, digits, - and _")
        other = [net for net in n['nets'] if net != 'threads']
        if other:
            n['problems'].append(f"account applies only to Threads, but the note also has {', '.join(other)}; use a separate note for another account")
    for fmt in ('%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%d.%m.%Y %H:%M'):
        try:
            n['when'] = datetime.datetime.strptime(raw, fmt)
            break
        except ValueError:
            pass
    if not n['when']:
        n['problems'].append(f"publish: '{raw}' is not a date and time; use 2026-10-12 10:00")
    if not n['nets']:
        n['problems'].append('networks is missing: nowhere to publish')
    if not n['parts']:
        n['problems'].append('the post has no text')
    n['problems'] += media_problems
    if any(media) or any((g != (0, False) for g in gaps[1:])):
        other = [net for net in n['nets'] if net != 'threads']
        if any(media) and other:
            n['problems'].append(f"inline images and video are only for Threads, but this note also has {', '.join(other)}; use a separate note with image:")
        many = [i + 1 for (i, m) in enumerate(media) if len(m) > _threads().CAROUSEL_MAX]
        if many:
            n['problems'].append(f"part {', '.join(map(str, many))}: more than {_threads().CAROUSEL_MAX} media items; split it with a --- line")
        if media and media[0] and front.get('image'):
            n['problems'].append('there is an image both in image: and the first part; keep one')
        slow = [i + 1 for (i, g) in enumerate(gaps) if g[0] > GAP_MAX_S]
        if slow:
            n['problems'].append(f"part {', '.join(map(str, slow))}: delay is over {GAP_MAX_S // 60} minutes")
    img = str(front.get('image', '')).strip()
    n['image'] = img if img.startswith('http') else None
    if img and (not n['image']):
        local = next((p for p in (VAULT / img, f.parent / img) if p.is_file()), None)
        if local:
            n['image'] = str(local)
        else:
            n['problems'].append(f'image not found: {img}')
    whole = '\n\n'.join(n['parts'])
    for net in n['nets']:
        if networks.hidden(net):
            n['problems'].append(networks.not_in_release(net))
            continue
        if net not in NETS:
            n['problems'].append(f"unknown network '{net}'; choose from {', '.join(NETS)}")
            continue
        if net in n['out']:
            continue
        bad_name = net == 'threads' and n['account'] and (not _threads().ACCOUNT_NAME.match(n['account']))
        if validate_keys and (not bad_name) and (not net_ready(net, n['account'] if net == 'threads' else None)):
            if net == 'threads':
                suffix = f"-{n['account']}" if n['account'] else ''
                account_arg = f" --account {n['account']}" if n['account'] else ''
                n['problems'].append(f'Threads is not configured: missing threads-token{suffix}; run autoposter threads{account_arg} check')
            else:
                n['problems'].append(f'{social.TITLES[net]} is not configured: a key or public account setting is missing; run autoposter social --help')
        if net == 'threads':
            long = [i + 1 for (i, p) in enumerate(n['parts']) if len(p) > LIMITS[net]]
            if long:
                n['problems'].append(f"Threads: part {', '.join(map(str, long))} is over {LIMITS[net]} characters; split it with a --- line")
        else:
            limit = TG_CAPTION if net == 'telegram' and n['image'] else LIMITS[net]
            if len(whole) > limit:
                n['problems'].append(f'{social.TITLES[net]}: {len(whole)} characters; the limit is {limit}' + (' (image caption)' if limit == TG_CAPTION else ''))
        if net in URL_ONLY and n['image'] and (not n['image'].startswith('http')):
            n['problems'].append(f'{_net_name(n, net)} accepts an image only at a public URL (image: https://…)')
        if net == 'instagram' and (not n['image']):
            n['problems'].append('Instagram: a post requires an image')
    return n

def notes(validate_keys=True):
    if not POSTS.is_dir():
        return []
    return [read(f, validate_keys=validate_keys) for f in sorted(POSTS.glob('*.md')) if not f.name.startswith('_')]

def _title(n, width=50):
    return f"{n['file'].stem} — " + ' '.join((n['parts'] or [''])[0].split())[:width]

def _state(n, j):
    """Map each network to its URL, unknown outcome, or pending state."""
    e = j.get(n['key'], {})
    return {net: n['out'].get(net) or (e.get(net) or {}).get('url') or ('unknown' if (e.get(net) or {}).get('unknown') else None) for net in n['nets'] if net in NETS}

def _reachable(url):
    """Check that media is reachable before Threads tries to fetch it."""
    from metrics import _ssl
    try:
        req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'autoposter'})
        with urllib.request.urlopen(req, timeout=15, context=_ssl()) as r:
            return 200 <= r.status < 300
    except Exception:
        return False

def _warnings():
    if ALLOW_UNAPPROVED:
        print('WARNING: allow_unapproved is enabled; scheduled drafts can be published without owner approval')
    if ALLOW_HIGH_FREQUENCY and cfg.get('_compat_high_frequency') != 'yes':
        print('WARNING: allow_high_frequency is enabled; the minimum interval safety check is disabled')
    if ALLOW_LINK_EVERY_POST and cfg.get('_compat_link_every_post') != 'yes':
        print('WARNING: allow_link_every_post is enabled; repeated links are not blocked')

def _frequency_problems(planned):
    if not ALLOW_HIGH_FREQUENCY:
        timed = sorted((n for n in planned if n['when']), key=lambda n: n['when'])
        for (previous, current) in zip(timed, timed[1:]):
            minutes = (current['when'] - previous['when']).total_seconds() / 60
            if minutes < MIN_INTERVAL_MINUTES:
                current['problems'].append(f'only {minutes:g} minutes after the previous post; minimum is {MIN_INTERVAL_MINUTES}')

def queue(strict=False):
    (j, all_notes, bad) = (journal(), notes(), 0)
    planned = sorted((n for n in all_notes if n['front'].get('publish')), key=lambda n: n['when'] or datetime.datetime.max)
    drafts = [n for n in all_notes if not n['front'].get('publish')]
    print(f'posts: {POSTS.relative_to(VAULT).as_posix()} · queued {len(planned)} · drafts {len(drafts)} · ' + 'sending enabled' if SEND else f'posts: {POSTS.relative_to(VAULT).as_posix()} · queued {len(planned)} · drafts {len(drafts)} · sending disabled (set post_send: yes in {CONFIG.name})')
    _warnings()
    if strict:
        _frequency_problems(planned)
    for n in planned:
        st = _state(n, j)
        nets = ' '.join((net + (f"@{n['account']}" if net == 'threads' and n['account'] else '') + ('✓' if st.get(net) not in (None, 'unknown') else '?' if st.get(net) == 'unknown' else '') for net in n['nets']))
        print(f"  {n['when']:%Y-%m-%d %H:%M}  {nets}  {_title(n)}" if n['when'] else f'  ????-??-?? ??:??  {nets}  {_title(n)}')
        late = n['when'] and (now() - n['when']).total_seconds() > LATE_H * 3600 and any((v is None for v in st.values()))
        if strict and 'threads' in n['nets'] and (st.get('threads') is None):
            urls = [u for m in n['media'] for u in m] + ([n['image']] if n['image'] and n['image'].startswith('http') else [])
            n['problems'] += [f'file is not reachable: {u}' for u in dict.fromkeys(urls) if not _reachable(u)]
        for p in n['problems'] + ([f'more than {LATE_H:g} hours late; change the date before publishing'] if late else []) + [f'''{_net_name(n, net)}: outcome unknown; check the network and run autoposter post mark "{n['file'].stem}" {net} <url|no>''' for (net, v) in st.items() if v == 'unknown']:
            bad += 1
            print(f"! {n['file'].name}: {p}")
    if drafts:
        print('drafts (no publish field): ' + ' · '.join((n['file'].stem for n in drafts)))
    if strict and bad:
        raise SystemExit(1)

def _not_sent(e):
    """Return whether the request certainly did not arrive and is safe to retry."""
    return isinstance(e, urllib.error.URLError) and (not isinstance(e, urllib.error.HTTPError)) and (not isinstance(e.reason, (TimeoutError, socket.timeout, ConnectionResetError)))

def _stamp(n, net, url):
    """Write published_<network> to the note; the journal is the fallback record."""
    text = n['file'].read_text(encoding='utf-8')
    m = re.match('(---\\n.*?\\n)(---\\n?)', text, re.S)
    if m and f'published_{net}:' not in m.group(1):
        n['file'].write_text(text[:m.end(1)] + f'published_{net}: {url}\n' + text[m.end(1):], encoding='utf-8', newline='\n')
    n['out'][net] = url

def _finish(n):
    DONE.mkdir(parents=True, exist_ok=True)
    (target, i) = (DONE / n['file'].name, 1)
    while target.exists():
        i += 1
        target = DONE / f"{n['file'].stem} {i}.md"
    n['file'].rename(target)
    return target

def send(net, n, entry, save):
    if net == 'threads':

        def on_part(pid):
            entry.setdefault('parts', []).append(pid)
            save()
        return _threads().publish(n['parts'], n['image'], done=entry.get('parts', []), on_part=on_part, account=n['account'], media=n['media'], gaps=n['gaps'])
    return getattr(social, f'{net}_publish')('\n\n'.join(n['parts']), n['image'])

def run(dry=False):
    (j, bad, did) = (journal(), 0, 0)
    dry = dry or not SEND
    if dry:
        queue(strict=False)
    all_notes = notes(validate_keys=not dry)
    _warnings()
    _frequency_problems([n for n in all_notes if n['front'].get('publish')])
    for n in all_notes:
        if not n['when'] or n['when'] > now():
            continue
        st = _state(n, j)
        todo = [net for (net, v) in st.items() if v is None]
        for (net, v) in st.items():
            if v not in (None, 'unknown') and net not in n['out'] and (not dry):
                _stamp(n, net, v)
        if any((v == 'unknown' for v in st.values())):
            bad += 1
            print(f"! {n['file'].name}: outcome unknown — autoposter post", file=sys.stderr)
        if todo and (now() - n['when']).total_seconds() > LATE_H * 3600:
            bad += 1
            print(f"! {n['file'].name}: more than {LATE_H:g} hours late; not publishing until the date is changed", file=sys.stderr)
            continue
        if todo and n['problems']:
            bad += 1
            print(f"! {n['file'].name}: " + '; '.join(n['problems']), file=sys.stderr)
            continue
        for net in todo:
            if dry:
                print(f'would publish: {_net_name(n, net)} · {_title(n)}')
                continue
            entry = j.setdefault(n['key'], {}).setdefault(net, {})
            try:
                (pid, url) = send(net, n, entry, lambda : save_journal(j))
            except (social.ApiError, RuntimeError, SystemExit) as e:
                bad += 1
                entry['error'] = str(e)
                print(f"! {n['file'].name}: {_net_name(n, net)} rejected the request — {e}", file=sys.stderr)
            except Exception as e:
                bad += 1
                if _not_sent(e):
                    print(f"! {n['file'].name}: {_net_name(n, net)} — no connection ({e}); will retry next run", file=sys.stderr)
                else:
                    entry['unknown'] = f'{type(e).__name__}: {e}'
                    print(f'''! {n['file'].name}: {_net_name(n, net)} — outcome unknown ({e}). Check the network and run autoposter post mark "{n['file'].stem}" {net} <url|no>''', file=sys.stderr)
            else:
                did += 1
                entry.clear()
                entry.update({'id': pid, 'url': url, 'at': f'{now():%Y-%m-%d %H:%M}'})
                save_journal(j)
                _stamp(n, net, url)
                print(f'published: {_net_name(n, net)} · {_title(n)} · {url}')
            save_journal(j)
        if not dry and n['nets'] and all((net in n['out'] for net in n['nets'] if net in NETS)):
            print(f'  → {_finish(n).relative_to(VAULT).as_posix()}')
            j.pop(n['key'], None)
            save_journal(j)
    if dry and (not SEND):
        print(f'sending disabled: set post_send: yes in {CONFIG.name}')
    if bad:
        raise SystemExit(1)
    return did

def mark(name, net, value):
    found = [n for n in notes() if n['file'].stem == name or n['file'].name == name]
    if len(found) != 1:
        raise SystemExit(f"post note '{name}' was not found in {POSTS.relative_to(VAULT).as_posix()}")
    (n, j) = (found[0], journal())
    if net not in n['nets']:
        raise SystemExit(f"the note does not include network '{net}': {', '.join(n['nets'])}")
    entry = j.setdefault(n['key'], {}).setdefault(net, {})
    if value == 'no':
        entry.pop('unknown', None)
        print(f'{_net_name(n, net)}: not published; will retry next run')
    elif value.startswith('http'):
        entry.clear()
        entry.update({'url': value, 'at': f'{now():%Y-%m-%d %H:%M}', 'by': 'mark'})
        _stamp(n, net, value)
        print(f'{_net_name(n, net)}: marked as published — {value}')
    else:
        raise SystemExit('the third argument must be the published post URL or no')
    save_journal(j)

def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else 'list'
    if cmd in ('-h', '--help') or cmd not in ('list', 'check', 'run', 'mark'):
        raise SystemExit(__doc__)
    if cmd == 'run':
        run(dry='--dry' in args)
    elif cmd == 'mark':
        if len(args) != 4:
            raise SystemExit('autoposter post mark "<note>" <network> <url|no>')
        mark(*args[1:])
    else:
        queue(strict=cmd == 'check')
if __name__ == '__main__':
    main()
