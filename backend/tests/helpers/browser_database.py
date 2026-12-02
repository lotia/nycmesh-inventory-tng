"""What the browser tests (frontend/browser-tests/) run against. Playwright
starts each of its servers (playwright.config.ts: one shared, one for the
crawl) from backend/, with PYTHONPATH set to pytest's pythonpath
(pyproject.toml), as

    uv run python -m helpers.browser_database serve

with BROWSER_RUN, a folder, and BROWSER_PORT set, each server's own. It
makes a database of its own (databases.py), migrated and seeded, with a
registration code for the tests' device, a box of the seed's cable
opened and a correction refused (refused_correction), and in BROWSER_RUN: prepared.json, what the tests need,
camera.y4m, the QR code of the seed's labelled item for Chromium to show
as its camera, and totp-keys, a key of the run's own to seal
authenticators with. It then serves the built
frontend from that database on BROWSER_PORT until Playwright stops it, and
drops the database and its files. A database a run leaves behind is dropped
by a later run, as test databases are.
"""

import argparse
import contextlib
import json
import os
import secrets
import signal
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Final

import segno
from sqlalchemy import select
from sqlalchemy.orm import Session

from devtools import seed
from inventory_tng.__main__ import main as run_server
from inventory_tng.admins import accounts, sealed_totp_keys
from inventory_tng.devices import devices
from inventory_tng.models.admins import Admin, AdminPassword
from inventory_tng.models.catalogue import Item, ItemPackage
from inventory_tng.models.labels import Label
from inventory_tng.models.places import Location
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.scan.batch import record
from inventory_tng.scan.batch_schemas import Batch
from inventory_tng.volunteers import volunteers

from helpers.api_json import as_sent
from helpers.databases import migrated_engine, new_database
from helpers.stock import Place, raise_check, received, retire, write

# The other administrator's username.
OTHER_ADMIN: Final = "browser-other"
# What a run writes in its folder: these, the signed-in session
# sign-in.setup.ts keeps (frontend/browser-tests/prepared.ts, adminState),
# and the crawl's pages crawl-pages.setup.ts keeps (crawl-pages.ts).
RUN_FILES: Final = (
    "prepared.json",
    "camera.y4m",
    "admin.json",
    "crawl-pages.json",
    "totp-keys/1",
)
# The run's own TOTP key (admins/sealed_totp_keys.py), as a clone may have
# none in .local/totp-keys: CI runs no `mise run setup`.
TOTP_KEYS: Final = "totp-keys"


def main(argv: list[str]) -> int:
    if argv != ["serve"]:
        print(__doc__, file=sys.stderr)
        return 2
    run, port = Path(os.environ["BROWSER_RUN"]), os.environ["BROWSER_PORT"]
    signal.signal(signal.SIGTERM, stop)
    # A folder that is there already, set beforehand or left by a killed run,
    # is used as it is: only the run's own files go afterwards.
    run.mkdir(exist_ok=True)
    try:
        with new_database() as url:
            prepared = prepare(url, run / "camera.y4m")
            (run / "prepared.json").write_text(json.dumps(prepared))
            (run / TOTP_KEYS).mkdir(exist_ok=True)
            (run / TOTP_KEYS / "1").write_text(sealed_totp_keys.new_key())
            os.environ |= {
                "DATABASE_URL": url,
                "APP_ENV": "development",
                "TOTP_KEYS_DIR": str(run / TOTP_KEYS),
                # The build, as production serves it.
                "VITE_DEV_SERVER": "",
                "LOG_LEVEL": "WARNING",
                # Rate limits high enough for runs repeated (--repeat-each):
                # every test's browser has this machine's address, each
                # ownAdmin (frontend/browser-tests/own-rows.ts) signs in
                # and uses a link from it, and the shared administrator
                # confirms for every test (docs/decisions/0012, Amendment),
                # and WebKit's policy reports reach the backend
                # (content-security-policy.spec.ts).
                "RATE_LIMIT_PER_ADDRESS": "10000",
                "RATE_LIMIT_PER_ACCOUNT": "10000",
                "RATE_LIMIT_CSP_REPORTS": "10000",
            }
            run_server(["--port", port])
    finally:
        for name in RUN_FILES:
            (run / name).unlink(missing_ok=True)
        for folder in (run / TOTP_KEYS, run):
            with contextlib.suppress(OSError):
                folder.rmdir()
    return 0


def stop(_signal: int, _frame: object) -> None:
    """Playwright stops the server with SIGTERM, to the whole group, which uv
    passes on too: uvicorn shuts down and passes it on to this, which ends
    the process by way of the cleanup in main(), and ignores another."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    sys.exit(0)


def prepare(url: str, video: Path) -> dict[str, str]:
    """The database migrated and seeded, a code for the tests' device, and
    the camera's video: what the tests need."""
    password = secrets.token_urlsafe(16)
    with migrated_engine(url) as engine, Session(engine) as session, session.begin():
        if seed.run(session, argparse.Namespace(password=password)) != 0:
            raise RuntimeError("the seed refused the new database")
        label = session.scalars(
            select(Label.code).join(Item).where(Item.name == seed.LABELLED)
        ).one()
        write_camera_video(video, label)
        # A duplicate merged into another, so a Retired list has a hint in
        # it (contrast.spec.ts).
        kept = session.scalars(select(Volunteer).order_by(Volunteer.id)).first()
        assert kept is not None  # The seed adds volunteers.
        duplicate = volunteers.add(session, f"{kept.name} (twice)", None)
        volunteers.merge(session, duplicate, kept.id, datetime.now(UTC))
        open_a_box(session, kept.id)
        refused = refused_correction(session)
        # Another administrator, whose sign-in reset-links.spec.ts resets.
        other = Admin(username=OTHER_ADMIN)
        session.add(other)
        session.flush()
        session.add(
            AdminPassword(id=other.id, password_hash=accounts.hash_password(password))
        )
        # The one device the tests share, registered by sign-in.setup.ts.
        _, phrase = devices.create_code(
            session, max_uses=1, lifetime=timedelta(hours=1), label="browser tests"
        )
    return {
        "username": seed.USERNAME,
        "password": password,
        "phrase": phrase,
        "labelled": seed.LABELLED,
        "other": OTHER_ADMIN,
        "refused": refused,
    }


def refused_correction(session: Session) -> str:
    """Two more radios recorded moved from a store than were, and the store
    retired, holding nothing: their Correct is refused, and offers to bring
    the store back (stock/over_recorded.html), every time, as nothing a test
    does there changes it. The radios' name."""
    place = Place(session)
    received(session, place)
    raise_check(session, write(session, place), Decimal(2))
    retire(session, place.store)
    return place.item.name


def open_a_box(session: Session, volunteer_id: int) -> None:
    """One of the seed's boxes of cable opened on its shelf, so the crawl
    (phone-width.spec.ts) sees lists of open packages, the cable's page's
    among them."""
    item, package, size = seed.PACKAGE
    box, unit = session.execute(
        select(ItemPackage, Item.unit)
        .join(Item)
        .where(Item.name == item, ItemPackage.name == package)
    ).one()
    shelf = session.scalars(select(Location).where(Location.name == "Shelf A")).one()
    key = uuid.uuid4()
    opening = {
        "item_id": box.item_id,
        "quantity": str(size),
        "unit": unit,
        "package_id": box.id,
        "package_size": str(size),
        "open_package_key": str(key),
    }
    batch = Batch.model_validate(
        as_sent(
            {
                "key": key,
                "kind": "open",
                "volunteer_id": volunteer_id,
                "from_location_id": shelf.id,
                "to_location_id": shelf.id,
                "lines": [opening],
            }
        )
    )
    record(session, batch, device_id=None)


def write_camera_video(path: Path, text: str) -> None:
    """A still QR code holding `text`, as the Y4M video Chromium's fake
    camera plays: a full QR code, as labels are printed (decision 0015),
    in black and white."""
    code = segno.make_qr(text, error="m")
    rows = [
        bytes(16 if dark else 235 for dark in row)
        for row in code.matrix_iter(scale=8, border=4)
    ]
    side = len(rows)
    frame = b"FRAME\n" + b"".join(rows) + bytes([128]) * (side * side // 2)
    with path.open("wb") as video:
        video.write(f"YUV4MPEG2 W{side} H{side} F5:1 Ip A1:1 C420jpeg\n".encode())
        video.write(frame * 5)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
