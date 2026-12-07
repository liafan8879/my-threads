"""Standalone storage and configuration paths.

The command locates ``autoposter.yaml`` in the current directory or above it.
Secrets live outside the tracked template in ``.autoposter/keys`` by default.
"""

import os
import re
import sys
from pathlib import Path

CONFIG_NAME = os.environ.get("AUTOPOSTER_CONFIG", "autoposter.yaml")


def _parse(text):
    """Parse the flat YAML subset used by the config and post frontmatter."""
    out = {}
    for line in text.splitlines():
        line = re.sub(r"\s+#.*$", "", line).rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        match = re.match(r"^([A-Za-z_]\w*):\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value.startswith("[") and value.endswith("]"):
            out[key] = [item.strip().strip("\"'") for item in value[1:-1].split(",") if item.strip()]
        else:
            out[key] = value.strip("\"'")
    return out


def _find_root():
    given = os.environ.get("AUTOPOSTER_ROOT")
    if given:
        root = Path(given).expanduser().resolve()
        if not (root / CONFIG_NAME).is_file():
            raise SystemExit(f"AUTOPOSTER_ROOT={root}: {CONFIG_NAME} is missing")
        return root
    here = Path.cwd().resolve()
    for folder in (here, *here.parents):
        if (folder / CONFIG_NAME).is_file():
            return folder
    raise SystemExit(
        f"Autoposter storage not found: run from a folder containing {CONFIG_NAME} "
        "or set AUTOPOSTER_ROOT"
    )


VAULT = _find_root()
CONFIG = VAULT / CONFIG_NAME
cfg = _parse(CONFIG.read_text(encoding="utf-8"))
if os.environ.get("AUTOPOSTER_LIFEOS") == "1":
    cfg.setdefault("approval_mode", "publish_field")
    # These checks did not exist in Life OS before the queue was extracted.
    # Keep the old vault behaviour unless its owner opts into either guard.
    if "allow_high_frequency" not in cfg:
        cfg["allow_high_frequency"] = "yes"
        cfg["_compat_high_frequency"] = "yes"
    if "allow_link_every_post" not in cfg:
        cfg["allow_link_every_post"] = "yes"
        cfg["_compat_link_every_post"] = "yes"


def path(key, default=None):
    value = cfg.get(key, default)
    if value is None:
        raise SystemExit(f"{CONFIG} has no '{key}' path")
    value = value[0] if isinstance(value, list) else value
    target = Path(os.path.expanduser(str(value)))
    return (target if target.is_absolute() else VAULT / target).resolve()


STATE = path("state", ".autoposter/state")
CONF = Path(os.path.expanduser(os.environ.get("AUTOPOSTER_CONF", str(path("keys_dir", ".autoposter/keys")))))


def vault_env():
    out = {}
    keys_file = CONF / "keys.env"
    if keys_file.is_file():
        for line in keys_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip().strip("\"'")
    env = VAULT / ".env"
    if not env.is_file():
        return out
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip("\"'")
    return out


def lst(key, default=()):
    value = cfg.get(key, list(default))
    return value if isinstance(value, list) else [value] if value else []
