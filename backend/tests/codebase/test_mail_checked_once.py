"""Whether the server can send mail is asked one way (Ali, 2026-11-29, New
York time, inventory-tng-af1x): through core/mail.py's mail_settings,
can_send_mail and MailOn, which pages have as `mail_on`. So nothing else
reads the mail settings (`settings.mail`), the app's mailer
(`app.state.mailer`, or `get_mailer` as a route's dependency) or whether a
Notifier sends (`notify.on`): a new mail option that read them itself could
be offered where mail is off.

A Notifier is found by its name, as routes name it (`notify`), since
`.on` is also a date's name elsewhere."""

import ast
import re
from pathlib import Path
from typing import Final, TypeIs

from helpers.source import SOURCE, found_in_templates, offending, outside

ALLOWED: Final = {
    SOURCE / "core" / "mail.py": (
        "mail_settings",
        "mail_settings_from_environ",
        "get_mailer",
        "_notifier",
    ),
    SOURCE / "app.py": ("create_app",),
    SOURCE / "core" / "settings.py": ("_refuse_development_only",),
    SOURCE / "admins" / "activity.py": ("record",),
}

# The same reads in a template, which has the request too.
IN_A_TEMPLATE: Final = re.compile(r"\.mail(?:er)?\b|\bnotif\w*\.on\b")


def reads_mail(node: ast.AST) -> TypeIs[ast.Name | ast.Attribute]:
    """Whether `node` reads a `.mail` attribute, as settings.mail, a
    `state.mailer`, `get_mailer`, or a Notifier's `.on` (`notify.on`)."""
    if isinstance(node, ast.Name):
        return node.id == "get_mailer"
    if not isinstance(node, ast.Attribute):
        return False
    owner = node.value
    match node.attr:
        case "mail":
            return True
        case "mailer":
            return isinstance(owner, ast.Attribute) and owner.attr == "state"
        case "on":
            return isinstance(owner, ast.Name) and owner.id.startswith("notif")
        case _:
            return False


def mail_reads(tree: ast.Module, _path: Path) -> list[int]:
    """The lines where reads_mail."""
    return [node.lineno for node in ast.walk(tree) if reads_mail(node)]


def test_only_core_mail_reads_the_mail_settings_or_the_mailer() -> None:
    found = offending(mail_reads, ALLOWED)
    assert found == {}, (
        "Ask whether mail can be sent through core/mail.py (can_send_mail, "
        f"MailOn, mail_settings; `mail_on` in templates): {found}"
    )


def test_no_template_reads_them() -> None:
    assert found_in_templates(IN_A_TEMPLATE) == [], "Templates read `mail_on`."


def test_a_read_by_hand_is_found(tmp_path: Path) -> None:
    module = tmp_path / "routes.py"
    module.write_text(
        "def a(request):\n"
        "    return request.app.state.settings.mail\n"
        "def b(request):\n"
        "    return request.app.state.mailer\n"
        "def c():\n"
        "    return Settings.from_environ().mail\n"
        "def d(notify):\n"
        "    return notify.on\n"
        "def e(mailer: Annotated[Mailer, Depends(get_mailer)]):\n"
        "    pass\n"
        "def f(settings, notify, loose, self):\n"
        "    return settings.mail_on, notify.mailer, loose.on, self.on\n"
    )
    assert sorted(outside(module, mail_reads, ALLOWED)) == [2, 4, 6, 8, 9]


def test_a_template_read_is_found() -> None:
    for markup in (
        "{% if request.app.state.settings.mail %}",
        "{{ request.app.state.mailer }}",
        "{% if notify.on %}",
    ):
        assert IN_A_TEMPLATE.search(markup), markup
    assert not IN_A_TEMPLATE.search(
        "{{ other.email }} {% if mail_on %} {{ loose.on | day(zone) }}"
    )
