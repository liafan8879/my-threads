#!/usr/bin/env python3
"""VK, Telegram channel, and Instagram publishing and statistics.

Commands: check, fetch, summary, viral, and Instagram token refresh. With no
network argument, every configured network is processed. Publishing itself is
performed by the post queue. See docs/technical.md for configuration and files.
"""

import datetime
import html
import json
import mimetypes
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _path  # noqa: E402,F401
from metrics import _ssl  # noqa: E402
from paths import CONF, STATE, cfg, path  # noqa: E402
import networks  # noqa: E402

NETS = ("vk", "telegram", "instagram")
TITLES = {"vk": "VK", "telegram": "Telegram", "instagram": "Instagram", "threads": "Threads"}
DIR = STATE / "social"
VK_API, VK_V = "https://api.vk.com/method/", "5.199"
TG_API = "https://api.telegram.org/bot"
IG_API = "https://graph.instagram.com"
VK_OWNER = str(cfg.get("vk_owner", "")).strip()
TG_CHANNEL = str(cfg.get("telegram_channel", "")).strip().lstrip("@")
TOKENS = {"vk": CONF / "vk-token", "telegram": CONF / "telegram-post-token", "instagram": CONF / "instagram-token"}
# the same keys may live in the vault's .env under these names (a CONF file wins)
TOKEN_VARS = {"vk": "VK_TOKEN", "telegram": "TELEGRAM_POST_TOKEN", "instagram": "INSTAGRAM_TOKEN"}
METRICS = {"vk": ["views", "likes", "replies", "reposts"], "telegram": ["views"],
           "instagram": ["views", "likes", "replies", "reposts", "saved"]}
VIRAL_TIERS = (10, 5)
NOTES_HEADING = "## Notes"
TG_PAGES = 60
PAUSE = 0.2


class ApiError(RuntimeError):
    """The network explicitly rejected the request, so retrying is safe."""


def _http(method, url, params=None, files=None, timeout=60):
    """The only network boundary; checks replace it with a stand-in."""
    data, headers = None, {"User-Agent": "autoposter"}
    if method == "GET":
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    elif files:
        b = uuid.uuid4().hex
        body = b""
        for k, v in (params or {}).items():
            body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, (name, content) in files.items():
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            body += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                     f"Content-Type: {kind}\r\n\r\n").encode() + content + b"\r\n"
        data, headers["Content-Type"] = body + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"
    else:
        data = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl()) as r:
            return r.read()
    except urllib.error.HTTPError as e:      # report the response, never a URL that may contain a token
        raise ApiError(f"{e.code}: {e.read().decode('utf-8', 'ignore')[:300]}") from None


def _json(method, url, params=None, files=None):
    return json.loads(_http(method, url, params, files).decode("utf-8"))


def _token_value(net):
    """The network's key: the CONF file, else its variable in the vault's .env; empty — none."""
    try:
        return TOKENS[net].read_text(encoding="utf-8").strip()
    except OSError:
        import paths
        return paths.vault_env().get(TOKEN_VARS[net], "")


def _token(net):
    value = _token_value(net)
    if not value:
        raise SystemExit(f"{TITLES[net]}: no key in {TOKENS[net]} nor {TOKEN_VARS[net]} in the vault's .env"
                         " — what the key is: docs/technical.md, «Secrets and environment»")
    return value


def configured(net, publish=False):
    """Whether the network is set up: for reading and, apart, for publishing."""
    if net == "vk":
        return bool(VK_OWNER) and bool(_token_value(net))
    if net == "telegram":
        return bool(TG_CHANNEL) and (bool(_token_value(net)) or not publish)
    return bool(_token_value(net))


def _image_bytes(image):
    """Return the file name and bytes for a local path or URL."""
    if str(image).startswith("http"):
        return os.path.basename(urllib.parse.urlparse(image).path) or "image.jpg", _http("GET", image)
    return Path(image).name, Path(image).read_bytes()


def _iso(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")


# --- VK ------------------------------------------------------------------------------------------

def vk(method, **params):
    r = _json("POST", VK_API + method, {**params, "access_token": _token("vk"), "v": VK_V})
    if "error" in r:
        raise ApiError(f"{r['error'].get('error_code')}: {r['error'].get('error_msg')}")
    return r["response"]


def _vk_owner():
    if not re.fullmatch(r"-?\d+", VK_OWNER):
        raise SystemExit("VK: set vk_owner to a negative community id or a personal page id in the config")
    return VK_OWNER


def vk_check():
    me = vk("users.get")[0]
    owner = _vk_owner()
    name = vk("groups.getById", group_id=owner[1:])["groups"][0]["name"] if owner.startswith("-") else "personal wall"
    return f"key: {me.get('first_name', '')} {me.get('last_name', '')}".rstrip() + f" · wall {owner} ({name})"


def vk_fetch():
    owner, items, offset = _vk_owner(), [], 0
    while True:
        r = vk("wall.get", owner_id=owner, count=100, offset=offset, filter="owner")
        items += r["items"]
        offset += 100
        if offset >= r["count"] or not r["items"]:
            break
        time.sleep(PAUSE)
    n = lambda p, k: (p.get(k) or {}).get("count")
    return owner, [{"id": str(p["id"]), "text": p.get("text", ""), "timestamp": _iso(p["date"]),
                    "permalink": f"https://vk.com/wall{owner}_{p['id']}",
                    "stats": {"views": n(p, "views"), "likes": n(p, "likes"), "replies": n(p, "comments"),
                              "reposts": n(p, "reposts")}} for p in items]


def vk_publish(text, image=None):
    owner = _vk_owner()
    params = {"owner_id": owner, "message": text}
    if owner.startswith("-"):
        params["from_group"] = 1
    if image:
        group = {"group_id": owner[1:]} if owner.startswith("-") else {}
        up = _json("POST", vk("photos.getWallUploadServer", **group)["upload_url"], files={"photo": _image_bytes(image)})
        ph = vk("photos.saveWallPhoto", photo=up["photo"], server=up["server"], hash=up["hash"], **group)[0]
        params["attachments"] = f"photo{ph['owner_id']}_{ph['id']}"
    pid = vk("wall.post", **params)["post_id"]
    return str(pid), f"https://vk.com/wall{owner}_{pid}"


# --- Telegram: a bot publishes; the public channel page provides statistics ----------------------

def _tg_channel():
    if not TG_CHANNEL:
        raise SystemExit("Telegram: set telegram_channel to the public channel name without @")
    return TG_CHANNEL


def tg(method, params=None, files=None):
    r = _json("POST", f"{TG_API}{_token('telegram')}/{method}", params, files)
    if not r.get("ok"):
        raise ApiError(str(r.get("description") or r))
    return r["result"]


def telegram_check():
    ch = _tg_channel()
    if not TOKENS["telegram"].exists():
        return f"channel @{ch}: statistics come from t.me/s/{ch}; no bot token, so publishing is unavailable"
    me = tg("getMe")
    chat = tg("getChat", {"chat_id": "@" + ch})
    role = tg("getChatMember", {"chat_id": "@" + ch, "user_id": me["id"]}).get("status")
    return (f"bot @{me.get('username')} · channel '{chat.get('title')}' (@{ch}) · "
            + ("bot is an administrator" if role in ("administrator", "creator") else f"bot role is {role}: it cannot publish"))


def _tg_number(s):
    m = re.fullmatch(r"([\d.]+)\s*([KM]?)", s.strip())
    return round(float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6}[m.group(2)]) if m else None


def telegram_fetch():
    ch, posts, before = _tg_channel(), {}, None
    for _ in range(TG_PAGES):
        page = _http("GET", f"https://t.me/s/{ch}", {"before": before} if before else None).decode("utf-8", "ignore")
        ids = []
        for block in page.split('<div class="tgme_widget_message_wrap')[1:]:
            m = re.search(r'data-post="[^"/]+/(\d+)"', block)
            if not m:
                continue
            ids.append(int(m.group(1)))
            text = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
            when = re.search(r'<time datetime="([^"]+)"', block)
            views = re.search(r'tgme_widget_message_views">([^<]+)<', block)
            plain = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", text.group(1)))) if text else ""
            ts = when.group(1) if when else ""
            try:      # the page has a timezone; stored timestamps use local time like other networks
                ts = datetime.datetime.fromisoformat(ts).astimezone().strftime("%Y-%m-%dT%H:%M:%S")
            except ValueError:
                pass
            posts[m.group(1)] = {"id": m.group(1), "text": plain, "timestamp": ts,
                                 "permalink": f"https://t.me/{ch}/{m.group(1)}",
                                 "stats": {"views": _tg_number(views.group(1)) if views else None}}
        if not ids or min(ids) <= 1 or min(ids) == before:
            break
        before = min(ids)
        time.sleep(PAUSE)
    return ch, sorted(posts.values(), key=lambda p: -int(p["id"]))


def telegram_publish(text, image=None):
    ch = _tg_channel()
    if image and str(image).startswith("http"):
        r = tg("sendPhoto", {"chat_id": "@" + ch, "photo": image, "caption": text})
    elif image:
        r = tg("sendPhoto", {"chat_id": "@" + ch, "caption": text}, files={"photo": _image_bytes(image)})
    else:
        r = tg("sendMessage", {"chat_id": "@" + ch, "text": text})
    return str(r["message_id"]), f"https://t.me/{ch}/{r['message_id']}"


# --- Instagram ----------------------------------------------------------------------------------

def ig(method, path_or_url, **params):
    url = path_or_url if path_or_url.startswith("http") else f"{IG_API}/{path_or_url}"
    if not path_or_url.startswith("http"):
        params["access_token"] = _token("instagram")
    try:
        return _json(method, url, params or None)
    except ApiError as e:
        m = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"', str(e))
        raise ApiError(str(e).split(":")[0] + ": " + m.group(1) if m else str(e)) from None


def instagram_check():
    me = ig("GET", "me", fields="user_id,username")
    token = _token("instagram")
    try:
        data = _json("GET", "https://graph.facebook.com/debug_token",
                     {"input_token": token, "access_token": token}).get("data", {})
        expiry = data.get("expires_at")
        expires = f" · token expires in {(expiry - time.time()) / 86400:.0f} days" if expiry else ""
    except (ApiError, KeyError, TypeError):
        expires = ""
    return f"account @{me.get('username')} ({me.get('user_id') or me.get('id')}){expires}"


def instagram_refresh():
    r = ig("GET", "refresh_access_token", grant_type="ig_refresh_token")
    fd = os.open(TOKENS["instagram"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(r["access_token"] + "\n")
    return f"token extended for {r.get('expires_in', 0) / 86400:.0f} days"


def instagram_fetch():
    me = ig("GET", "me", fields="user_id,username")
    items, page = [], ig("GET", "me/media", limit=100,
                         fields="id,caption,timestamp,permalink,media_type,like_count,comments_count")
    while True:
        items += page.get("data", [])
        nxt = (page.get("paging") or {}).get("next")
        if not nxt or not page.get("data"):
            break
        page = ig("GET", nxt)
    posts, errors = [], {}
    for p in items:
        stats = {"views": None, "likes": p.get("like_count"), "replies": p.get("comments_count")}
        try:
            for it in ig("GET", f"{p['id']}/insights", metric="views,reach,shares,saved").get("data", []):
                v = it.get("total_value", {}).get("value") if "total_value" in it else ((it.get("values") or [{}])[0].get("value"))
                stats[{"shares": "reposts"}.get(it["name"], it["name"])] = v
        except ApiError as e:   # one unavailable insight must not erase the other posts
            errors[p["id"]] = str(e)
        if stats["views"] is None:
            stats["views"] = stats.get("reach")
        posts.append({"id": p["id"], "text": p.get("caption") or "", "timestamp": (p.get("timestamp") or "")[:19],
                      "permalink": p.get("permalink", ""), "media": p.get("media_type", ""), "stats": stats})
        time.sleep(PAUSE)
    return me.get("username"), posts, errors


def instagram_publish(text, image=None):
    if not (image and str(image).startswith("http")):
        raise ApiError("Instagram requires a public image URL (image: https://...)")
    box = ig("POST", "me/media", image_url=image, caption=text)["id"]
    for _ in range(10):      # a media container is not ready immediately
        status = ig("GET", box, fields="status_code").get("status_code")
        if status in (None, "FINISHED"):
            break
        if status in ("ERROR", "EXPIRED"):
            raise ApiError(f"media container status: {status}")
        time.sleep(3)
    pid = ig("POST", "me/media_publish", creation_id=box)["id"]
    try:
        url = ig("GET", pid, fields="permalink").get("permalink") or ""
    except Exception:  # noqa: BLE001 — published successfully; only permalink lookup failed
        url = ""
    return pid, url or f"instagram:{pid}"


# --- fetch, summary, and viral export shared by all networks --------------------------------------

def _files(net):
    return DIR / f"{net}.json", DIR / f"{net}.prev.json"


def fetch(net):
    r = globals()[f"{net}_fetch"]()
    account, posts, errors = r if len(r) == 3 else (*r, {})
    state = {"fetched": time.strftime("%Y-%m-%d %H:%M"), "net": net, "account": str(account),
             "errors": errors, "posts": posts}
    cur, prev = _files(net)
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = cur.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8", newline='\n')
    if cur.exists():
        cur.replace(prev)
    tmp.replace(cur)
    print(f"{TITLES[net]}: {len(posts)} posts, {len(errors)} without statistics -> {cur}", file=sys.stderr)


def _load(net):
    cur = _files(net)[0]
    if not cur.exists():
        raise SystemExit(f"{TITLES[net]}: no data; run autoposter social fetch {net}")
    return json.loads(cur.read_text(encoding="utf-8"))


def _own(st):
    return [p for p in st["posts"] if (p.get("stats") or {}).get("views") is not None]


def _line(p, width=60):
    return " ".join((p.get("text") or "").split())[:width]


def _marks(net, s):
    signs = {"likes": "♥", "replies": "↩", "reposts": "⟳", "saved": "⚑"}
    return " ".join(f"{signs[k]}{s.get(k) or 0:<4}" for k in METRICS[net] if k in signs)


def summary(net, top=20):
    st = _load(net)
    own = _own(st)
    if not own:
        print(f"{TITLES[net]} · {st['account']} · fetched {st['fetched']} · {len(st['posts'])} posts, none with views")
        return
    med = statistics.median(p["stats"]["views"] for p in own) or 1
    days = sorted(p["timestamp"][:10] for p in own)
    print(f"{TITLES[net]} · {st['account']} · fetched {st['fetched']} · {len(own)} posts with statistics "
          f"({days[0]} — {days[-1]}) · median views {med:.0f} · errors {len(st.get('errors') or {})}")
    prev_file = _files(net)[1]
    if prev_file.exists():
        prev = json.loads(prev_file.read_text(encoding="utf-8"))
        was = {p["id"]: (p.get("stats") or {}).get("views") or 0 for p in prev["posts"]}
        new = sorted((p for p in own if p["id"] not in was), key=lambda p: p["timestamp"])
        grown = sorted(((p["stats"]["views"] - was[p["id"]], p) for p in own if p["id"] in was), key=lambda x: -x[0])
        print(f"\nsince the previous fetch ({prev['fetched']}): {len(new)} new posts, "
              f"views +{sum(p['stats']['views'] for p in own) - sum(was.values())}")
        for p in new:
            print(f"  new    {p['timestamp'][:10]} {p['stats']['views']:>7} ×{p['stats']['views'] / med:<5.1f} {_line(p)}")
        for d, p in [g for g in grown if g[0] > 0][:5]:
            print(f"  +{d:<6} {p['timestamp'][:10]} {was[p['id']]} → {p['stats']['views']}  {_line(p)}")
    print(f"\ntop {top} by views (× is the ratio to the median):")
    for p in sorted(own, key=lambda p: -p["stats"]["views"])[:top]:
        s = p["stats"]
        print(f"  {p['timestamp'][:10]}  {s['views']:>7} ×{s['views'] / med:<5.1f} {_marks(net, s)} {_line(p, 70)}")


def viral_dir(net):
    return path(f"{net}_viral", f"social/{net}/viral")


def viral(net):
    st = _load(net)
    own = _own(st)
    if not own:
        raise SystemExit(f"{TITLES[net]}: no post has view statistics")
    median = statistics.median(p["stats"]["views"] for p in own) or 1
    hits = sorted((p for p in own if p["stats"]["views"] >= min(VIRAL_TIERS) * median), key=lambda p: -p["stats"]["views"])
    folder = viral_dir(net)
    folder.mkdir(parents=True, exist_ok=True)
    existing = {}        # file names may change; frontmatter id is stable
    for f in folder.glob("*.md"):
        m = re.search(r'^id: "?([\w-]+)"?$', f.read_text(encoding="utf-8"), re.M)
        if m:
            existing[m.group(1)] = f
    rows, fresh = [], []
    val = lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v).lower() if isinstance(v, bool) else str(v)
    for p in hits:
        s, text = p["stats"], (p.get("text") or "").strip()
        ratio = s["views"] / median
        tier = max(t for t in VIRAL_TIERS if ratio >= t)
        front = {"id": p["id"], "net": net, "date": p["timestamp"][:10], "url": p["permalink"], "tier": f"x{tier}",
                 **{f"x{t}": ratio >= t for t in VIRAL_TIERS}, "ratio": round(ratio, 1), "median_at_export": round(median),
                 **{k: s.get(k) or 0 for k in METRICS[net]}, "length": len(text), "fetched": st["fetched"]}
        f = existing.get(p["id"]) or folder / f"{p['timestamp'][:10]}-{p['id']}.md"
        if p["id"] not in existing:
            fresh.append(f)
        notes = ""
        if f.exists():
            old = f.read_text(encoding="utf-8")
            i = old.find(NOTES_HEADING)
            notes = old[i:].rstrip() if i >= 0 else ""
        f.write_text("---\n" + "\n".join(f"{k}: {val(v)}" for k, v in front.items()) + "\n---\n\n" + text
                     + "\n\n" + (notes or NOTES_HEADING) + "\n", encoding="utf-8", newline='\n')
        rows.append((p, s, ratio, tier, f))
    cols = [k for k in METRICS[net] if k != "views"]
    heads = {"likes": "♥", "replies": "↩", "reposts": "⟳", "saved": "⚑"}
    lines = [f"# Viral posts · {TITLES[net]}", "",
             f"{st['account']} · fetched {st['fetched']} · median views {median:.0f} across {len(own)} posts. "
             f"Thresholds: ×{VIRAL_TIERS[1]} (from {VIRAL_TIERS[1] * median:.0f}) and ×{VIRAL_TIERS[0]} (from {VIRAL_TIERS[0] * median:.0f}). "
             "Patterns: [[insights]].", "",
             f"Rebuild: `autoposter social fetch {net} && autoposter social viral {net}`. "
             "Post notes are matched by `id`; file names may change and the Notes section is preserved.", ""]
    for t in VIRAL_TIERS:
        lines += [f"## ×{t}" + (" and above" if t == max(VIRAL_TIERS) else f" — ×{min(x for x in VIRAL_TIERS if x > t)}"), "",
                  "| date | views | × | " + " | ".join(heads[c] for c in cols) + (" | " if cols else "") + "post |",
                  "|---|---|---|" + "---|" * (len(cols) + 1)]
        lines += [f"| {p['timestamp'][:10]} | {s['views']} | {ratio:.0f} | " + "".join(f"{s.get(c) or 0} | " for c in cols)
                  + f"[[{f.stem}\\|{_line(p).replace('|', '/')}]] |" for p, s, ratio, tier, f in rows if tier == t]
        lines.append("")
    if cols:
        names = {"likes": "likes", "replies": "replies", "reposts": "reposts", "saved": "saves"}
        lines.append(" · ".join(f"{heads[c]} {names[c]}" for c in cols))
    (folder / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline='\n')
    print(f"{TITLES[net]}: {len(rows)} posts -> {folder} (×{VIRAL_TIERS[0]}: {sum(r[3] == VIRAL_TIERS[0] for r in rows)})")
    for f in fresh:      # numeric names are temporary; id keeps renamed notes discoverable
        print(f"  new note; rename it by meaning: {f.name}")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not any(n in networks.enabled() for n in NETS):
        raise SystemExit("autoposter social: " + networks.not_in_release("VK, Telegram and Instagram"))
    if any(a in ("-h", "--help") for a in args):
        raise SystemExit(__doc__)
    cmd = args.pop(0) if args and args[0] in ("check", "fetch", "summary", "viral", "refresh") else "summary"
    if args and args[0] not in NETS:
        raise SystemExit(f"unknown network '{args[0]}'; choose from {', '.join(NETS)}; Threads uses autoposter threads")
    nets = args[:1] or [n for n in NETS if configured(n)]
    if cmd == "refresh":
        nets = ["instagram"]
    if not nets:
        raise SystemExit("no network is configured; see autoposter social --help")
    failed = 0
    for i, net in enumerate(nets):
        try:
            if cmd == "check":
                print(f"{TITLES[net]}: " + globals()[f"{net}_check"]())
            elif cmd == "refresh":
                print("Instagram: " + instagram_refresh())
            elif cmd == "fetch":
                fetch(net)
            elif cmd == "viral":
                viral(net)
            else:
                if i:
                    print()
                summary(net)
        except (ApiError, OSError) as e:     # one network must not stop the others
            failed += 1
            print(f"! {TITLES[net]}: {e}", file=sys.stderr)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
