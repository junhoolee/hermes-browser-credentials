"""The two places that still read the names used before 0.9.0 (when the plugin was called secure-input).

1. Settings: ``plugins.entries.browser-credentials`` when that entry exists (only it), else the old
   ``plugins.entries.secure-input`` entry. The two entries are never mixed.
2. Environment variables: ``BROWSER_CREDENTIALS_<NAME>`` when set, else the old ``SECURE_INPUT_<NAME>``.
"""

from __future__ import annotations

import os
from typing import Any, Mapping, Optional

PLUGIN_ID = "browser-credentials"
LEGACY_PLUGIN_ID = "secure-input"
ENV_PREFIX = "BROWSER_CREDENTIALS_"
LEGACY_ENV_PREFIX = "SECURE_INPUT_"


def settings_entry(config: Any, plugin_id: str = PLUGIN_ID) -> Optional[Mapping]:
    """``plugins.entries.<plugin_id>`` of ``config`` when that key exists (``None`` unless it is a mapping),
    else ``plugins.entries.secure-input`` (``None`` unless it is a mapping)."""
    plugins = config.get("plugins") if isinstance(config, Mapping) else None
    entries = plugins.get("entries") if isinstance(plugins, Mapping) else None
    if not isinstance(entries, Mapping):
        return None
    key = plugin_id if plugin_id in entries else LEGACY_PLUGIN_ID
    entry = entries.get(key)
    return entry if isinstance(entry, Mapping) else None


def env_value(name: str) -> str:
    """``BROWSER_CREDENTIALS_<name>`` stripped when it is set and not blank, else ``SECURE_INPUT_<name>``
    stripped, else ``""``."""
    value = os.environ.get(ENV_PREFIX + name, "").strip()
    if value:
        return value
    return os.environ.get(LEGACY_ENV_PREFIX + name, "").strip()
