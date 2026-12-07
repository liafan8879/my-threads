"""Make the standalone command modules importable when executed as scripts."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PUBLISH = ROOT / "publish"
for folder in (ROOT, PUBLISH):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
