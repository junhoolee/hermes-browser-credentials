"""Hermes plugin entry point for browser-credentials. The code lives in ``browser_credentials/plugin.py``."""

try:
    from .browser_credentials.plugin import register  # noqa: F401
except ImportError:
    # Hermes always imports this file as a package, so a failure there is real and re-raised.
    # pytest imports it as a plain top-level module when the checkout folder's name is not a
    # Python identifier (for example ``hermes-browser-credentials``); the tests import the package
    # themselves, so nothing is needed from this file in that case.
    if __package__:
        raise
