"""Small persistent app settings in ~/.config/g502-hub/settings.json."""

import json
import os
from pathlib import Path

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "g502-hub" / "settings.json"


def _read():
    """What the file says: nothing if there's none or it's damaged. OSError if it can't be read."""
    try:
        data = json.loads(PATH.read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load():
    try:
        return _read()
    except OSError:
        return {}


def update(**values):
    """Save these too. OSError if that fails, and then the file is as it was."""
    data = _read()  # not load(): over a file that can't be read right now, these values would be all that's left
    data.update(values)
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(PATH)
