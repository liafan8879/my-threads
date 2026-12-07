#!/usr/bin/env python3
"""Check explicit and inferred content-language instructions in model briefs."""

import json
import os
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
failed = 0


def check(config, expected, label):
    global failed
    with tempfile.TemporaryDirectory(prefix="autoposter-feedback-check-") as tmp:
        storage = Path(tmp)
        (storage / "autoposter.yaml").write_text(config, encoding="utf-8")
        state = storage / ".autoposter" / "state"
        state.mkdir(parents=True)
        published = storage / "posts" / "published"
        published.mkdir(parents=True)
        (published / "example.md").write_text(
            "---\nlanguage: en\npublished_threads: https://threads.test/one\n---\nA post.\n", encoding="utf-8"
        )
        (state / "threads.json").write_text(
            json.dumps({"fetched": "2030-01-01 10:00", "posts": [
                {"text": "A post", "permalink": "https://threads.test/one", "stats": {"views": 10}},
                {"text": "Another post", "language": "en", "stats": {"views": 30}},
            ]}),
            encoding="utf-8",
        )
        env = dict(os.environ, AUTOPOSTER_ROOT=str(storage))
        result = subprocess.run(
            [str(ROOT / "bin" / "autoposter"), "feedback", "threads"],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )
        brief = (state / "model" / "threads.md").read_text(encoding="utf-8") if result.returncode == 0 else ""
        passed = expected in brief
        print(("ok  " if passed else "FAIL") + " " + label)
        failed += not passed


check("content_language: [en, es]\n", "Write each draft in one of these content languages: en, es.",
      "a configured language list is explicit")
check("content_language: en\n", "en: 2 posts · median views 20",
      "feedback groups explicit and published-note statistics by post language")
check("", "Infer the draft language from the account profile and previous posts",
      "a missing content_language is inferred from account evidence")

raise SystemExit(1 if failed else 0)
