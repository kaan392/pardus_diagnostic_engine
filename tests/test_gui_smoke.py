import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from app.gui.simple_app_window import AppWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_window_builds_and_kb_search_keeps_scan_results(app):
    win = AppWindow()
    assert win.knowledge_box.count() > 400
    assert not win.bulk_repair_btn.isEnabled()

    fake = [{
        "group": {"count": 2},
        "analysis": {"category": "storage", "problem": "disk_full", "severity": "high", "confidence": 0.9, "message": "m"},
        "root_cause": {"explanation": "x"},
        "rule": {"action": "check_disk_usage", "reason": "r"},
        "repair": {"success": True, "solution": {"description": "d", "commands": ["df -h"], "requires_confirmation": False}},
        "diagnostic_output": [{"command": "df -h", "output": "Filesystem"}],
    }]
    win.diagnostic_finished({"results": fake})
    assert win.issue_list.count() == 1
    assert not win.bulk_repair_btn.isEnabled()          # sadece bilgi komutu var

    win.search.setText("sudoers")                       # arama tarama sonuçlarını silmemeli
    assert win.issue_list.count() == 1
    assert 0 < win.knowledge_box.count() < 10

    win.show_issue_detail(win.knowledge_box.item(0))
    assert "Açıklama" in win.detail_box.toPlainText()
    win.show_issue_detail(win.issue_list.item(0))
    assert "Tanı çıktısı" in win.detail_box.toPlainText()
    win.system_timer.stop()


def test_bulk_button_enabled_for_real_action(app):
    win = AppWindow()
    fake = [{
        "group": {"count": 1},
        "analysis": {"category": "packages", "problem": "dpkg_interrupted", "severity": "high", "confidence": 0.8, "message": ""},
        "root_cause": {"explanation": ""}, "rule": {"action": "configure_dpkg"},
        "repair": {"success": True, "solution": {"description": "d", "command": "sudo dpkg --configure -a", "requires_confirmation": True}},
        "diagnostic_output": [],
    }]
    win.diagnostic_finished({"results": fake})
    assert win.bulk_repair_btn.isEnabled() and len(win.pending_actions) == 1
    win.system_timer.stop()
