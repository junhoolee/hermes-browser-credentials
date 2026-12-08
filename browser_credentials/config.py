"""Contract constants shared with the UI and integration cards (docs/protocol.md, plan appendix A.1)."""

import re

# Link time limits: these two are the defaults; the settings open_timeout_seconds and submit_timeout_seconds
# (browser_credentials/timeouts.py) choose a value from the MIN..MAX range per request.
OPEN_TTL_S = 60
SUBMIT_TTL_S = 300
OPEN_TTL_MIN_S = 15
OPEN_TTL_MAX_S = 600
SUBMIT_TTL_MIN_S = 60
SUBMIT_TTL_MAX_S = 3600
# An active-request record older than open + submit + this margin is swept even if its server still runs.
STALE_MARGIN_S = 120
MAX_SUBMIT_ATTEMPTS = 5
MAX_ACTIVE_REQUESTS = 3
PROTOCOL_VERSION = 2
HKDF_INFO = b"hermes-browser-credentials/v1/submit"

# Implementation limits (not part of the shared contract text, but documented).
MAX_BODY_BYTES = 64 * 1024
SHUTDOWN_GRACE_S = 2.0
READY_TIMEOUT_S = 20.0

KINDS = ("api_key", "login", "otp_code", "secret", "keychain_password", "keychain_unlock", "bitwarden_unlock",
         "aside_unlock", "macos_login_password")
# Kinds whose value goes to the parent once (``delivered``) and is never stored (docs/protocol.md 2).
DELIVERED_KINDS = ("otp_code", "bitwarden_unlock", "aside_unlock")
# The requesting profile's keychain file (docs/protocol.md 8.4, 8.6): change its password, or open it with one.
KEYCHAIN_FILE_KINDS = ("keychain_password", "keychain_unlock")
LOGIN_IDENTIFIER_TYPES = ("email", "phone", "username")

# Storage targets (plan appendix A.1). STORE_NAMES is the order of the page's rows and of the writes.
STORE_NAMES = ("env", "hermes_vault", "aside_vault", "bitwarden", "keychain")
KIND_STORES = {"api_key": ("env", "keychain"), "login": ("hermes_vault", "aside_vault", "bitwarden"), "secret": ("keychain",),
               "otp_code": (),
               "keychain_password": (), "keychain_unlock": (), "bitwarden_unlock": (), "aside_unlock": (), "macos_login_password": ()}
KIND_DEFAULT_STORES = {"api_key": ("env",), "login": ("hermes_vault",), "secret": ("keychain",), "otp_code": (),
                       "keychain_password": (), "keychain_unlock": (), "bitwarden_unlock": (), "aside_unlock": (), "macos_login_password": ()}
# bitwarden_unlock: the master password's length limit (docs/protocol.md 4).
BITWARDEN_PASSWORD_MAX_CHARS = 1024
# aside_unlock: the Aside password's length limit (docs/protocol.md 4).
ASIDE_PASSWORD_MAX_CHARS = 1024
STORE_TIMEOUT_S = {"env": 10.0, "hermes_vault": 30.0, "aside_vault": 120.0, "bitwarden": 90.0, "keychain": 20.0}
# Stores a request only offers when this machine can use them (docs/protocol.md 2.1): the login's Aside vault and
# Bitwarden (an unlocked Hermes Bitwarden session, or the agent named it).
OPTIONAL_STORES = ("aside_vault", "bitwarden")


def kind_store_timeout_s(kind: str, stores=None) -> float:
    """The store time of ``kind``: the sum of the ``STORE_TIMEOUT_S`` of the stores the request offers (``stores``:
    its rows' names; ``None``: the kind's stores without :data:`OPTIONAL_STORES`); the keychain-file kinds have no
    store and use the keychain store's limit (their work is ``security`` calls on the profile's keychain file)."""
    if kind in KEYCHAIN_FILE_KINDS:
        return float(STORE_TIMEOUT_S["keychain"])
    names = [s for s in KIND_STORES[kind] if s not in OPTIONAL_STORES] if stores is None else list(stores)
    return float(sum(STORE_TIMEOUT_S[s] for s in names if s in KIND_STORES[kind]))
PREFLIGHT_AT_CREATE_TIMEOUT_S = 10.0
WAIT_MARGIN_S = 10.0
CANCEL_MARGIN_S = 5.0
# Checked with re.fullmatch (re.match with "$" lets a trailing newline through).
KEYCHAIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
KEYCHAIN_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{0,127}$")
# Security review 3 N-4: the allow list goes into every model call's tool description; at most this many items
# (each about 300 characters at most, so about 6,000 characters).
MAX_KEYCHAIN_ITEMS = 20

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'none'"
    ),
}
