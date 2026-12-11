#!/usr/bin/env python3
"""Send Threads radar digests from radar/ to the owner's Telegram.

A line containing only @@@ starts a new message. Nothing is recorded in sent/, so reactions to
radar messages never get mixed up with the thread bank that ideas/ delivers."""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

TOKEN = os.environ["TOKEN"]
CHAT = os.environ["CHAT"]


def send(text):
    data = urllib.parse.urlencode(
        {"chat_id": CHAT, "text": text[:4000], "disable_web_page_preview": "true"}
    ).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30) as r:
        return json.load(r)["result"]["message_id"]


def main(paths):
    for path in paths:
        if not os.path.isfile(path) or os.path.basename(path).lower() == "readme.md":
            continue
        with open(path, encoding="utf-8") as f:
            parts = [p.strip() for p in f.read().split("\n@@@\n")]
        count = 0
        for part in parts:
            if part and part != "@@@":
                send(part)
                count += 1
                time.sleep(1.2)  # Telegram allows about one message per second in a chat
        print(f"{path}: {count} message(s)")


if __name__ == "__main__":
    main(sys.argv[1:])
