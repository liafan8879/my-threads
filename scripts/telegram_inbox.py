#!/usr/bin/env python3
"""Collect the owner's answers to the bot into inbox/ and confirm each one.

- A reply to a thread message with new text is an edit: saved as «Было / Стало».
- A 👌 (or 👍) reaction on a thread message is an approval without edits: saved as «Согласовано».
- A message that is not a reply is saved as a separate note.
Only updates from OWNER_ID are kept; anyone else who writes to the bot is ignored."""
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
SENT = pathlib.Path("sent")
MSK = datetime.timezone(datetime.timedelta(hours=3))
APPROVE = {"👌", "👍"}


def api(method, **params):
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/{method}", data=data, timeout=30) as r:
        return json.load(r)


def sent_texts():
    found = {}
    for f in SENT.glob("*.json") if SENT.is_dir() else []:
        for item in json.loads(f.read_text(encoding="utf-8")):
            found[item["message_id"]] = item["text"]
    return found


def write(when, block):
    day_file = INBOX / f"{when:%Y-%m-%d}.md"
    with day_file.open("a", encoding="utf-8") as f:
        f.write("\n".join([f"## {when:%Y-%m-%d %H:%M}", ""] + block + ["", "---", ""]) + "\n")


def main():
    INBOX.mkdir(exist_ok=True)
    offset = int(OFFSET.read_text().strip()) if OFFSET.exists() else 0
    updates = api("getUpdates", offset=offset, timeout=0,
                  allowed_updates='["message","message_reaction"]').get("result", [])
    texts = sent_texts()
    saved = 0
    for update in updates:
        offset = max(offset, update["update_id"] + 1)
        reaction = update.get("message_reaction")
        if reaction:
            if (reaction.get("user") or {}).get("id") != OWNER_ID:
                continue
            emojis = {r.get("emoji") for r in reaction.get("new_reaction", []) if r.get("type") == "emoji"}
            if not emojis & APPROVE:
                continue
            when = datetime.datetime.fromtimestamp(reaction["date"], MSK)
            original = texts.get(reaction["message_id"])
            if not original:
                continue  # not one of the thread messages
            write(when, ["### Согласовано 👌", "", original.strip()])
            saved += 1
            continue
        message = update.get("message") or {}
        if (message.get("from") or {}).get("id") != OWNER_ID:
            continue
        text = message.get("text") or message.get("caption") or ""
        if not text.strip() or text.strip().startswith("/"):
            continue
        when = datetime.datetime.fromtimestamp(message["date"], MSK)
        original = (message.get("reply_to_message") or {}).get("text") or ""
        block = (["### Было", "", original.strip(), "", "### Стало", "", text.strip()] if original
                 else ["### Сообщение", "", text.strip()])
        write(when, block)
        api("sendMessage", chat_id=OWNER_ID, reply_to_message_id=message["message_id"],
            text="Принято ✅" + ("" if original else " (без ответа на тред — сохраню как отдельную заметку)"))
        saved += 1
    OFFSET.write_text(f"{offset}\n")
    print(f"saved {saved} update(s)")


if __name__ == "__main__":
    main()
