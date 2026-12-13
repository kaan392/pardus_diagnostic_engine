from app.core import pipeline
from app.rules.service_rules import get_service_rule

BOOT = [
    "Nov 12 10:00:00 pardus systemd[1]: Failed to start vboxadd.service - VirtualBox Guest Additions.",
    "Nov 12 10:00:01 pardus systemd[1]: Failed to start ghost.service - Missing.",
    "Nov 12 10:00:02 pardus kernel: Buffer I/O error on dev sda1, logical block 7",
    "-- Boot abc --",
    "Nov 12 10:00:03 pardus app[1]: tamamen alakasız bir hata",
]


def fake_diag(unit):
    if unit == "vboxadd.service":
        return {"success": False, "status": "", "error": None, "returncode": 3, "error_code": None,
                "logs": "kernel headers not found for target kernel 6.1"}
    return {"success": False, "status": "", "logs": "", "returncode": 4, "error_code": None,
            "error": f"Unit {unit} could not be found."}


def patch_all(monkeypatch):
    monkeypatch.setattr(pipeline, "collect_error_logs", lambda limit=100, since=None: {"success": True, "error": None, "logs": BOOT})
    monkeypatch.setattr(pipeline, "get_service_diagnostics", fake_diag)
    monkeypatch.setattr(pipeline, "run_info_commands",
                        lambda cmds: [{"command": c, "returncode": 0, "output": "ok", "timed_out": False, "skipped": False} for c in cmds])


def test_full_run(monkeypatch):
    patch_all(monkeypatch)
    data = pipeline.run_diagnosis()
    by_problem = {r["analysis"]["problem"]: r for r in data["results"]}

    vbox = by_problem["kernel_reboot_required"]
    assert vbox["analysis"]["category"] == "kernel"
    assert vbox["repair"]["success"] and vbox["repair"]["solution"]["requires_reboot"]

    ghost = by_problem["service_not_found"]
    assert ghost["repair"] is None                      # ignore -> onarım yok

    storage = by_problem["storage_buffer_io_error"] if "storage_buffer_io_error" in by_problem else by_problem["block_device_buffer_error"]
    assert storage["analysis"]["category"] == "storage"
    assert storage["diagnostic_output"][0]["output"] == "ok"
    assert len(data["results"]) == 3                    # gürültü ve alakasız satır elendi


def test_actionable_collection(monkeypatch):
    patch_all(monkeypatch)
    results = pipeline.run_diagnosis()["results"]
    actions, reboot = pipeline.collect_actionable(results)
    assert reboot is True
    assert actions == []                                # bilgi komutları "onarım" sayılmaz


def test_category_solution_pair_stays_consistent(monkeypatch):
    patch_all(monkeypatch)
    for item in pipeline.run_diagnosis()["results"]:
        if item["repair"] is not None:
            assert item["repair"]["success"], item["repair"]


def test_one_group_crash_does_not_abort_scan(monkeypatch):
    patch_all(monkeypatch)
    real = pipeline.analyze_group

    def flaky(group, *a, **k):
        if group.get("unit") == "ghost.service":
            raise ValueError("patladı")
        return real(group, *a, **k)

    monkeypatch.setattr(pipeline, "analyze_group", flaky)
    results = pipeline.run_diagnosis()["results"]
    assert len(results) == 3
    assert any("patladı" in r["root_cause"]["explanation"] for r in results)


def test_log_failure_raises(monkeypatch):
    monkeypatch.setattr(pipeline, "collect_error_logs", lambda limit=100, since=None: {"success": False, "error": "yok", "logs": []})
    try:
        pipeline.run_diagnosis()
    except RuntimeError as exc:
        assert "yok" in str(exc)
    else:
        raise AssertionError("RuntimeError bekleniyordu")


def test_rule_carries_category():
    rule = get_service_rule({"problem": "missing_kernel_headers", "category": "systemd", "solution": "diagnose_service"})
    assert rule["category"] == "kernel" and rule["action"] == "install_kernel_headers"
    rule = get_service_rule({"problem": "x", "category": "storage", "solution": "check_disk_usage"})
    assert (rule["category"], rule["action"]) == ("storage", "check_disk_usage")


def test_since_is_passed_to_log_collector(monkeypatch):
    seen = {}

    def fake_collect(limit=100, since=None):
        seen["since"] = since
        return {"success": True, "error": None, "logs": []}

    monkeypatch.setattr(pipeline, "collect_error_logs", fake_collect)
    pipeline.run_diagnosis(since="2026-12-09 19:45:00")
    assert seen["since"] == "2026-12-09 19:45:00"


def test_journalctl_since_flag(monkeypatch):
    from app.collectors import logs
    calls = []

    class R:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(logs.subprocess, "run", lambda cmd, **k: calls.append(cmd) or R())
    logs.collect_error_logs(since="2026-12-09 19:45:00")
    logs.collect_error_logs()
    assert "--since" in calls[0] and "2026-12-09 19:45:00" in calls[0]
    assert "--since" not in calls[1]
