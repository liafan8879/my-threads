#!/usr/bin/env python3
"""CLI envelope, English output, config hints, and Life OS compatibility."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
failed = 0


def ok(value, label):
    global failed
    print(("ok  " if value else "FAIL") + " " + label)
    failed += not value


def script(code, storage, lifeos=False):
    env = dict(os.environ, PYTHONPATH=str(ROOT), AUTOPOSTER_ROOT=str(storage))
    env.pop("AUTOPOSTER_ALL_NETWORKS", None)
    if lifeos:
        env.update(AUTOPOSTER_CONFIG="lifeos.yaml", AUTOPOSTER_LIFEOS="1")
    return subprocess.run([PYTHON, "-c", code], capture_output=True, text=True, encoding="utf-8", env=env)


with tempfile.TemporaryDirectory(prefix="autoposter-cli-check-") as tmp:
    storage = Path(tmp)
    (storage / "posts").mkdir()
    (storage / "autoposter.yaml").write_text("posts: posts\npost_send: no\n", encoding="utf-8")

    result = script(
        "import autoposter.__main__ as m; "
        "m._invoke=lambda command,args: (print('kept'), (_ for _ in ()).throw(ValueError('boom')))[1]; "
        "raise SystemExit(m.main(['post','--json']))",
        storage,
    )
    payload = json.loads(result.stdout)
    ok(result.returncode == 1 and payload["output"] == "kept" and "ValueError: boom" in payload["error"],
       "--json keeps output and returns a traceback for an unexpected exception")

    result = script("import autoposter.__main__ as m; m._invoke=lambda command,args: 7; raise SystemExit(m.main(['post']))", storage)
    ok(result.returncode == 7, "plain CLI returns a module's non-zero exit code")

    result = subprocess.run([str(ROOT / "bin" / "autoposter"), "post", "list"], cwd=storage,
                            capture_output=True, text=True, encoding="utf-8")
    ok("sending disabled" in result.stdout and "autoposter.yaml" in result.stdout,
       "standalone output is English by default and names its config")

    # This release ships Threads only; VK, Telegram and Instagram stay in the code, switched off.
    result = script("import autoposter.__main__ as m; raise SystemExit(m.main(['--help']))", storage)
    ok("social" not in result.stdout and "VK" not in result.stdout, "help names no hidden network")
    result = script("import autoposter.__main__ as m; raise SystemExit(m.main(['social', 'check', '--json']))", storage)
    ok(result.returncode == 2 and "not in this release" in json.loads(result.stdout)["error"],
       "social is refused as not in this release")
    (storage / "posts" / "vk.md").write_text("---\npublish: 2030-01-15 10:00\nnetworks: [vk]\napproved: yes\n---\n\nText.\n",
                                              encoding="utf-8")
    result = script("import autoposter._path; import post; post.queue()", storage)
    ok("not in this release: vk" in result.stdout, "a post for a hidden network is flagged, not sent")
    result = script("import autoposter.__main__ as m; raise SystemExit(m.main(['feedback', 'instagram']))", storage)
    ok("not in this release" in result.stderr, "feedback refuses a hidden network")
    (storage / "posts" / "vk.md").unlink()

with tempfile.TemporaryDirectory(prefix="autoposter-lifeos-check-") as tmp:
    storage = Path(tmp)
    (storage / "posts").mkdir()
    (storage / "lifeos.yaml").write_text("posts: posts\npost_send: no\n", encoding="utf-8")
    result = script(
        "import json; from autoposter import paths; "
        "print(json.dumps({k: paths.cfg.get(k) for k in ('approval_mode','allow_high_frequency','allow_link_every_post')}))",
        storage, lifeos=True,
    )
    settings = json.loads(result.stdout)
    ok(settings == {"approval_mode": "publish_field", "allow_high_frequency": "yes", "allow_link_every_post": "yes"},
       "Life OS preserves pre-extraction approval, interval, and repeated-link behaviour")
    result = script("import autoposter._path; import post; post.queue()", storage, lifeos=True)
    ok("lifeos.yaml" in result.stdout and "autoposter.yaml" not in result.stdout and "sending disabled" in result.stdout
       and "WARNING" not in result.stdout,
       "Life OS output is English, names lifeos.yaml, and hides compatibility warnings")
    result = script("import autoposter.__main__ as m; raise SystemExit(m.main(['--help']))", storage, lifeos=True)
    ok("social" in result.stdout, "Life OS keeps VK, Telegram and Instagram")

raise SystemExit(1 if failed else 0)
