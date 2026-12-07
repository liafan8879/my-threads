"""Command-line entry point with a stable JSON envelope."""

import contextlib
import io
import json
import os
import sys
import traceback

from . import _path  # noqa: F401
import networks  # noqa: E402


def _social():
    return any(n != "threads" for n in networks.enabled())


COMMANDS = {"post", "threads", "social", "feedback"} if _social() else {"post", "threads", "feedback"}


def _help():
    social = "social     VK, Telegram channel, and Instagram publishing and statistics\n" if _social() else ""
    return f"""usage: autoposter <{'|'.join(c for c in ('post', 'threads', 'social', 'feedback') if c in COMMANDS)}> [arguments] [--json]

post       approval-first queue: list, check, run --dry-run, mark
threads    Threads publishing and statistics
{social}feedback   build a per-network brief for the model's next draft batch

Run this command inside a folder containing autoposter.yaml.
"""


def _invoke(command, args):
    if command == "post":
        import post as module
    elif command == "threads":
        import threads as module
    elif command == "social":
        import social as module
    else:
        from . import feedback as module
    args = ["--dry" if item == "--dry-run" else item for item in args]
    return module.main(args)


def _utf8_streams():
    # Windows writes redirected output in the ANSI code page; callers such as Life OS read UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv=None):
    _utf8_streams()
    args = list(sys.argv[1:] if argv is None else argv)
    json_mode = "--json" in args
    args = [item for item in args if item != "--json"]
    if not args or args[0] in ("-h", "--help"):
        if json_mode:
            print(json.dumps({"ok": True, "help": _help()}))
        else:
            print(_help())
        return 0
    command = args.pop(0)
    if command not in COMMANDS:
        message = (networks.not_in_release("VK, Telegram and Instagram") if command == "social"
                   else f"unknown command: {command}")
        if json_mode:
            print(json.dumps({"ok": False, "error": message, "hint": _help()}))
        else:
            print(f"error: {message}\n{_help()}", file=sys.stderr)
        return 2
    if not json_mode:
        result = _invoke(command, args)
        return result if isinstance(result, int) else 0
    stdout, stderr = io.StringIO(), io.StringIO()
    code = 0
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = _invoke(command, args)
            code = result if isinstance(result, int) else 0
    except SystemExit as error:
        code = error.code if isinstance(error.code, int) else 1
        if error.code and not isinstance(error.code, int):
            stderr.write(str(error.code) + "\n")
    except Exception:  # keep successful output and make the failure machine-readable
        code = 1
        traceback.print_exc(file=stderr)
    payload = {
        "ok": code == 0,
        "command": command,
        "output": stdout.getvalue().rstrip(),
        "error": stderr.getvalue().rstrip(),
        "exit_code": code,
    }
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
