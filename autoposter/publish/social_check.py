#!/usr/bin/env python3
"""Offline checks for social statistics and approval-first publishing."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
V = Path(tempfile.mkdtemp(prefix="autoposter-social-check-"))
(V / "autoposter.yaml").write_text(("vk_owner: -77\ntelegram_channel: kanal\npost_send: yes\napproval_mode: publish_field\nallow_high_frequency: yes\n"
                                "post_media_dir: files/deck\npost_media_url: https://cards.test/deck\n"
                                "post_media_deny: [major-13, major-15]\n"), encoding="utf-8", newline='\n')
(V / "conf").mkdir()
for name in ("vk-token", "telegram-post-token", "instagram-token", "threads-token"):
    (V / "conf" / name).write_text("SECRET-" + name + "\n", encoding="utf-8", newline='\n')
(V / "posts").mkdir()
(V / "files" / "deck" / "rw").mkdir(parents=True)
for name in ("major-18.jpg", "swords-03.jpg", "major-13.jpg", "card.webp", "rolik.mp4", "klip.MOV", "film.avi"):
    (V / "files" / "deck" / "rw" / name).write_bytes(b"\xff\xd8")
(V / "files" / "other.jpg").write_bytes(b"\xff\xd8")
os.environ["AUTOPOSTER_ROOT"] = str(V)
os.environ["AUTOPOSTER_ALL_NETWORKS"] = "1"  # the hidden networks stay tested
os.environ["AUTOPOSTER_CONF"] = str(V / "conf")
sys.path.insert(0, str(HERE.parent)); import _path  # noqa: E402,F401 -- add package directories to sys.path
import post as P  # noqa: E402
import social as S  # noqa: E402
import threads as T  # noqa: E402

FAILS, COUNT, SENT = [], [0], []
NOW = [datetime.datetime(2026, 10, 12, 10, 5)]
P.now = lambda: NOW[0]
S.time.sleep = lambda s: None
VK_VIEWS = {"1": 100, "2": 120, "3": 90, "4": 2000}
BREAK = {}          # method name -> exception to inject


def vk_item(i):
    return {"id": int(i), "date": 1760000000 + int(i) * 86400, "text": f"post {i} | with a bar", "views": {"count": VK_VIEWS[i]},
            "likes": {"count": 3}, "comments": {"count": 1}, "reposts": {"count": 0}}


TG_PAGE = ('<div class="tgme_widget_message_wrap"><div data-post="kanal/7"><div class="tgme_widget_message_text js" dir="auto">'
           'First<br/>post &amp; all</div><span class="tgme_widget_message_views">1.2K</span>'
           '<time datetime="2026-10-01T09:00:00+00:00"></time></div></div>'
           '<div class="tgme_widget_message_wrap"><div data-post="kanal/8"><div class="tgme_widget_message_text" dir="auto">Second</div>'
           '<span class="tgme_widget_message_views">340</span><time datetime="2026-10-02T09:00:00+00:00"></time></div></div>')


def fake(method, url, params=None, files=None, timeout=60):
    params = dict(params or {})
    name = url.split("?")[0].rstrip("/").split("/")[-1]
    SENT.append((method, url, params, files))
    if name in BREAK:
        raise BREAK[name]
    j = lambda o: json.dumps(o).encode()
    if "api.vk.com" in url:
        if name == "wall.get":
            return j({"response": {"count": len(VK_VIEWS), "items": [vk_item(i) for i in VK_VIEWS]}})
        if name == "users.get":
            return j({"response": [{"first_name": "First", "last_name": "Last"}]})
        if name == "groups.getById":
            return j({"response": {"groups": [{"name": "Community"}]}})
        if name == "photos.getWallUploadServer":
            return j({"response": {"upload_url": "https://upload.vk.test/up"}})
        if name == "photos.saveWallPhoto":
            return j({"response": [{"owner_id": -77, "id": 9}]})
        if name == "wall.post":
            return j({"response": {"post_id": 501}})
    if "upload.vk.test" in url:
        return j({"photo": "p", "server": 1, "hash": "h"})
    if "t.me/s/" in url:
        return (TG_PAGE if not params.get("before") else "<html></html>").encode()
    if "api.telegram.org" in url:
        return j({"ok": True, "result": {"message_id": 12, "id": 5, "username": "bot", "title": "Channel", "status": "administrator"}})
    if "graph.instagram.com" in url:
        if name == "media" and method == "GET":
            return j({"data": [{"id": "900", "caption": "frame", "timestamp": "2026-10-03T10:00:00+0000",
                                "permalink": "https://instagram.test/p/900", "media_type": "IMAGE", "like_count": 5, "comments_count": 2}]})
        if name == "insights":
            return j({"data": [{"name": "views", "total_value": {"value": 400}}, {"name": "shares", "values": [{"value": 4}]},
                               {"name": "saved", "values": [{"value": 6}]}]})
        if name == "media":
            return j({"id": "box1"})
        if name == "media_publish":
            return j({"id": "950"})
        if name == "box1":
            return j({"status_code": "FINISHED"})
        if name == "950":
            return j({"permalink": "https://instagram.test/p/950"})
        return j({"user_id": "1", "username": "insta"})
    if "graph.facebook.com/debug_token" in url:
        return j({"data": {"is_valid": True, "expires_at": int(time.time()) + 30 * 86400}})
    if url.startswith("https://img.test/"):
        return b"\x89PNG"
    raise AssertionError("unexpected request: " + url)


S._http = fake
TH = []             # Threads publishing requests


def th_post(path, params, token):
    TH.append((path, dict(params)))
    if path in BREAK:
        raise BREAK[path]
    return {"id": f"{'box' if path == 'me/threads' else 'th'}{len(TH)}"}


T._post = th_post
STATUS = {}         # container -> status response; an exception value is raised
POLLS = []          # (container, publish request count before polling)


def th_get(path, params=None, token=None):
    if "status" in (params or {}).get("fields", ""):
        POLLS.append((path, len(TH)))
        got = STATUS.get(path, STATUS.get("*", {"status": "FINISHED"}))
        got = (got.pop(0) if got else {"status": "FINISHED"}) if isinstance(got, list) else got
        if isinstance(got, Exception):
            raise got
        return got
    return {"permalink": f"https://threads.test/{path}"}


T._get = th_get
T.time.sleep = lambda s: None


def ok(cond, what):
    COUNT[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + what)
    if not cond:
        FAILS.append(what)


def run(mod, *args):
    out, err, code = io.StringIO(), io.StringIO(), 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            mod.main(list(args))
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1 if e.code else 0
            if isinstance(e.code, str):
                err.write(e.code)
    return code, out.getvalue() + err.getvalue()


def note(name, front, body="First part.\n\n---\n\nSecond part."):
    f = V / "posts" / f"{name}.md"
    f.write_text("---\n" + front + "\n---\n" + body + "\n", encoding="utf-8", newline='\n')
    return f


def sent(part):
    return [s for s in SENT if part in s[1]]


# --- statistics --------------------------------------------------------------------------------
code, out = run(S, "check")
ok(code == 0 and "Community" in out and "bot is an administrator" in out and "@insta" in out, "check names the wall, bot channel, and account")
ok("SECRET" not in out, "check output does not expose keys")
code, out = run(S, "fetch")
st = json.loads((P.STATE / "social" / "vk.json").read_text(encoding="utf-8"))
ok(code == 0 and len(st["posts"]) == 4 and st["posts"][0]["stats"] == {"views": 100, "likes": 3, "replies": 1, "reposts": 0}
   and st["posts"][0]["permalink"] == "https://vk.com/wall-77_1", "VK returns posts, statistics, and permalinks in one shape")
tg = json.loads((P.STATE / "social" / "telegram.json").read_text(encoding="utf-8"))
ok([p["stats"]["views"] for p in tg["posts"]] == [340, 1200] and tg["posts"][1]["text"] == "First\npost & all",
   "Telegram parses the channel page and expands 1.2K to 1200")
ig = json.loads((P.STATE / "social" / "instagram.json").read_text(encoding="utf-8"))
ok(ig["posts"][0]["stats"] == {"views": 400, "likes": 5, "replies": 2, "reposts": 4, "saved": 6}, "Instagram combines media and insights metrics")
VK_VIEWS.update({"1": 180, "5": 1300})
run(S, "fetch", "vk")
code, out = run(S, "vk")
ok("1 new posts" in out and "100 → 180" in out and "median views 180" in out, "summary shows a new post and growth since the previous fetch")
code, out = run(S, "viral", "vk")
folder = V / "social" / "vk" / "viral"
first = next(folder.glob("*-4.md"))
ok(code == 0 and "2 posts" in out and 'id: "4"' in first.read_text(encoding="utf-8") and "x10: true" in first.read_text(encoding="utf-8")
   and "post 4 / with a bar" in (folder / "README.md").read_text(encoding="utf-8"), "viral creates a post note and index table")
renamed = folder / "smysl.md"
first.rename(renamed)
renamed.write_text(renamed.read_text(encoding="utf-8") + "\nmy note\n", encoding="utf-8", newline='\n')
run(S, "viral", "vk")
ok(not first.exists() and "my note" in renamed.read_text(encoding="utf-8"), "viral finds a renamed note by id and preserves Notes")
code, out = run(S, "fetch", "ok")
ok(code != 0 and "unknown network" in out, "an unknown network is refused")
BREAK["wall.get"] = S.ApiError("5: User authorization failed")
code, out = run(S, "fetch")
ok(code == 1 and "VK: 5: User authorization failed" in out and "Telegram: 2 posts" in out, "one failed network does not stop the others")
BREAK.clear()

# --- publishing queue --------------------------------------------------------------------------
SENT.clear()
due = note("gotov", "publish: 2026-10-12 10:00\nnetworks: [threads, vk, telegram]")
note("chernovik", "networks: [vk]")
note("zavtra", "publish: 2026-10-13 10:00\nnetworks: [vk]")
code, out = run(P, "list")
ok(code == 0 and "queued 2" in out and "drafts 1" in out and "chernovik" in out and "2026-10-12 10:00  threads vk telegram" in out,
   "queue separates scheduled posts from drafts")
code, out = run(P, "run", "--dry")
ok(code == 0 and out.count("would publish") == 3 and not sent("wall.post") and not TH, "run --dry shows the plan and sends nothing")
P.SEND = False
code, out = run(P, "run")
ok("sending disabled" in out and not sent("wall.post") and not TH, "nothing is sent without post_send: yes")
P.SEND = True
code, out = run(P, "run")
moved = V / "posts" / "published" / "gotov.md"
ok(code == 0 and out.count("published:") == 3 and moved.exists() and not due.exists(), "a post is published to three networks and moved to published/")
ok([p for p, _ in TH] == ["me/threads", "me/threads_publish"] * 2 and TH[0][1]["text"] == "First part."
   and TH[2][1].get("reply_to_id") == "th2" and "reply_to_id" not in TH[0][1], "Threads publishes continuation parts as replies")
ok(sent("wall.post")[0][2]["message"] == "First part.\n\nSecond part." and sent("wall.post")[0][2]["from_group"] == 1
   and sent("sendMessage")[0][2] == {"chat_id": "@kanal", "text": "First part.\n\nSecond part."}, "VK and Telegram combine parts into one post")
text = moved.read_text(encoding="utf-8")
ok("published_vk: https://vk.com/wall-77_501" in text and "published_telegram: https://t.me/kanal/12" in text
   and "published_threads: https://threads.test/th2" in text and text.rstrip().endswith("Second part."), "published URLs are recorded without changing the body")
n = len(SENT) + len(TH)
code, out = run(P, "run")
ok(code == 0 and len(SENT) + len(TH) == n and (V / "posts" / "zavtra.md").exists(), "a second run sends nothing and a future post waits")

SENT.clear()
late = note("opozdal", "publish: 2026-10-10 10:00\nnetworks: [vk]")
code, out = run(P, "run")
ok(code == 1 and "not publishing" in out and not sent("wall.post") and late.exists(), "a late post is not published automatically")
late.unlink()

SENT.clear()
BREAK["wall.post"] = S.ApiError("214: Access to adding post denied")
two = note("dva", "publish: 2026-10-12 09:00\nnetworks: [vk, telegram]")
code, out = run(P, "run")
ok(code == 1 and "VK rejected" in out and "published_telegram" in two.read_text(encoding="utf-8") and two.exists(),
   "one rejected network does not stop another and keeps the note queued")
BREAK.clear()
code, out = run(P, "run")
ok(code == 0 and len(sent("wall.post")) == 2 and len(sent("sendMessage")) == 1 and not two.exists(),
   "the next run retries only the rejected network")

SENT.clear()
BREAK["sendMessage"] = TimeoutError("timed out")
lost = note("tishina", "publish: 2026-10-12 09:30\nnetworks: [telegram]")
code, out = run(P, "run")
ok(code == 1 and "outcome unknown" in out and "post mark" in out, "a timeout after sending becomes an unknown outcome")
BREAK.clear()
code, out = run(P, "run")
ok(code == 1 and len(sent("sendMessage")) == 1 and lost.exists(), "an unknown outcome is never retried automatically")
code, out = run(P, "list")
ok("telegram?" in out and "outcome unknown" in out, "the queue displays an unknown outcome")
code, out = run(P, "mark", "tishina", "telegram", "https://t.me/kanal/40")
code2, _ = run(P, "run")
ok(code == 0 and code2 == 0 and len(sent("sendMessage")) == 1 and "published_telegram: https://t.me/kanal/40" in
   (V / "posts" / "published" / "tishina.md").read_text(encoding="utf-8"), "mark with a URL records publication without a retry")
lost = note("tishina2", "publish: 2026-10-12 09:40\nnetworks: [telegram]")
BREAK["sendMessage"] = ConnectionResetError("reset")
run(P, "run")
BREAK.clear()
run(P, "mark", "tishina2", "telegram", "no")
code, out = run(P, "run")
ok(code == 0 and len(sent("sendMessage")) == 3 and not lost.exists(), "mark no allows the next run to retry")
BREAK["sendMessage"] = urllib.error.URLError(OSError("Network is unreachable"))
off = note("net-seti", "publish: 2026-10-12 09:50\nnetworks: [telegram]")
code, out = run(P, "run")
BREAK.clear()
code2, _ = run(P, "run")
ok(code == 1 and "no connection" in out and code2 == 0 and not off.exists(), "a connection failure is retried on the next run")

TH.clear()
chain = note("chain", "publish: 2026-10-12 09:55\nnetworks: [threads]", "One.\n\n---\n\nTwo.\n\n---\n\nThree.")
real_post = T._post
T._post = lambda path, params, token: (_ for _ in ()).throw(RuntimeError("500: failure")) if params.get("text") == "Two." else real_post(path, params, token)
code, out = run(P, "run")
T._post = real_post
first_id = P.journal()["posts/chain.md"]["threads"]["parts"]
code2, out2 = run(P, "run")
texts = [p["text"] for path, p in TH if path == "me/threads"]
ok(code == 1 and len(first_id) == 1 and code2 == 0 and texts == ["One.", "Two.", "Three."]
   and [p.get("reply_to_id") for path, p in TH if path == "me/threads"][1] == first_id[0],
   "an interrupted Threads chain resumes without duplicating its first part")

SENT.clear()
(V / "pic.png").write_bytes(b"\x89PNG")
pic = note("with-image", "publish: 2026-10-12 10:00\nnetworks: [vk, telegram, instagram]\nimage: pic.png", "Caption.")
code, out = run(P, "check")
ok(code == 1 and "Instagram accepts an image only at a public URL" in out, "check refuses a local Instagram image")
code, out = run(P, "run")
ok(code == 1 and not sent("wall.post") and not sent("sendPhoto"), "a note with a validation problem is not sent anywhere")
pic.write_text(pic.read_text(encoding="utf-8").replace("image: pic.png", "image: https://img.test/a.png"), encoding="utf-8", newline='\n')
code, out = run(P, "run")
ok(code == 0 and sent("wall.post")[0][2].get("attachments") == "photo-77_9" and sent("upload.vk.test")[0][3]["photo"][1] == b"\x89PNG"
   and sent("sendPhoto")[0][2]["photo"] == "https://img.test/a.png"
   and [s for s in sent("me/media") if s[0] == "POST"][0][2]["image_url"] == "https://img.test/a.png"
   and "published_instagram: https://instagram.test/p/950" in (V / "posts" / "published" / "with-image.md").read_text(encoding="utf-8"),
   "a public image URL is delivered to VK, Telegram, and Instagram")
for name, front, body, want in (
        ("dlinnyy", "publish: 2026-10-12 10:00\nnetworks: [threads]", "x" * 501, "over 500 characters"),
        ("bez-seti", "publish: 2026-10-12 10:00", "text", "networks is missing"),
        ("ne-data", "publish: tomorrow morning\nnetworks: [vk]", "text", "is not a date and time"),
        ("chuzhaya", "publish: 2026-10-12 10:00\nnetworks: [facebook]", "text", "unknown network 'facebook'"),
        ("bez-foto", "publish: 2026-10-12 10:00\nnetworks: [instagram]", "text", "requires an image")):
    f = note(name, front, body)
    code, out = run(P, "check")
    ok(code == 1 and want in out, f"check catches: {want}")
    f.unlink()
(V / "conf" / "vk-token").unlink()
f = note("bez-klyucha", "publish: 2026-10-12 10:00\nnetworks: [vk]")
code, out = run(P, "check")
ok(code == 1 and "VK is not configured" in out, "check catches a network without a key")
f.unlink()

# --- named Threads account --------------------------------------------------------------------
TOKENS = []
real_post = T._post
T._post = lambda path, params, token: (TOKENS.append(token), real_post(path, params, token))[1]
acc = note("account", "publish: 2026-10-12 10:00\nnetworks: [threads]\naccount: lifeos", "A second-account post.")
code, out = run(P, "check")
ok(code == 1 and "Threads is not configured" in out and "threads-token-lifeos" in out,
   "a named account without its token reports the expected token file")
code, out = run(P, "run")
ok(code == 1 and not TOKENS and acc.exists(), "a named account never falls back to the main token")
(V / "conf" / "threads-token-lifeos").write_text("SECRET-lifeos\n", encoding="utf-8", newline='\n')
code, out = run(P, "list")
ok("threads@lifeos" in out, "the queue displays the target Threads account")
code, out = run(P, "run")
ok(code == 0 and TOKENS and set(TOKENS) == {"SECRET-lifeos"} and "account lifeos" in out
   and "published_threads:" in (V / "posts" / "published" / "account.md").read_text(encoding="utf-8"),
   "account: lifeos uses its own token and appears in output")
TOKENS.clear()
main = note("main", "publish: 2026-10-12 10:00\nnetworks: [threads]", "A main-account post.")
code, out = run(P, "run")
ok(code == 0 and set(TOKENS) == {"SECRET-threads-token"}, "a post without account uses the main token")
T._post = real_post
for name, front, want in (
        ("akk-vk", "publish: 2026-10-12 10:00\nnetworks: [threads, vk]\naccount: lifeos", "account applies only to Threads"),
        ("akk-imya", "publish: 2026-10-12 10:00\nnetworks: [threads]\naccount: Life OS", "use lowercase Latin letters")):
    f = note(name, front, "text")
    code, out = run(P, "check")
    ok(code == 1 and want in out, f"check catches: {want}")
    f.unlink()
ok(T.split_account(["--account", "lifeos", "fetch"]) == ("lifeos", ["fetch"])
   and T.split_account(["viral", "--account=lifeos"]) == ("lifeos", ["viral"]) and T.split_account(["check"]) == (None, ["check"]),
   "--account works before or after the command and with either syntax")
T.use("lifeos")
ok(T.TOKEN_FILE.endswith("threads-token-lifeos") and T.THREADS_STATE.endswith("threads-lifeos.json")
   and T.THREADS_PREV.endswith("threads-lifeos.prev.json") and Path(T.VIRAL_DIR).as_posix().endswith("threads/viral-lifeos"),
   "a named account has separate token, state, previous state, and viral folder")
T.use()
ok(T.TOKEN_FILE.endswith("threads-token") and T.THREADS_STATE.endswith("threads.json") and Path(T.VIRAL_DIR).as_posix().endswith("threads/viral"),
   "omitting the name restores the main account paths")

TH.clear()
SLEPT = []
T.time.sleep = SLEPT.append
karty = note("karty", "publish: 2026-10-12 10:00\nnetworks: [threads]",
             "Daily spread.\n![[major-18.jpg]]\n![[rw/swords-03.jpg|200]]\n\n---\n\nOne card: ![[major-18.jpg]]"
             "\n\n---\n\nPlain text.\n\n--- comment after 2 min\n\nLink: https://site.test/")
code, out = run(P, "run")
T.time.sleep = lambda s: None
boxes = [p for path, p in TH if path == "me/threads"]
items = [p for p in boxes if p.get("is_carousel_item")]
car = next((p for p in boxes if p.get("media_type") == "CAROUSEL"), {})
pub = [path for path, p in TH if path == "me/threads_publish"]
ok(code == 0 and [p["image_url"] for p in items] == ["https://cards.test/deck/rw/major-18.jpg", "https://cards.test/deck/rw/swords-03.jpg"]
   and car.get("text") == "Daily spread." and car.get("children", "").count(",") == 1 and len(pub) == 4,
   "multiple images become an ordered carousel and are removed from text")
one = next((p for p in boxes if p.get("text") == "One card:"), {})
ok(one.get("media_type") == "IMAGE" and one.get("image_url", "").endswith("/rw/major-18.jpg"), "one image creates an image post")
ok(all(any(b == box for b, _ in POLLS) for box in [f"box{i + 1}" for i, (path, p) in enumerate(TH) if path == "me/threads"
                                                   and p.get("media_type") in ("IMAGE", "CAROUSEL")])
   and 30 not in SLEPT[:1] and 5 in SLEPT, "an image publishes after FINISHED status without a blind delay")
last = boxes[-1]
pub_ids = [f"th{i + 1}" for i, (path, p) in enumerate(TH) if path == "me/threads_publish"]
plain = next((p for p in boxes if p.get("text") == "Plain text."), {})
ok(last.get("text") == "Link: https://site.test/" and 120 in SLEPT and last.get("reply_to_id") == pub_ids[0]
   and plain.get("reply_to_id") == pub_ids[1],
   "a comment after two minutes waits 120 seconds before its part")
for name, body, want in (
        ("blocked", "Card: ![[major-13.jpg]]", "post_media_deny"),
        ("webp", "![[card.webp]] text", "accepts JPEG/PNG images and MP4/MOV videos"),
        ("avi", "![[film.avi]] text", "accepts JPEG/PNG images and MP4/MOV videos"),
        ("many", " ".join(["![[major-18.jpg]]"] * 15 + ["![[rolik.mp4]]"] * 6) + " text", "more than 20 media items"),
        ("outside", "![[files/other.jpg]] text", "is outside"),
        ("missing", "![[missing.jpg]] text", "file not found"),
        ("slow", "One.\n\n--- after 20 min\n\nTwo.", "delay is over")):
    f = note(name, "publish: 2026-10-12 10:00\nnetworks: [threads]", body)
    code, out = run(P, "list")
    ok(want in out, f"validation problem: {want}")
    f.unlink()
f = note("vk-image", "publish: 2026-10-12 10:00\nnetworks: [threads, vk]", "![[major-18.jpg]] text")
code, out = run(P, "list")
ok("only for Threads" in out, "inline media with another network is refused")
f.unlink()
P._reachable = lambda url: not url.endswith("swords-03.jpg")
f = note("reachable", "publish: 2026-10-13 10:00\nnetworks: [threads]", "![[major-18.jpg]] ![[swords-03.jpg]] text")
code, out = run(P, "check")
code2, out2 = run(P, "list")
ok(code == 1 and "file is not reachable: https://cards.test/deck/rw/swords-03.jpg" in out and "major-18" not in out.split("file is not reachable")[-1]
   and "file is not reachable" not in out2, "check verifies public media reachability while list stays offline")
f.unlink()

# --- Threads video -----------------------------------------------------------------------------


def video_run(name, body, status=None):
    """Run one video post and return requests, polling, output, and journal state."""
    TH.clear(), POLLS.clear(), STATUS.clear()
    STATUS.update(status or {})
    slept = []
    T.time.sleep = slept.append
    f = note(name, "publish: 2026-10-12 10:00\nnetworks: [threads]", body)
    code, out = run(P, "run")
    T.time.sleep = lambda s: None
    return f, code, out, slept, (P.journal().get(f"posts/{name}.md") or {}).get("threads") or {}


f, code, out, slept, entry = video_run("video", "How I make a spread: ![[rolik.mp4]]")
box = next((p for path, p in TH if path == "me/threads"), {})
pub_at = next(i for i, (path, _) in enumerate(TH) if path == "me/threads_publish")
ok(code == 0 and box.get("media_type") == "VIDEO" and box.get("video_url") == "https://cards.test/deck/rw/rolik.mp4"
   and "image_url" not in box and box.get("text") == "How I make a spread:", "one video creates a VIDEO post with video_url")
ok(POLLS and POLLS[-1] == ("box1", pub_at) and slept[0] == T.STATUS_POLL_S["VIDEO"][0],
   "video publishes only after FINISHED and first polls after 30 seconds")

f, code, out, slept, entry = video_run("video-carousel", "Deck: ![[major-18.jpg]] ![[klip.MOV]] ![[swords-03.jpg]]")
boxes = [(f"box{i + 1}", p) for i, (path, p) in enumerate(TH) if path == "me/threads"]
items = [p for _, p in boxes if p.get("is_carousel_item")]
car_i = next(i for i, (_, p) in enumerate(boxes) if p.get("media_type") == "CAROUSEL")
polled = [b for b, _ in POLLS]
ok(code == 0 and [p["media_type"] for p in items] == ["IMAGE", "VIDEO", "IMAGE"]
   and items[1].get("video_url", "").endswith("/rw/klip.MOV") and all(p.get("is_carousel_item") == "true" for p in items)
   and boxes[car_i][1].get("children") == "box1,box2,box3", "a mixed carousel preserves IMAGE and VIDEO order")
ok(set(polled[:3]) == {"box1", "box2", "box3"} and all(n <= 3 for _, n in POLLS[:3]) and polled[-1] == boxes[car_i][0]
   and slept[0] == T.STATUS_POLL_S["VIDEO"][0], "a video carousel waits for each child and then itself")

STATUS_IN = {"status": "IN_PROGRESS"}
f, code, out, slept, entry = video_run("video-wait", "Video: ![[rolik.mp4]]", {"box1": [STATUS_IN, OSError("connection interrupted"), STATUS_IN]})
ok(code == 0 and len(POLLS) == 4 and any(path == "me/threads_publish" for path, _ in TH),
   "polling survives a transient failure and publishes when processing finishes")

f, code, out, slept, entry = video_run("video-error", "Video: ![[rolik.mp4]]",
                                       {"box1": {"status": "ERROR", "error_message": "FAILED_PROCESSING_VIDEO"}})
ok(code == 1 and "FAILED_PROCESSING_VIDEO" in out and "H264" in out and "rejected" in out
   and not any(path == "me/threads_publish" for path, _ in TH) and "unknown" not in entry and entry.get("error"),
   "ERROR status is a retryable rejection, not an unknown outcome")
STATUS.clear()
code, out = run(P, "run")
ok(code == 0 and "published_threads:" in (V / "posts" / "published" / "video-error.md").read_text(encoding="utf-8"),
   "the next run retries after an ERROR status")

f, code, out, slept, entry = video_run("video-timeout", "Video: ![[rolik.mp4]]", {"*": STATUS_IN})
ok(code == 1 and "did not process the video within 10 minutes" in out and sum(slept) == T.STATUS_POLL_S["VIDEO"][2]
   and not any(path == "me/threads_publish" for path, _ in TH) and "unknown" not in entry,
   "a ten-minute processing timeout is retryable and does not publish")
f.unlink()

f, code, out, slept, entry = video_run("video-already", "Video: ![[rolik.mp4]]", {"box1": {"status": "PUBLISHED"}})
ok(code == 1 and entry.get("unknown") and "outcome unknown" in out and not any(path == "me/threads_publish" for path, _ in TH),
   "an unexpectedly published container becomes an unknown outcome")
f.unlink()

real_url = P.MEDIA_URL
P.MEDIA_URL = ""
f = note("video-no-url", "publish: 2026-10-12 10:00\nnetworks: [threads]", "![[rolik.mp4]] text")
code, out = run(P, "list")
ok("rolik.mp4: Threads needs a public URL" in out and "post_media_url" in out, "video without post_media_url is refused")
P.MEDIA_URL = real_url
f.unlink()
for name, size, want in (("huge.mp4", (1 << 30) + 1, "videos up to 1 GB"), ("large.png", (8 << 20) + 1, "images up to 8 MB")):
    big = V / "files" / "deck" / name
    with open(big, "wb") as fh:
        fh.truncate(size)       # sparse file; consumes no matching disk space
    f = note("size", "publish: 2026-10-12 10:00\nnetworks: [threads]", f"![[{name}]] text")
    code, out = run(P, "list")
    ok(want in out, f"validation problem: {want}")
    f.unlink(), big.unlink()


# The key may live in the vault's .env instead of a CONF file; a CONF file wins.
tok = V / "conf" / "telegram-post-token"
saved = tok.read_text(encoding="utf-8") if tok.exists() else None
if tok.exists():
    tok.unlink()
(V / ".env").write_text('export TELEGRAM_POST_TOKEN="FROM-DOTENV"\n', encoding="utf-8", newline='\n')
ok(S._token("telegram") == "FROM-DOTENV", "token from the vault's .env when there is no CONF file")
tok.write_text("FROM-CONF", encoding="utf-8", newline='\n')
ok(S._token("telegram") == "FROM-CONF", "a CONF file wins over the vault's .env")
(V / ".env").unlink()
tok.unlink()
try:
    S._token("telegram")
    ok(False, "no key anywhere is refused")
except SystemExit as e:
    ok("TELEGRAM_POST_TOKEN" in str(e), "no key anywhere is refused and names the .env variable")
if saved is not None:
    tok.write_text(saved, encoding="utf-8", newline='\n')

print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else str(COUNT[0]) + ' checks passed'}")
sys.exit(1 if FAILS else 0)
