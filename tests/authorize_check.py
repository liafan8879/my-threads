#!/usr/bin/env python3
"""Check threads authorize with Meta faked: the code flow, the state guard, and the refusal outside a terminal."""

import io
import json
import os
import sys
import tempfile
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
failed = 0


def ok(condition, label):
    global failed
    print(("  ✓ " if condition else "  ✗ ") + label)
    failed += not condition


tmp = tempfile.mkdtemp(prefix="autoposter-authorize-check-")
Path(tmp, "autoposter.yaml").write_text("threads_app_id: 123\nthreads_redirect_uri: https://localhost/\n", encoding="utf-8")
keys = Path(tmp, ".autoposter", "keys")
keys.mkdir(parents=True)
(keys / "threads-app-secret").write_text("app-secret\n", encoding="utf-8")
os.chdir(tmp)
os.environ.pop("THREADS_TOKEN", None)
sys.path.insert(0, str(ROOT / "autoposter"))
sys.path.insert(0, str(ROOT / "autoposter" / "publish"))
import threads  # noqa: E402

calls = []


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(req, timeout=None, context=None):
    url = req if isinstance(req, str) else req.full_url
    body = req.data.decode() if not isinstance(req, str) and req.data else ""
    calls.append((url, body))
    if "/oauth/access_token" in url:
        return Response(json.dumps({"access_token": "short-token"}).encode())
    if "th_exchange_token" in url:
        return Response(json.dumps({"access_token": "long-token", "expires_in": 5184000}).encode())
    if "/me?" in url:
        return Response(json.dumps({"id": "1", "username": "tester"}).encode())
    return Response(json.dumps({"data": {}}).encode())


threads.urllib.request.urlopen = fake_urlopen
printed = []


class Tty(io.StringIO):
    def isatty(self):
        return True


def run():
    calls.clear()
    out = Tty()
    stdin, stdout = sys.stdin, sys.stdout
    sys.stdin, sys.stdout = Tty(), out
    try:
        threads.authorize()
        return 0, out.getvalue()
    except SystemExit as e:
        return e.code, out.getvalue()
    finally:
        sys.stdin, sys.stdout = stdin, stdout


import webbrowser  # noqa: E402
webbrowser.open = lambda url: printed.append(url)

def smart_input(prompt=""):
    # The state is random: take it from the address that was opened, as the browser would return it.
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(printed[-1]).query)["state"][0]
    return f"https://localhost/?code=abc&state={state}#_"


threads.input = smart_input
code, out = run()
token = (keys / "threads-token").read_text().strip() if (keys / "threads-token").exists() else ""
query = urllib.parse.parse_qs(urllib.parse.urlsplit(printed[-1]).query)
ok(code == 0 and token == "long-token", "the code becomes a long-lived token saved to the keys folder")
ok(query["client_id"] == ["123"] and "threads_content_publish" in query["scope"][0], "the address asks for the app's scopes")
ok(any("grant_type=authorization_code" in b and "client_secret=app-secret" in b for _, b in calls),
   "the code is exchanged with the app secret, not through the address bar")
ok("app-secret" not in out and "long-token" not in out, "neither the secret nor the token is printed")

threads.input = lambda prompt="": "https://localhost/?code=abc&state=forged"
(keys / "threads-token").unlink()
code, out = run()
ok(code and "state" in str(code) and not (keys / "threads-token").exists(), "a foreign state is refused, nothing saved")

stdin = sys.stdin
sys.stdin = io.StringIO()
try:
    threads.authorize()
    refused = False
except SystemExit as e:
    refused = "interactive" in str(e)
finally:
    sys.stdin = stdin
ok(refused, "outside a terminal (as with --json) it refuses instead of waiting for input")

# A newcomer with no config: the app ID and the secret are asked in the terminal and kept in the keys folder.
threads.cfg.pop("threads_app_id", None)
(keys / "threads-app-secret").unlink()
answers = iter(["321"])
threads.input = lambda prompt="": next(answers, None) or smart_input()
import getpass  # noqa: E402
getpass.getpass = lambda prompt="": "typed-secret"
code, out = run()
ok(code == 0 and (keys / "threads-app-id").read_text().strip() == "321"
   and (keys / "threads-app-secret").read_text().strip() == "typed-secret"
   and urllib.parse.parse_qs(urllib.parse.urlsplit(printed[-1]).query)["client_id"] == ["321"],
   "without a config it asks for the app ID and secret and saves them to the keys folder")
ok("typed-secret" not in out, "the typed secret is not printed")

threads.input = smart_input  # only the address is asked
getpass.getpass = lambda prompt="": (_ for _ in ()).throw(AssertionError("secret asked again"))
code, out = run()
ok(code == 0, "the next run asks nothing more")
getpass.getpass = lambda prompt="": "typed-secret"


def refused_urlopen(req, timeout=None, context=None):
    url = req if isinstance(req, str) else req.full_url
    if "/oauth/access_token" in url:
        raise threads.urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b'{"error":"invalid client secret"}'))
    return fake_urlopen(req, timeout, context)


threads.urllib.request.urlopen = refused_urlopen
(keys / "threads-app-id").unlink()
(keys / "threads-app-secret").unlink()
answers = iter(["321"])
threads.input = lambda prompt="": next(answers, None) or smart_input()
try:
    run()
    forgot = False
except RuntimeError as e:
    forgot = "forgotten" in str(e)
ok(forgot and not (keys / "threads-app-id").exists() and not (keys / "threads-app-secret").exists(),
   "when Meta refuses, the values typed this run are forgotten so the next run asks again")

print(f"authorize: {'all passed' if not failed else f'{failed} failed'}")
raise SystemExit(1 if failed else 0)
