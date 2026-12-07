import pytest

from app.repair import executor
from app.repair.executor import is_safe_readonly, run_info_commands, strip_sudo
from app.repair.repair_engine import REPAIR_MODULES


@pytest.mark.parametrize("cmd", [
    "systemctl status ssh --no-pager", "ls -l /dev/dri/", "dmesg -T | grep -Ei 'killed process|oom'",
    "journalctl -k -b -p err --no-pager", "sudo -l", "sudo visudo -c", "apt-get -s autoremove | tail -n 20",
    "modprobe --show-depends nvidia", "ls /x 2>/dev/null",
])
def test_safe_commands_allowed(cmd):
    assert is_safe_readonly(cmd)[0], cmd


@pytest.mark.parametrize("cmd", [
    "sudo reboot", "reboot", "loginctl lock-sessions", "echo x > /etc/passwd", "rm -rf /tmp/x",
    "systemctl restart ssh", "apt-get install vim", "apt update", "dpkg --configure -a",
    "sudo apt-get install -y x", "chmod 777 /", "kill -9 1", "modprobe nvidia", "", "eval ls",
])
def test_dangerous_commands_blocked(cmd):
    assert not is_safe_readonly(cmd)[0], cmd


def test_every_info_command_in_project_is_safe():
    """Tüm repair modüllerindeki bilgi komutları salt okunur olmalı."""
    for name, module in REPAIR_MODULES.items():
        for attr in dir(module):
            if attr.startswith("_") or not callable(getattr(module, attr)):
                continue
            for command in getattr(module, attr)().get("commands", []):
                assert is_safe_readonly(command)[0], f"{name}.{attr}: {command}"


def test_run_info_commands_runs_and_blocks():
    out = run_info_commands(["echo merhaba", "reboot"])
    assert out[0]["output"] == "merhaba" and out[0]["returncode"] == 0
    assert out[1]["skipped"] and out[1]["returncode"] is None


def test_timeout_kills_command():
    out = run_info_commands(["sleep 5"], timeout=1)
    assert out[0]["timed_out"]


def test_strip_sudo_only_at_command_position():
    assert strip_sudo("sudo apt update") == "apt update"
    assert strip_sudo("sudo rm -x && sudo apt update") == "rm -x && apt update"
    assert strip_sudo("sudo apt-get install -y sudo") == "apt-get install -y sudo"


def test_run_action_plain_and_audit(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "AUDIT_LOG", tmp_path / "repair.log")
    result = executor.run_action("echo selam")
    assert result["returncode"] == 0 and "selam" in result["output"]
    assert "echo selam" in (tmp_path / "repair.log").read_text()


def test_run_batch_user_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "AUDIT_LOG", tmp_path / "repair.log")
    res = executor.run_batch(["echo bir", "exit 3"])
    assert [r["returncode"] for r in res] == [0, 3]


def test_batch_output_parser():
    text = "@@START 1\nhello\n@@RC 1 0\n@@START 2\nboom\n@@RC 2 5\n"
    assert executor._parse_batch_output(text, 2) == [(0, "hello"), (5, "boom")]
    assert executor._parse_batch_output("", 1) == [(None, "")]
