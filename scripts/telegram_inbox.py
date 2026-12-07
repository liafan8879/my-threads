#!/usr/bin/env python3
"""Collect the owner's messages to the bot (edited threads) into inbox/ and confirm each one.

Only messages from OWNER_ID are kept; anyone else who writes to the bot is ignored.
A reply to a bot message keeps the original text next to the edit, so the edit can be matched to its thread."""
import datetime
import json
import os
import pathlib
import urllib.parse
import urllib.request

TOKEN = os.environ["TOKEN"]
OWNER_ID = int(os.environ["CHAT"])
INBOX = pathlib.Path("inbox")
OFFSET = INBOX / ".offset"
MSK = datetime.timezone(datetime.timedelta(hours=3))


def api(method, **params):
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/{method}", data=data, timeout=30) as r:
        return json.load(r)


def main():
    INBOX.mkdir(exist_ok=True)
    offset = int(OFFSET.read_text().strip()) if OFFSET.exists() else 0
    updates = api("getUpdates", offset=offset, timeout=0, allowed_updates='["message"]').get("result", [])
    saved = 0
    for update in updates:
        offset = max(offset, update["update_id"] + 1)
        message = update.get("message") or {}
        if (message.get("from") or {}).get("id") != OWNER_ID:
            continue
        text = message.get("text") or message.get("caption") or ""
        if not text.strip() or text.strip().startswith("/"):
            continue
        when = datetime.datetime.fromtimestamp(message["date"], MSK)
        original = (message.get("reply_to_message") or {}).get("text") or ""
        block = [f"## {when:%Y-%m-%d %H:%M}", ""]
        if original:
            block += ["### Было", "", original.strip(), ""]
        block += ["### Стало" if original else "### Сообщение", "", text.strip(), "", "---", ""]
        day_file = INBOX / f"{when:%Y-%m-%d}.md"
        with day_file.open("a", encoding="utf-8") as f:
            f.write("\n".join(block) + "\n")
        api("sendMessage", chat_id=OWNER_ID, reply_to_message_id=message["message_id"],
            text="Принято ✅" + ("" if original else " (без ответа на тред — сохраню как отдельную заметку)"))
        saved += 1
    OFFSET.write_text(f"{offset}\n")
    print(f"saved {saved} message(s)")


if __name__ == "__main__":
    main()
