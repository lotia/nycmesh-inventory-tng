"""A form's answers (forms.Typed.answered) kept as reading rules, written
with the change they came with and logged once committed."""

from collections.abc import Callable

import structlog
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.catalogue import forms
from inventory_tng.catalogue.units import reading_rules
from inventory_tng.core.db.once_committed import once_committed

log = structlog.get_logger(__name__)


def deciding[T](
    session: Session, typed: forms.Typed, signed: SignedIn, change: Callable[[], T]
) -> Callable[[], T]:
    """`change`, after the answers it was asked keep as reading rules, in
    its savepoint: refused, it keeps neither."""

    def decide_then_change() -> T:
        if typed.answered:
            written = reading_rules.decide(session, typed.answered, signed.admin.id)
            typed.decided[:] = [rule.id for rule in written]
        return change()

    return decide_then_change


def decided(session: Session, typed: forms.Typed, **ids: int) -> None:
    """Log the reading rules a form wrote, once committed."""
    if typed.decided:
        once_committed(
            session,
            log.info,
            "reading rules set",
            reading_rule_ids=typed.decided,
            by="form",
            **ids,
        )
