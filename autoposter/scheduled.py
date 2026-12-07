"""Entry point for schedulers that have no console: append the queue's output to .autoposter/scheduler.log.

Task Scheduler on Windows starts it with the venv's pythonw.exe, so no window flashes every few minutes:
``pythonw.exe -m autoposter.scheduled post run`` with the storage folder as the working directory.
"""

import sys
import time
import traceback
from pathlib import Path


def main():
    log_dir = Path.cwd() / ".autoposter"
    log_dir.mkdir(exist_ok=True)
    with open(log_dir / "scheduler.log", "a", encoding="utf-8", newline="\n") as log:
        sys.stdout = sys.stderr = log
        print(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} autoposter {' '.join(sys.argv[1:])}")
        try:
            from .__main__ import main as run
            code = run(sys.argv[1:])
        except SystemExit as error:
            code = error.code if isinstance(error.code, int) else 1
            if error.code and not isinstance(error.code, int):
                print(error.code)
        except Exception:
            traceback.print_exc()
            code = 1
        print(f"exit {code}")
        log.flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
