"""Per-user settings of the daemon: control values and the LED state."""

import json
import os


def default_path():
    base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, 'creative-live-motion', 'settings.json')


def defaults():
    return {'controls': {}, 'led': True}


def load(path):
    """Read settings. A missing or corrupt file gives the defaults."""
    try:
        with open(path) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return defaults()
    if not isinstance(raw, dict):
        return defaults()
    data = defaults()
    ctrls = raw.get('controls', {})
    led = raw.get('led', True)
    if not isinstance(ctrls, dict) or not isinstance(led, bool):
        return defaults()
    data['controls'] = {k: v for k, v in ctrls.items()
                        if isinstance(k, str) and type(v) is int}
    data['led'] = led
    return data


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
