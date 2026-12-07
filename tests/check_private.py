"""Refuse private installation markers and names in files intended for distribution."""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", "__pycache__", ".autoposter"}
SKIP_FILES = {Path(__file__).resolve()}
GENERIC = re.compile(r"/Users/[A-Za-z]|/home/[a-z]|C:\\Users\\[A-Za-z]")
# The owner's own private words live outside the repository, so the list itself never ships.
WORDS = Path(os.environ.get("AUTOPOSTER_PRIVATE_WORDS", Path.home() / ".config" / "autoposter" / "private-words"))
FIXED = []
if WORDS.is_file():
    for raw in WORDS.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if raw and not raw.startswith("#"):
            FIXED.append(re.compile(raw, re.I))
else:
    print(f"private-data check: no private word list at {WORDS}; only generic markers are checked")


def files():
    for item in ROOT.rglob("*"):
        if item.is_file() and item.resolve() not in SKIP_FILES and not any(part in SKIP for part in item.parts):
            yield item


patterns = []
for vault in filter(None, os.environ.get("AUTOPOSTER_NAMES", "").split(os.pathsep)):
    for folder in ("personalities", "contacts"):
        for note in Path(vault, folder).glob("*.md") if Path(vault, folder).is_dir() else []:
            if note.stem.startswith("_"):
                continue
            for word in note.stem.split():
                if len(word) >= 4 and word[0].isupper() and word.isalpha():
                    patterns.append(re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.I))

failed = 0
for filename in files():
    try:
        text = filename.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    for number, line in enumerate(text.splitlines(), 1):
        if GENERIC.search(line) or any(pattern.search(line) for pattern in FIXED + patterns):
            print(f"private marker: {filename.relative_to(ROOT)}:{number}", file=sys.stderr)
            failed += 1

print(f"private-data check: {failed} finding(s)")
raise SystemExit(1 if failed else 0)
