from app.repair.repair_engine import get_repair, build_context, REPAIR_MODULES


def test_service_placeholder_filled():
    r = get_repair("systemd", "diagnose_service", {"SERVICE": "ssh.service"})
    assert r["success"]
    assert 'systemctl status "ssh.service" --no-pager' in r["solution"]["commands"]


def test_injection_values_never_reach_commands():
    for evil in ["x; rm -rf /", "$(reboot)", "a b", "--help", "../etc/passwd", "`id`"]:
        r = get_repair("systemd", "diagnose_service", {"SERVICE": evil})
        text = " ".join(r["solution"]["commands"])
        assert evil not in text
        assert "rm -rf" not in text


def test_info_commands_fall_back_when_no_context():
    r = get_repair("systemd", "diagnose_service")
    assert r["solution"]["commands"] == ["systemctl --failed --no-pager"]
    assert r["solution"]["skipped_commands"]


def test_action_requires_valid_parameter():
    assert not get_repair("packages", "reinstall_package")["success"]
    for evil in ["vim; reboot", "vim && id", "Vim", "-oFoo"]:
        assert not get_repair("packages", "reinstall_package", {"PACKAGE": evil})["success"]
    ok = get_repair("packages", "reinstall_package", {"PACKAGE": "vim"})
    assert ok["success"] and 'PKG="vim"' in ok["solution"]["command"]


def test_unknown_category_and_function():
    assert not get_repair("nope", "x")["success"]
    assert not get_repair("systemd", "does_not_exist")["success"]
    assert not get_repair("systemd", "_info")["success"]
    assert not get_repair("systemd", None)["success"]


def test_build_context():
    ctx = build_context({"unit": "ssh.service", "message": "E: Unable to locate package foo-bar"})
    assert ctx["SERVICE"] == "ssh.service" and ctx["PACKAGE"] == "foo-bar"
    ctx = build_context({"message": "Buffer I/O error on dev sda1, logical block 5"})
    assert ctx["DEVICE"] == "/dev/sda1"
    assert "SERVICE" not in build_context({"unit": "bad unit; id"})


def test_only_real_actions_have_commands():
    """Aksiyon (command) olanlar gerçekten sistemi değiştiren komutlar olmalı."""
    harmless = {"lsblk -f", "modinfo", "dmesg"}
    for name, module in REPAIR_MODULES.items():
        for attr in dir(module):
            if attr.startswith("_") or not callable(getattr(module, attr)):
                continue
            result = getattr(module, attr)()
            if "command" in result:
                assert result["requires_confirmation"] is True, (name, attr)
                assert not any(result["command"].startswith(h) for h in harmless), (name, attr)
