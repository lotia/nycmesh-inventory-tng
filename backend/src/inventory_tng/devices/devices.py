"""Registered devices and the codes that register them (docs/decisions/0009).

A phone registers once, with a code an administrator hands out: a QR code in
the room, or a phrase of words for a remote volunteer. The code only lets the
device register; the device then has its own random id, carried in a cookie.
Every request that needs a device reads the cookie and looks up its row, so
revoking one device takes effect at once.

Only established calls here (AGENTS.md rule 3): `secrets` makes the phrase and
the cookie, and `hashlib` hashes them for the database. Nothing is signed: the
row lookup is what decides, so a value someone makes up just finds no row.

The words are EFF's large wordlist (eff_large_wordlist.txt), by the Electronic
Frontier Foundation, under CC BY 3.0 US:
https://www.eff.org/dice
"""

import functools
import hashlib
import re
import secrets
from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from importlib import resources
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import Final, Literal, NoReturn, Unpack

import structlog
from limits import RateLimitItemPerMinute
from opentelemetry import metrics
from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.orm import Session

from inventory_tng.core.db.errors import enforce
from inventory_tng.core.db.locking import Seen, get_locked, locked, unchanged
from inventory_tng.core.db.once_committed import once_committed
from inventory_tng.core.db.sessions import exists_where
from inventory_tng.core.metrics.writes import WriteMetric
from inventory_tng.core.rate_limits import limiter, refund
from inventory_tng.core.refusals import Fields, refusals
from inventory_tng.models.devices import Device, RegistrationCode
from inventory_tng.models.site_settings import COOKIE_DAYS_MAX

log = structlog.get_logger(__name__)
meter = metrics.get_meter(__name__)

COOKIE: Final = "inventory_device"
# As long as a browser keeps one.
COOKIE_MAX_AGE: Final = int(timedelta(days=COOKIE_DAYS_MAX).total_seconds())
PHRASE_WORDS: Final = 5  # About 64 bits from this list.
LAST_SEEN_EVERY: Final = timedelta(hours=1)
# Random bytes in a device's cookie (128 bits): only its SHA-256 is kept,
# and no one can guess a cookie that finds a row.
COOKIE_BYTES: Final = 16
# Guessing a phrase has to go through here, one address at a time, shared
# by every instance: with 64-bit phrases that is far more than enough.
ATTEMPTS: Final = RateLimitItemPerMinute(10)

# Why a code does not register: the phrase, or the address trying too often.
BadCode = Literal["unknown", "expired", "used_up", "revoked"]
Rejection = BadCode | Literal["rate_limited"]
Refusal = Literal["unregistered", "revoked"]
# How a code was made: a new one, or another like one whose printout was
# lost (another_like).
MadeHow = Literal["new", "another"]
# Which use of its code a registration is: the first, or again with a code
# that has registered a phone before, a sign of cleared browser data
# (inventory-tng-8i4.43). Another like a code is a code of its own, so its
# first phone is "first".
CodeUse = Literal["first", "again"]

registered = WriteMetric(
    log,
    meter.create_counter(
        "inventory.devices.registered",
        unit="{device}",
        description="Devices registered with a code, by use: its first, or again",
    ),
)


@refusals(
    log,
    meter.create_counter(
        "inventory.registrations.rejected",
        unit="{registration}",
        description="Registration attempts refused, by reason",
    ),
)
def rejected(
    event: str, *, reason: BadCode | Literal["rate_limited"], **fields: Unpack[Fields]
) -> None: ...


made = WriteMetric(
    log,
    meter.create_counter(
        "inventory.registration_codes.made",
        unit="{code}",
        description="Registration codes made, by how: new, or another like one",
    ),
)
# Why another like a code is not made: no such code, or nothing left on it.
AnotherRefusal = Literal["no_such_code", "nothing_left"]


@refusals(
    log,
    meter.create_counter(
        "inventory.registration_codes.refused",
        unit="{code}",
        description="Another like a registration code refused, none made, by reason",
    ),
)
def another_refused(
    event: str, *, reason: AnotherRefusal, **fields: Unpack[Fields]
) -> None: ...


revoked = WriteMetric(
    log,
    meter.create_counter(
        "inventory.devices.revoked",
        unit="{device}",
        description="Devices revoked by an administrator, by how: one, or in bulk",
    ),
)


@functools.cache
def words() -> tuple[str, ...]:
    """The wordlist, without the few entries that are not plain letters, so
    a phrase can be typed with any separator."""
    text = resources.files("inventory_tng").joinpath("data/eff_large_wordlist.txt")
    entries = (line.split("\t")[1] for line in text.read_text().splitlines())
    return tuple(word for word in entries if word.isascii() and word.isalpha())


def new_phrase() -> str:
    return "-".join(secrets.choice(words()) for _ in range(PHRASE_WORDS))


def normalise_phrase(typed: str) -> str:
    """ "Abacus  Tulip", "abacus-tulip" and "abacus_tulip" are one phrase."""
    return "-".join(re.findall(r"[a-z]+", typed.lower()))


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def create_code(
    session: Session,
    *,
    max_uses: int,
    lifetime: timedelta,
    label: str | None = None,
) -> tuple[RegistrationCode, str]:
    """A new code, and its phrase: the only time the phrase is known."""
    (made,) = create_codes(
        session, 1, max_uses=max_uses, lifetime=lifetime, label=label
    )
    return made


def create_codes(
    session: Session,
    count: int,
    *,
    max_uses: int,
    lifetime: timedelta,
    label: str | None = None,
) -> list[tuple[RegistrationCode, str]]:
    """`count` new codes alike, to print together, each with its phrase, as
    create_code makes one: they expire at the same moment."""
    expires_at = datetime.now(UTC) + lifetime
    return [_new_code(session, max_uses, expires_at, label) for _ in range(count)]


def has_left(code: RegistrationCode, at: datetime) -> bool:
    """Whether the code has uses and time left at `at`, revoked or not:
    what another_like would copy."""
    return code.expires_at > at and code.uses < code.max_uses


State = Literal["open", "expired", "used up", "revoked"]


def state(code: RegistrationCode, at: datetime) -> State:
    if code.revoked_at is not None:
        return "revoked"
    if code.expires_at <= at:
        return "expired"
    if code.uses >= code.max_uses:
        return "used up"
    return "open"


def another_like(session: Session, code_id: int) -> tuple[RegistrationCode, str] | None:
    """A new code with the uses the code `code_id` has left, until it
    expires, under its label, and its phrase: to print in place of a lost
    printout, as the phrase is never kept (Ali, 2026-11-19). None if there
    is no such code or it has nothing left (has_left). Its row is locked
    first, so a phone registering with it at the same moment is counted
    before its uses are copied, or waits until they are."""
    code = get_locked(session, RegistrationCode, code_id, key_share=True)
    if code is None or not has_left(code, datetime.now(UTC)):
        reason: AnotherRefusal = "no_such_code" if code is None else "nothing_left"
        another_refused(
            "another registration code refused",
            reason=reason,
            registration_code_id=code_id,
        )
        return None
    return _new_code(
        session,
        code.max_uses - code.uses,
        code.expires_at,
        code.label,
        like=code.id,
    )


def _new_code(
    session: Session,
    max_uses: int,
    expires_at: datetime,
    label: str | None,
    like: int | None = None,
) -> tuple[RegistrationCode, str]:
    """A new code and its phrase: "another" like the code `like`, or
    "new" without one."""
    how: MadeHow = "new" if like is None else "another"
    phrase = new_phrase()
    code = RegistrationCode(
        phrase_hash=digest(phrase),
        label=label,
        max_uses=max_uses,
        expires_at=expires_at,
    )
    session.add(code)
    session.flush()
    made.on_commit(
        session,
        "registration code created",
        attributes={"how": how},
        registration_code_id=code.id,
        max_uses=max_uses,
        like_registration_code_id=like,
    )
    return code, phrase


class RegistrationRejected(Exception):  # noqa: N818 - an outcome the phone is told about
    def __init__(self, reason: Rejection) -> None:
        super().__init__(reason)
        self.reason: Rejection = reason


def register(session: Session, phrase: str, address: str | None) -> tuple[Device, str]:
    """Check the code, then register a device with an id of its own. Returns
    the device and its cookie value, which is never stored. Every attempt
    counts before the code is checked, so a burst sent at once cannot all
    slip under the limit (inventory-tng-8i4.126). One whose phrase is a
    code's is no guess: refunded at once, before the code's row is waited
    for, so a room of phones behind one address scanning one code can all
    register."""
    bucket = address or "unknown"
    if not limiter(session).hit(ATTEMPTS, "register", bucket):
        _reject("rate_limited", None)
    if not exists_where(session, RegistrationCode.phrase_hash == _phrase_hash(phrase)):
        _reject("unknown", None)
    refund(session, ATTEMPTS, "register", bucket)
    code = _usable_code(session, phrase)
    # Read under the code's lock, so of two at once the second sees the
    # first's use.
    use: CodeUse = "first" if code.uses == 0 else "again"
    code.uses += 1
    token = secrets.token_urlsafe(COOKIE_BYTES)
    device = Device(
        token_hash=digest(token),
        registration_code_id=code.id,
        first_seen_from=_ip(address),
    )
    session.add(device)
    session.flush()
    registered.on_commit(
        session,
        "device registered",
        attributes={"use": use},
        device_id=device.id,
        registration_code_id=code.id,
        use=use,
    )
    return device, token


def _usable_code(session: Session, phrase: str) -> RegistrationCode:
    # Locked, so two phones cannot both take a code's last use.
    code = session.scalar(
        locked(
            select(RegistrationCode).where(
                RegistrationCode.phrase_hash == _phrase_hash(phrase)
            )
        )
    )
    if code is None:
        _reject("unknown", None)
    if code.revoked_at is not None:
        _reject("revoked", code)
    if code.expires_at <= datetime.now(UTC):
        _reject("expired", code)
    if code.uses >= code.max_uses:
        _reject("used_up", code)
    return code


def _phrase_hash(phrase: str) -> bytes:
    return digest(normalise_phrase(phrase))


def _ip(address: str | None) -> IPv4Address | IPv6Address | None:
    """The address, if it is one: a test client or a Unix socket gives none."""
    try:
        return ip_address(address) if address else None
    except ValueError:
        return None


def _reject(reason: Rejection, code: RegistrationCode | None) -> NoReturn:
    rejected(
        "registration rejected",
        level="warning",
        reason=reason,
        registration_code_id=code.id if code else None,
    )
    raise RegistrationRejected(reason)


def revoke_code(session: Session, code_id: int) -> bool:
    """Stop a code registering anything more. Its devices stay registered:
    devices_registered_with() is how to look them over. False if there is no
    such current code."""
    return _revoke(session, RegistrationCode, code_id, "registration_code_id")


def revoke_every_code(session: Session, now: datetime) -> int:
    """Stop every current code registering anything more, as revoke_code
    does each: how many. Devices stay registered."""
    current = session.scalars(
        locked(
            select(RegistrationCode)
            .where(RegistrationCode.revoked_at.is_(None))
            .order_by(RegistrationCode.id),
            key_share=True,
        )
    ).all()
    for code in current:
        code.revoked_at = now
    once_committed(session, log.info, "registration codes revoked", count=len(current))
    return len(current)


def revoke_device(session: Session, device_id: int) -> bool:
    """Refuse this device from its next request. False if there is no such
    current device."""
    if done := _revoke(session, Device, device_id, "device_id"):
        revoked.on_commit(session, attributes={"how": "one"})
    return done


def name_device(
    session: Session, device: Device, label: str | None, *, seen: Seen
) -> None:
    """Named, such as "Store tablet", or by its number again if `label` is
    None. A revoked device is read only (docs/decisions/0019)."""
    get_locked(session, Device, device.id, key_share=True)
    unchanged(device, seen)
    enforce("retired_read_only", when=device.revoked_at is not None)
    device.label = label
    once_committed(session, log.info, "device named", device_id=device.id)


@dataclass(frozen=True)
class DeviceFilter:
    """Which devices to list or revoke: registered at or after `since` and
    before `until`, with registration code `code_id`, current or not; None
    is any."""

    since: datetime | None = None
    until: datetime | None = None
    code_id: int | None = None
    current: bool | None = True

    def where(self) -> list[ColumnElement[bool]]:
        found: list[ColumnElement[bool]] = []
        if self.since is not None:
            found.append(Device.created_at >= self.since)
        if self.until is not None:
            found.append(Device.created_at < self.until)
        if self.code_id is not None:
            found.append(Device.registration_code_id == self.code_id)
        if self.current is not None:
            found.append(
                Device.revoked_at.is_(None)
                if self.current
                else Device.revoked_at.is_not(None)
            )
        return found


def find_devices(chosen: DeviceFilter) -> Select[Device]:
    """The devices the filter matches, to sort and page (devices/queries.py)."""
    return select(Device).where(*chosen.where())


def _current_among(chosen: DeviceFilter, device_ids: Collection[int]) -> Select[Device]:
    """The current devices of `device_ids` the filter still matches, in one
    order: one revoked or out of it meanwhile is left out."""
    current = replace(chosen, current=True)
    return (
        select(Device)
        .where(*current.where(), Device.id.in_(device_ids))
        .order_by(Device.id)
    )


def current_among(
    session: Session, chosen: DeviceFilter, device_ids: Collection[int]
) -> list[Device]:
    """Those revoke_devices would revoke now, however many."""
    return list(session.scalars(_current_among(chosen, device_ids)))


def revoke_devices(
    session: Session, chosen: DeviceFilter, device_ids: Collection[int], now: datetime
) -> int:
    """Refuse every current device of `device_ids` the filter still matches
    (_current_among), as revoke_device does each, locked in one order: how
    many."""
    current = session.scalars(
        locked(_current_among(chosen, device_ids), key_share=True)
    ).all()
    for device in current:
        device.revoked_at = now
    if current:
        revoked.on_commit(session, amount=len(current), attributes={"how": "bulk"})
    once_committed(
        session,
        log.info,
        "devices revoked",
        device_ids=[d.id for d in current],
        count=len(current),
    )
    return len(current)


def _revoke(
    session: Session, model: type[RegistrationCode | Device], row_id: int, field: str
) -> bool:
    # Locked first, so of two revokes at once the second sees the first's;
    # key_share, as an update does, so it does not wait for saves the
    # device is making, which refer to its row.
    found = get_locked(session, model, row_id, key_share=True)
    if found is None or found.revoked_at is not None:
        return False
    found.revoked_at = datetime.now(UTC)
    event = f"{model.__tablename__.replace('_', ' ')} revoked"
    once_committed(session, log.info, event, **{field: row_id})
    return True


def devices_registered_with(
    session: Session, code_id: int
) -> list[tuple[Device, timedelta | None]] | None:
    """A code's devices, newest first, each with how long before the code's
    revocation it registered (None while the code stands). Those registered
    just before are the ones to look at first. None if there is no such
    code."""
    code = session.get(RegistrationCode, code_id)
    if code is None:
        return None
    devices = session.scalars(
        select(Device)
        .where(Device.registration_code_id == code_id)
        .order_by(Device.created_at.desc(), Device.id.desc())
    ).all()
    return [
        (device, code.revoked_at - device.created_at if code.revoked_at else None)
        for device in devices
    ]


class DeviceRefused(Exception):  # noqa: N818 - an outcome the phone is told about
    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason)
        self.reason: Refusal = reason
