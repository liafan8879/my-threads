#!/usr/bin/env python3
"""Send files from ideas/ to the owner's Telegram: a line containing only @@@ starts a new message.

Each sent message is recorded in sent/<file name>.json (message_id and text), so a later reaction
or reply to that message can be matched to its thread."""
import json
import os
import pathlib
import sys
import time
import urllib.parse
import urllib.request

TOKEN = os.environ["TOKEN"]
CHAT = os.environ["CHAT"]
SENT = pathlib.Path("sent")


def send(text):
    data = urllib.parse.urlencode({"chat_id": CHAT, "text": text[:4000]}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30) as r:
        return json.load(r)["result"]["message_id"]


def main(paths):
    SENT.mkdir(exist_ok=True)
    for path in paths:
        if not os.path.isfile(path) or os.path.basename(path).lower() == "readme.md":
            continue
        with open(path, encoding="utf-8") as f:
            parts = [p.strip() for p in f.read().split("\n@@@\n")]
        record = []
        for part in parts:
            if part and part != "@@@":
                record.append({"message_id": send(part), "file": path, "text": part})
                time.sleep(1.2)  # Telegram allows about one message per second in a chat
        out = SENT / (pathlib.Path(path).stem + ".json")
        old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []
        out.write_text(json.dumps(old + record, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{path}: {len(record)} message(s)")


if __name__ == "__main__":
    main(sys.argv[1:])
