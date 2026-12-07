"""Small compatibility layer retained from the extracted network modules."""

import ssl

from paths import STATE


def _ssl():
    import certifi  # python.org builds on macOS do not use the system trust store
    return ssl.create_default_context(cafile=certifi.where())
