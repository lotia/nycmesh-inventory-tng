"""Registering devices with a code, and refusing the ones that are not
(docs/decisions/0009)."""

import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from ipaddress import ip_address

import pytest
import structlog
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from inventory_tng.core.db.locking import get_locked
from inventory_tng.core.db.sessions import Database
from inventory_tng.core.logs import configure_logging
from inventory_tng.core.settings import LogConfig, Settings
from inventory_tng.devices import devices, registration_codes_command
from inventory_tng.devices.devices import COOKIE, RegistrationRejected
from inventory_tng.devices.guards import RegisteredDevice
from inventory_tng.models.devices import Device, RegistrationCode

from helpers.concurrency import Committed
from helpers.devices import ADDRESS, new_device
from helpers.rows import history


def whoami(device: RegisteredDevice) -> dict[str, int]:
    return {"deviceId": device.id}


@pytest.fixture
def app(make_app: Callable[..., FastAPI]) -> FastAPI:
    app = make_app()
    # A route that needs a device, as the ledger's will.
    app.add_api_route("/api/whoami", whoami)
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """Over https, as conftest's client is, with the whoami route."""
    with TestClient(app, base_url="https://testserver") as client:
        yield client


@pytest.fixture
def phrase(session: Session) -> str:
    _, phrase = devices.create_code(session, max_uses=3, lifetime=timedelta(days=1))
    return phrase


@pytest.fixture(params=["unknown", "revoked", "expired", "used_up"])
def refused(request: pytest.FixtureRequest, session: Session) -> tuple[str, str]:
    """A phrase that cannot register, and the reason it gives."""
    reason: str = request.param
    code, phrase = devices.create_code(session, max_uses=1, lifetime=timedelta(days=1))
    match reason:
        case "unknown":
            phrase = "not-a-real-phrase"
        case "revoked":
            devices.revoke_code(session, code.id)
        case "expired":
            code.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        case "used_up":
            devices.register(session, phrase, ADDRESS)
    session.flush()
    return reason, phrase


def device_history(session: Session, device_id: int) -> list[str]:
    return [row.action for row in history(session, "device", device_id)]


@pytest.fixture
def committed_cookie(committed: Committed) -> tuple[int, str]:
    """A device committed to the database, for what runs in a transaction of
    its own, such as recording when it was last seen; deleted after the test
    (conftest's committed), so later tests don't find it."""
    with committed.session() as session, session.begin():
        device, token = new_device(session)
        device_id = device.id
    return device_id, token


def test_the_wordlist_is_plain_words() -> None:
    words = devices.words()
    # A word for each roll of five dice (6**5) on the EFF's large list, but
    # the few that are not plain letters.
    assert len(words) > 7700  # noqa: PLR2004 - nearly all of the list
    assert all(word.isascii() and word.isalpha() and word.islower() for word in words)


def test_a_phrase_is_five_words_from_the_list() -> None:
    phrase = devices.new_phrase()
    assert len(phrase.split("-")) == devices.PHRASE_WORDS
    assert set(phrase.split("-")) <= set(devices.words())


@pytest.mark.parametrize(
    "typed", ["Abacus Tulip", "abacus-tulip", " abacus_tulip ", "ABACUS\ttulip"]
)
def test_phrases_ignore_case_and_separators(typed: str) -> None:
    assert devices.normalise_phrase(typed) == "abacus-tulip"


def test_codes_made_together_are_alike_but_for_their_phrases(
    session: Session,
) -> None:
    made = devices.create_codes(
        session, 4, max_uses=1, lifetime=timedelta(days=1), label="Training"
    )
    assert len({phrase for _, phrase in made}) == len(made)
    assert len({(c.max_uses, c.expires_at, c.label) for c, _ in made}) == 1


def test_another_like_a_code_has_its_uses_and_time_left(session: Session) -> None:
    """Revoked or not: only uses and time decide (has_left)."""
    code, phrase = devices.create_code(
        session, max_uses=2, lifetime=timedelta(days=1), label="Hub"
    )
    devices.register(session, phrase, ADDRESS)
    devices.revoke_code(session, code.id)
    assert devices.has_left(code, datetime.now(UTC))
    made = devices.another_like(session, code.id)
    assert made is not None
    other, again = made
    assert again != phrase
    assert (other.max_uses, other.expires_at, other.label) == (
        1,
        code.expires_at,
        "Hub",
    )
    assert other.revoked_at is None
    devices.register(session, again, ADDRESS)
    assert not devices.has_left(other, datetime.now(UTC))
    with structlog.testing.capture_logs() as logs:
        assert devices.another_like(session, other.id) is None
    assert {
        "event": "another registration code refused",
        "reason": "nothing_left",
        "registration_code_id": other.id,
        "log_level": "info",
    } in logs
    assert not devices.has_left(code, code.expires_at)


def test_registering_gives_a_device_its_own_id(session: Session, phrase: str) -> None:
    first, token = devices.register(session, phrase.upper().replace("-", " "), ADDRESS)
    second, other = devices.register(session, phrase, ADDRESS)
    assert first.id != second.id
    assert token != other
    # Only hashes are kept.
    assert first.token_hash == devices.digest(token)
    code = session.get(RegistrationCode, first.registration_code_id)
    assert code is not None
    assert code.uses == len((first, second))
    assert code.phrase_hash == devices.digest(phrase)
    session.refresh(first)
    assert first.first_seen_from == ip_address(ADDRESS)


def test_history_holds_no_hash_of_a_code_or_device(
    session: Session, phrase: str
) -> None:
    """Both hashes are secret (models.devices): a code's and a device's
    rows are recorded, without them."""
    device, _ = devices.register(session, phrase, ADDRESS)
    session.flush()
    for table, column in (
        ("registration_code", "phrase_hash"),
        ("device", "token_hash"),
    ):
        rows = history(session, table)
        assert rows, table
        for row in rows:
            for image in (row.old_row, row.new_row):
                assert image is None or column not in image, table
    assert history(session, "device", device.id)


def test_a_code_that_cannot_register_says_why(
    session: Session, refused: tuple[str, str]
) -> None:
    reason, phrase = refused
    with pytest.raises(RegistrationRejected) as rejected:
        devices.register(session, phrase, ADDRESS)
    assert rejected.value.reason == reason


def test_guessing_is_rate_limited_per_address(session: Session, phrase: str) -> None:
    for _ in range(devices.ATTEMPTS.amount):
        with pytest.raises(RegistrationRejected):
            devices.register(session, "wrong-guess", ADDRESS)
    with pytest.raises(RegistrationRejected) as rejected:
        devices.register(session, phrase, ADDRESS)
    assert rejected.value.reason == "rate_limited"
    # Another address is not held up.
    devices.register(session, phrase, "192.0.2.11")


def test_neither_phrase_nor_cookie_is_logged(session: Session, phrase: str) -> None:
    with structlog.testing.capture_logs() as logs:
        _, token = devices.register(session, phrase, ADDRESS)
        session.commit()  # Logged once committed.
    assert "device registered" in [line["event"] for line in logs]
    for line in logs:
        assert phrase not in str(line)
        assert token not in str(line)


def test_the_endpoint_sets_a_cookie_only_the_server_can_read(
    client: TestClient, phrase: str
) -> None:
    response = client.post("/api/devices", json={"code": phrase})
    assert response.status_code == HTTPStatus.CREATED
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith(f"{COOKIE}=")
    for attribute in ("httponly", "secure", "samesite=lax", "max-age=34560000"):
        assert attribute in cookie
    assert client.get("/api/whoami").json() == response.json()


def test_development_lets_the_cookie_travel_over_http(
    make_app: Callable[..., FastAPI], phrase: str
) -> None:
    with TestClient(make_app(development=True)) as client:
        response = client.post("/api/devices", json={"code": phrase})
    assert "secure" not in response.headers["set-cookie"].lower()


def test_the_endpoint_says_why_a_code_is_refused(
    client: TestClient, refused: tuple[str, str]
) -> None:
    reason, phrase = refused
    response = client.post("/api/devices", json={"code": phrase})
    assert (response.status_code, response.json()) == (
        HTTPStatus.BAD_REQUEST,
        {"reason": reason},
    )


def test_good_codes_do_not_use_up_the_limit(session: Session) -> None:
    """A room of phones behind one address can all register."""
    code, phrase = devices.create_code(session, max_uses=50, lifetime=timedelta(days=1))
    for _ in range(devices.ATTEMPTS.amount * 2):
        devices.register(session, phrase, ADDRESS)
    assert code.uses == devices.ATTEMPTS.amount * 2


def test_the_request_line_carries_the_device(
    client: TestClient, phrase: str, capsys: pytest.CaptureFixture[str]
) -> None:
    device_id = client.post("/api/devices", json={"code": phrase}).json()["deviceId"]
    configure_logging(
        Settings(database_url="postgresql://db/x", logging=LogConfig(format="json"))
    )
    client.get("/api/whoami")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    (request,) = [line for line in lines if line["event"] == "request"]
    assert request["device_id"] == device_id


def test_last_seen_is_not_history(
    client: TestClient, session: Session, phrase: str
) -> None:
    device_id = client.post("/api/devices", json={"code": phrase}).json()["deviceId"]
    device = session.get_one(Device, device_id)
    device.last_seen_at = datetime.now(UTC) - timedelta(days=2)
    session.flush()
    device.label = "Store tablet"
    assert device_history(session, device_id) == ["insert", "update"]


def test_too_many_attempts_are_a_429(client: TestClient) -> None:
    for _ in range(devices.ATTEMPTS.amount):
        client.post("/api/devices", json={"code": "wrong-guess"})
    response = client.post("/api/devices", json={"code": "wrong-guess"})
    assert (response.status_code, response.json()) == (
        HTTPStatus.TOO_MANY_REQUESTS,
        {"reason": "rate_limited"},
    )


def test_an_unregistered_device_is_refused(client: TestClient) -> None:
    response = client.get("/api/whoami")
    assert (response.status_code, response.json()) == (
        HTTPStatus.FORBIDDEN,
        {"reason": "unregistered"},
    )
    client.cookies.set(COOKIE, "made-up")
    response = client.get("/api/whoami")
    assert response.request.headers["cookie"] == f"{COOKIE}=made-up"
    assert response.json() == {"reason": "unregistered"}


def test_revoking_a_device_refuses_its_next_request(
    client: TestClient, session: Session, phrase: str
) -> None:
    """The cookie alone is never enough: the row is read on every request."""
    device_id = client.post("/api/devices", json={"code": phrase}).json()["deviceId"]
    assert client.get("/api/whoami").status_code == HTTPStatus.OK
    assert devices.revoke_device(session, device_id)
    response = client.get("/api/whoami")
    assert (response.status_code, response.json()) == (
        HTTPStatus.FORBIDDEN,
        {"reason": "revoked"},
    )


def test_revoking_a_code_leaves_its_devices_registered(
    client: TestClient, session: Session, phrase: str
) -> None:
    device_id = client.post("/api/devices", json={"code": phrase}).json()["deviceId"]
    device = session.get(Device, device_id)
    assert device is not None
    assert devices.revoke_code(session, device.registration_code_id)
    assert client.get("/api/whoami").status_code == HTTPStatus.OK
    rejected = client.post("/api/devices", json={"code": phrase})
    assert rejected.json() == {"reason": "revoked"}


def test_a_codes_devices_show_how_long_before_revocation_they_came(
    session: Session,
) -> None:
    code, phrase = devices.create_code(session, max_uses=5, lifetime=timedelta(days=1))
    early, _ = devices.register(session, phrase, ADDRESS)
    late, _ = devices.register(session, phrase, ADDRESS)
    now = datetime.now(UTC)
    early.created_at = now - timedelta(minutes=60)
    late.created_at = now - timedelta(minutes=3)
    standing = devices.devices_registered_with(session, code.id)
    assert standing is not None
    assert [b for _, b in standing] == [None, None]
    assert devices.revoke_code(session, code.id)
    listed = devices.devices_registered_with(session, code.id)
    assert listed is not None
    assert [device.id for device, _ in listed] == [late.id, early.id]
    (_, late_before), (_, early_before) = listed
    assert late_before is not None
    assert early_before is not None
    assert late_before < timedelta(minutes=4) < timedelta(minutes=59) < early_before


def test_last_seen_moves_at_most_hourly_even_when_nothing_is_saved(
    client: TestClient,
    engine: Engine,
    committed_cookie: tuple[int, str],
) -> None:
    device_id, token = committed_cookie
    long_ago = datetime.now(UTC) - timedelta(days=2)
    with Session(engine) as other, other.begin():
        other.execute(
            update(Device).where(Device.id == device_id).values(last_seen_at=long_ago)
        )
    client.cookies.set(COOKIE, token)
    assert client.get("/api/whoami").status_code == HTTPStatus.OK
    with Session(engine) as other:
        seen = other.scalar(select(Device.last_seen_at).where(Device.id == device_id))
    assert seen is not None
    assert seen > long_ago + timedelta(days=1)


def test_revocations_are_in_the_history(session: Session, phrase: str) -> None:
    device, _ = devices.register(session, phrase, ADDRESS)
    devices.revoke_device(session, device.id)
    assert device_history(session, device.id) == ["insert", "update"]


@pytest.mark.parametrize("bad", [["--uses", "0"], ["--days", "-1"]])
def test_the_command_line_refuses_codes_that_could_never_register(
    bad: list[str],
) -> None:
    with pytest.raises(SystemExit):
        registration_codes_command.main(["create", *bad])


def test_the_command_line_says_when_a_code_does_not_exist(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    assert registration_codes_command.main(["devices", "999999"]) == 1


def test_the_command_line_makes_a_code_that_registers(
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    committed: Committed,
) -> None:
    """The command commits its code; `committed` deletes it after, once its
    session has rolled back and let go of the code."""
    monkeypatch.setenv("DATABASE_URL", database_url)
    assert (
        registration_codes_command.main(
            ["create", "--uses", "1", "--base-url", "https://inventory.example/"]
        )
        == 0
    )
    out = capsys.readouterr().out
    phrase = next(
        line.removeprefix("Phrase: ") for line in out.splitlines() if "Phrase:" in line
    )
    assert f"https://inventory.example/register?code={phrase}" in out
    device, _ = devices.register(committed.session(), phrase, ADDRESS)
    assert device.id


def test_guesses_sent_at_once_get_no_more_than_the_limit(
    database: Database,
) -> None:
    """Each counts before its code is checked, so none slips under the limit
    while another is being checked (inventory-tng-8i4.126)."""

    def guess(_: int) -> str:
        with database.session() as session:
            try:
                devices.register(session, "not-a-code-at-all", "192.0.2.80")
            except RegistrationRejected as rejected:
                return rejected.reason
        return "registered"

    guesses, allowed = 25, devices.ATTEMPTS.amount
    with ThreadPoolExecutor(max_workers=10) as pool:
        reasons = list(pool.map(guess, range(guesses)))
    assert reasons.count("rate_limited") == guesses - allowed
    assert reasons.count("unknown") == allowed


def test_another_like_a_code_waits_for_a_registration_under_way(
    committed: Committed,
) -> None:
    """Made while a phone registers with the code, the copy has the uses
    left once that registration is counted."""
    with committed.session() as setup, setup.begin():
        code, phrase = devices.create_code(
            setup, max_uses=2, lifetime=timedelta(days=1)
        )
        code_id = code.id
    phone = committed.session()
    devices.register(phone, phrase, "192.0.2.82")
    session = committed.session()
    worker = committed.blocked(session, lambda: devices.another_like(session, code_id))
    phone.commit()
    made = worker.finished().result
    assert isinstance(made, tuple)
    assert made[0].max_uses == 1


def test_of_two_registrations_at_once_with_a_code_one_is_its_first(
    committed: Committed,
) -> None:
    """The second waits for the code's row, so it sees the first's use
    and is counted as registering again (inventory-tng-nlwn). Sorted, as
    the first's line, logged once committed, can come after the second's."""
    with committed.session() as setup, setup.begin():
        _, phrase = devices.create_code(setup, max_uses=2, lifetime=timedelta(days=1))
    with structlog.testing.capture_logs() as logs:
        phone = committed.session()
        devices.register(phone, phrase, "192.0.2.83")
        other = committed.session()

        def scan() -> None:
            devices.register(other, phrase, "192.0.2.84")
            other.commit()

        worker = committed.blocked(other, scan)
        phone.commit()
        assert worker.finished().error is None
    uses = [line["use"] for line in logs if line["event"] == "device registered"]
    assert sorted(uses) == ["again", "first"]


def test_good_codes_waiting_on_the_code_all_register(committed: Committed) -> None:
    """A room of phones scanning one code: each counts, then is refunded
    before it waits for the code's row, which a registration under way
    holds, so phones queued behind it are not refused for the others."""
    with committed.session() as setup, setup.begin():
        code, phrase = devices.create_code(
            setup, max_uses=20, lifetime=timedelta(days=1)
        )
        code_id = code.id
    holding = committed.session()
    get_locked(holding, RegistrationCode, code_id)
    workers = []
    # Past the limit, and within the test pool's connections.
    for _ in range(devices.ATTEMPTS.amount + 2):
        session = committed.session()

        def scan(session: Session = session) -> str:
            try:
                devices.register(session, phrase, "192.0.2.81")
            except RegistrationRejected as rejected:
                return rejected.reason
            session.commit()
            return "registered"

        workers.append(committed.blocked(session, scan))
    holding.rollback()
    assert [w.finished().result for w in workers] == ["registered"] * len(workers)
