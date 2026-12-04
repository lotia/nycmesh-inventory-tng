"""mise-tasks/phone-lan: Caddy publishes the app on the local address only
while the task runs, and goes on Ctrl-C or a failure. Run in a copy of the
script beside a compose that records what it was asked, with a uv that
answers for devtools and a sleep that presses Ctrl-C."""

import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Final

import pytest

from inventory_tng.core.local_env import CLONE

SCRIPT: Final = CLONE / "mise-tasks" / "phone-lan"
# A shell's exit status after Ctrl-C, which the task gives on TERM too.
INTERRUPTED: Final = 128 + signal.SIGINT

pytestmark = pytest.mark.clone

# devtools' answers: the address, then each port asked for.
UV: Final = """#!/bin/sh
case "$*" in
  *lan-address*) echo 192.168.1.20 ;;
  *INVENTORY_APP_PORT*) echo 8002 ;;
  *INVENTORY_LAN_PORT*) echo 8443 ;;
esac
"""
# Each call, with the settings compose would publish by; FAIL makes one
# such call fail, and RUNNING is what ps answers.
COMPOSE: Final = """#!/bin/sh
echo "$INVENTORY_LAN_ADDRESS:$INVENTORY_LAN_PORT $INVENTORY_APP_PORT" \\
  "$FORWARDED_ALLOW_IPS $*" >> "$LOG"
case "$*" in *"$FAIL"*) [ -n "$FAIL" ] && exit 1 ;; esac
case "$*" in *" ps "*) echo "$RUNNING" ;; esac
exit 0
"""
# Ctrl-C, as the terminal sends it to the task, or SIGNAL, then a sleep
# longer than the run's timeout, which the task must end too.
SLEEP: Final = '#!/bin/sh\nkill -"$SIGNAL" "$PPID"\nexec "$SLEEP" 60\n'


def run(
    tmp_path: Path, fail: str = "", running: str = "", signal: str = "INT"
) -> tuple[subprocess.CompletedProcess, list]:
    tasks = tmp_path / "mise-tasks"
    tools = tmp_path / "bin"
    tasks.mkdir()
    tools.mkdir()
    shutil.copy(SCRIPT, tasks / "phone-lan")
    for folder, name, text in (
        (tasks, "compose", COMPOSE),
        (tools, "uv", UV),
        (tools, "sleep", SLEEP),
    ):
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    dirname = shutil.which("dirname")
    assert dirname is not None
    (tools / "dirname").symlink_to(dirname)
    bash = shutil.which("bash")
    sleep = shutil.which("sleep")
    assert bash is not None
    assert sleep is not None
    log = tmp_path / "compose.log"
    done = subprocess.run(
        [bash, str(tasks / "phone-lan")],
        env={
            "PATH": str(tools),
            "HOME": os.environ.get("HOME", str(tmp_path)),
            "LOG": str(log),
            "FAIL": fail,
            "RUNNING": running,
            "SIGNAL": signal,
            "SLEEP": sleep,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return done, log.read_text().splitlines()


def test_it_serves_on_the_local_address_until_ctrl_c(tmp_path: Path) -> None:
    done, calls = run(tmp_path)
    assert done.returncode == INTERRUPTED
    assert "On a phone on this network: https://192.168.1.20:8443" in done.stdout
    settings = "192.168.1.20:8443 8002 * --profile lan"
    code = (
        "python -m inventory_tng.manage registration-codes create --uses 1 "
        "--days 1 --label phone --base-url https://192.168.1.20:8443"
    )
    assert calls == [
        f"{settings} ps --status running --quiet caddy",
        f"{settings} up -d --build --wait app",
        f"{settings} up -d --force-recreate --no-deps caddy",
        f"{settings} exec -T app {code}",
        f"{settings} rm -sf caddy",
    ]


def test_a_failure_removes_caddy_too(tmp_path: Path) -> None:
    done, calls = run(tmp_path, fail="exec")
    assert done.returncode == 1
    assert calls[-1].endswith("--profile lan rm -sf caddy")
    assert "Ctrl-C" not in done.stdout


def test_a_signal_to_the_task_alone_stops_it_at_once(tmp_path: Path) -> None:
    """As from kill: not only after the sleep it waits on ends."""
    done, calls = run(tmp_path, signal="TERM")
    assert done.returncode == INTERRUPTED
    assert calls[-1].endswith("--profile lan rm -sf caddy")


def test_a_second_run_leaves_the_first_s_caddy_alone(tmp_path: Path) -> None:
    done, calls = run(tmp_path, running="0123abcd")
    assert done.returncode == 1
    assert "Caddy already runs here" in done.stderr
    assert [call.split(" ", 3)[3] for call in calls] == [
        "--profile lan ps --status running --quiet caddy"
    ]
