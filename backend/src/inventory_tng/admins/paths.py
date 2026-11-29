"""The administrators' pages' paths, which other features' pages and the
templates link to (admins/guards.py)."""

from typing import Final
from urllib.parse import urlencode

from inventory_tng.web.paths import ADMIN

HOME: Final = ADMIN
SETUP: Final = "/setup"
SIGN_IN: Final = f"{ADMIN}/sign-in"
SIGN_OUT: Final = f"{ADMIN}/sign-out"
CONFIRM: Final = f"{ADMIN}/confirm"
NEW_AUTHENTICATOR: Final = f"{ADMIN}/authenticators/new"
ACCOUNT: Final = f"{ADMIN}/account"
FORGOT: Final = f"{ADMIN}/forgot"
# Where a password link opens (admins/password_link_routes.py): an invite,
# a reset, an emailed reset, bringing an administrator back, or recovery.
PASSWORD: Final = f"{ADMIN}/password"
PASSWORD_OPEN: Final = f"{PASSWORD}/open"
ADMINS: Final = f"{ADMIN}/admins"
RECOVER: Final = "/recover"


def password_url(site: str, token: str) -> str:
    """A password link, under `site`, such as SITE_URL."""
    return f"{site.rstrip('/')}{PASSWORD}?{urlencode({'token': token})}"
