import html
import json
import os
import time

from PyQt5.QtCore import Qt, QThread, QTimer
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QProgressBar,
    QLineEdit,
    QMessageBox,
    QListWidget,
    QListWidgetItem,
    QTabWidget,
    QSplitter,
)

from app.gui.workers import DiagnosticWorker, BulkRepairWorker
from app.collectors.system import collect_system_info
from app.collectors.hardware import collect_hardware_info
from app.analyzers.issue_details import build_issue_details
from app.core.pipeline import collect_actionable
from app.repair.executor import reboot_system

MAX_OUTPUT_IN_DETAIL = 1200

# ----------------------------------------------------------------------
# Tema
# ----------------------------------------------------------------------

BG = "#0f1523"
PANEL = "#171e2e"
PANEL_ALT = "#1c2438"
BORDER = "#2a3450"
TEXT = "#e4eaff"
MUTED = "#8b97b8"
ACCENT = "#7c9cff"
GREEN = "#44c78b"
AMBER = "#ffc857"
RED = "#ff6b6b"

SEVERITY_COLORS = {
    "CRITICAL": RED,
    "HIGH": RED,
    "MEDIUM": AMBER,
    "INFO": ACCENT,
}

EMPTY_DETAIL_HTML = (
    f"<div style='color:{MUTED}; margin-top:24px;' align='center'>"
    "<h3 style='color:" + TEXT + ";'>Henüz bir sorun seçilmedi</h3>"
    "<p>Soldaki listeden bir kayıt seçin; açıklama, önerilen eylem ve<br>"
    "tanı çıktısı burada görünecek.</p></div>"
)

APP_STYLE = f"""
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {PANEL_ALT}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QMessageBox, QDialog {{ background: {PANEL}; }}
QMessageBox QLabel {{ color: {TEXT}; background: transparent; }}
QMessageBox QPushButton, QDialog QPushButton {{
    background: {PANEL_ALT}; color: {TEXT}; border: 1px solid {BORDER};
    min-width: 84px; padding: 7px 16px; font-weight: bold;
}}
QMessageBox QPushButton:hover, QDialog QPushButton:hover {{ background: #26335a; border-color: {ACCENT}; }}
QMessageBox QPushButton:default {{ background: {ACCENT}; color: #0c1226; border-color: {ACCENT}; }}
QMessageBox QPushButton:default:hover {{ background: #9bb4ff; }}

QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}

QPushButton {{
    border: none; border-radius: 8px; padding: 9px 18px; font-weight: bold;
}}
QPushButton#primary {{ background: {ACCENT}; color: #0c1226; }}
QPushButton#primary:hover {{ background: #9bb4ff; }}
QPushButton#primary:disabled {{ background: #2a3350; color: #6a76a0; }}
QPushButton#success {{ background: {GREEN}; color: #0b1b14; }}
QPushButton#success:hover {{ background: #5fd9a2; }}
QPushButton#success:disabled {{ background: #22302b; color: #5e7068; }}
QPushButton#ghost {{
    background: transparent; color: {MUTED}; font-weight: normal; padding: 4px 8px;
}}
QPushButton#ghost:hover {{ color: {TEXT}; }}

QTextEdit, QLineEdit {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px;
    selection-background-color: {ACCENT}; selection-color: #0c1226;
}}
QLineEdit:focus {{ border: 1px solid {ACCENT}; }}
QTextEdit#log {{ background: #0b111c; color: #8ae7a2; font-family: monospace; font-size: 12px; }}

QListWidget {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; outline: none; padding: 4px;
}}
QListWidget::item {{ padding: 9px 8px; border-radius: 6px; margin: 1px 0; }}
QListWidget::item:hover {{ background: {PANEL_ALT}; }}
QListWidget::item:selected {{ background: #26335a; color: #ffffff; }}

QTabWidget::pane {{ border: none; top: -1px; }}
QTabWidget::tab-bar {{ left: 2px; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 8px 16px; margin-right: 4px;
    border-bottom: 2px solid transparent; font-weight: bold;
}}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QSplitter::handle {{ background: transparent; width: 10px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #3b4870; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""


def bar_style(color, height=6):
    return (
        f"QProgressBar {{ background: #232c44; border: none; border-radius: {height // 2}px; }}"
        f"QProgressBar::chunk {{ background: {color}; border-radius: {height // 2}px; }}"
    )


def level_color(percent):
    if percent >= 85:
        return RED
    if percent >= 60:
        return AMBER
    return GREEN


def esc(value):
    return html.escape(str(value if value is not None else ""))


class AppWindow(QMainWindow):
    _SEVERITY_MAP = {
        "critical": "CRITICAL",
        "high": "HIGH",
        "medium": "MEDIUM",
    }

    @staticmethod
    def normalize_severity(severity):
        return AppWindow._SEVERITY_MAP.get((severity or "low").lower(), "INFO")

    @staticmethod
    def build_issue_summary(detail):
        return detail.get("explanation", "Sorun açıklaması mevcut değil.")

    @staticmethod
    def severity_icon(severity):
        if severity in ("CRITICAL", "HIGH"):
            return "🔴"
        if severity == "MEDIUM":
            return "🟡"
        return "🔵"

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Pardus Diagnostic Engine")
        self.resize(1120, 760)
        self.setMinimumSize(920, 620)

        self.diagnostic_thread = None
        self.diagnostic_worker = None
        self.diagnostic_results = []
        self.knowledge_items = []

        self.pending_actions = []
        self.pending_reboot = False
        self._rescan_after_repair = False
        self._scan_since = None
        self._repair_finished_at = None
        self._last_stats = None
        self._bar_colors = {}

        self.repair_thread = None
        self.repair_worker = None

        self.build_ui()
        self.load_knowledge()
        self.refresh_summary()

        # Sistem monitörü: her 2 saniyede bir sadece sistem bilgilerini güncelle
        self.system_timer = QTimer(self)
        self.system_timer.timeout.connect(self.update_system_info_only)
        self.system_timer.start(2000)

    # ------------------------------------------------------------------
    # Arayüz
    # ------------------------------------------------------------------

    def make_stat_card(self, title):
        card = QFrame()
        card.setObjectName("card")

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(4)

        caption = QLabel(title)
        caption.setStyleSheet(f"color: {MUTED}; font-size: 11px; font-weight: bold;")

        value = QLabel("-")
        value.setStyleSheet("font-size: 24px; font-weight: bold;")

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setStyleSheet(bar_style(GREEN))

        layout.addWidget(caption)
        layout.addWidget(value)
        layout.addWidget(bar)

        return card, value, bar

    def build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        self.setStyleSheet(APP_STYLE)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(14)

        # ---- Başlık + butonlar
        header = QHBoxLayout()
        header.setSpacing(10)

        titles = QVBoxLayout()
        titles.setSpacing(2)

        self.title = QLabel("Pardus Diagnostic Engine")
        self.title.setStyleSheet("font-size: 22px; font-weight: bold;")
        self.subtitle = QLabel("")
        self.subtitle.setStyleSheet(f"color: {MUTED}; font-size: 12px;")

        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        header.addLayout(titles)
        header.addStretch()

        self.scan_btn = QPushButton("Sistemi Tara")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.setCursor(Qt.PointingHandCursor)
        self.scan_btn.clicked.connect(self.start_diagnostic)
        header.addWidget(self.scan_btn)

        self.bulk_repair_btn = QPushButton("Tümünü Onar")
        self.bulk_repair_btn.setObjectName("success")
        self.bulk_repair_btn.setCursor(Qt.PointingHandCursor)
        self.bulk_repair_btn.setEnabled(False)
        self.bulk_repair_btn.clicked.connect(self.start_bulk_repair)
        header.addWidget(self.bulk_repair_btn)

        layout.addLayout(header)

        # ---- CPU / RAM / Disk kartları
        stats = QHBoxLayout()
        stats.setSpacing(12)

        cpu_card, self.cpu_value, self.cpu_bar = self.make_stat_card("İŞLEMCİ")
        ram_card, self.ram_value, self.ram_bar = self.make_stat_card("BELLEK")
        disk_card, self.disk_value, self.disk_bar = self.make_stat_card("DİSK")

        for card in (cpu_card, ram_card, disk_card):
            stats.addWidget(card, 1)

        layout.addLayout(stats)

        # ---- İlerleme (ince çubuk + durum satırı + günlük anahtarı)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setStyleSheet(bar_style(ACCENT))
        layout.addWidget(self.progress)

        status_row = QHBoxLayout()
        self.status_label = QLabel("Hazır. Taramayı başlatmak için 'Sistemi Tara'ya basın.")
        self.status_label.setStyleSheet(f"color: {MUTED};")
        status_row.addWidget(self.status_label, 1)

        self.log_toggle = QPushButton("Günlüğü göster ▸")
        self.log_toggle.setObjectName("ghost")
        self.log_toggle.setCursor(Qt.PointingHandCursor)
        self.log_toggle.clicked.connect(self.toggle_log)
        status_row.addWidget(self.log_toggle)

        layout.addLayout(status_row)

        self.log = QTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(130)
        self.log.setVisible(False)
        layout.addWidget(self.log)

        # ---- Ana alan: sol liste / sağ detay
        self.issue_list = QListWidget()
        self.issue_list.setSpacing(1)

        self.knowledge_box = QListWidget()
        self.knowledge_box.setSpacing(1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Bilgi tabanında ara...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_knowledge)

        # Tarama sonuçları sekmesi: özet satırı + liste
        results_page = QWidget()
        results_layout = QVBoxLayout(results_page)
        results_layout.setContentsMargins(0, 10, 0, 0)
        results_layout.setSpacing(8)

        self.result_summary = QLabel("Henüz tarama yapılmadı.")
        self.result_summary.setStyleSheet(f"color: {MUTED};")
        results_layout.addWidget(self.result_summary)
        results_layout.addWidget(self.issue_list, 1)

        # Bilgi tabanı sekmesi: arama kutusu burada (sekmeye ait)
        self.kb_page = QWidget()
        kb_layout = QVBoxLayout(self.kb_page)
        kb_layout.setContentsMargins(0, 10, 0, 0)
        kb_layout.setSpacing(8)
        kb_layout.addWidget(self.search)
        kb_layout.addWidget(self.knowledge_box, 1)

        self.tabs = QTabWidget()
        self.tabs.addTab(results_page, "Tarama Sonuçları")
        self.tabs.addTab(self.kb_page, "Bilgi Tabanı")
        self.tabs.setMinimumWidth(340)

        self.detail_box = QTextEdit()
        self.detail_box.setReadOnly(True)
        # Paragraf boşluklarını daralt (bölümler arası boşluk fazla geniş görünüyordu)
        self.detail_box.document().setDefaultStyleSheet(
            "p { margin-top: 3px; margin-bottom: 3px; } "
            "ul { margin-top: 2px; margin-bottom: 2px; }"
        )
        self.detail_box.setHtml(EMPTY_DETAIL_HTML)
        self.detail_box.setMinimumWidth(380)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(self.tabs)
        self.splitter.addWidget(self.detail_box)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 6)
        self.splitter.setSizes([420, 640])
        layout.addWidget(self.splitter, 1)

        self.issue_list.itemClicked.connect(self.show_issue_detail)
        self.issue_list.currentItemChanged.connect(
            lambda current, _previous: self.show_issue_detail(current)
        )
        self.knowledge_box.itemClicked.connect(self.show_issue_detail)
        self.knowledge_box.currentItemChanged.connect(
            lambda current, _previous: self.show_issue_detail(current)
        )

    def toggle_log(self):
        visible = not self.log.isVisible()
        self.log.setVisible(visible)
        self.log_toggle.setText("Günlüğü gizle ▾" if visible else "Günlüğü göster ▸")

    def set_status(self, message, color=None):
        self.status_label.setText(message)
        self.status_label.setStyleSheet(f"color: {color or MUTED};")

    def set_progress_color(self, color):
        self.progress.setStyleSheet(bar_style(color))

    # ------------------------------------------------------------------
    # Sistem özeti
    # ------------------------------------------------------------------

    def read_stats(self):
        system = collect_system_info()
        hardware = collect_hardware_info()
        return {
            "subtitle": (
                f"{system.get('os', '-')} · Kernel {system.get('kernel', '-')}"
                f" · {system.get('architecture', '-')}"
            ),
            "cpu": float(hardware.get("cpu_usage_percent", 0) or 0),
            "ram": float(hardware.get("ram_used_percent", 0) or 0),
            "disk": float(hardware.get("disk_used_percent", 0) or 0),
        }

    def _set_card(self, key, value_label, bar, percent):
        value_label.setText(f"{percent:.0f}%")
        bar.setValue(int(percent))

        color = level_color(percent)
        if self._bar_colors.get(key) != color:
            self._bar_colors[key] = color
            bar.setStyleSheet(bar_style(color))

    def refresh_summary(self):
        try:
            stats = self.read_stats()
        except Exception as exc:
            self.subtitle.setText(f"Sistem bilgileri alınamadı: {exc}")
            return

        self._last_stats = stats
        self.subtitle.setText(stats["subtitle"])
        self._set_card("cpu", self.cpu_value, self.cpu_bar, stats["cpu"])
        self._set_card("ram", self.ram_value, self.ram_bar, stats["ram"])
        self._set_card("disk", self.disk_value, self.disk_bar, stats["disk"])

    def update_system_info_only(self):
        """Sadece sistem bilgilerini güncelle - hafif ve bloklamayan işlem"""
        try:
            stats = self.read_stats()
        except Exception:
            return

        if stats != self._last_stats:
            self._last_stats = stats
            self.subtitle.setText(stats["subtitle"])
            self._set_card("cpu", self.cpu_value, self.cpu_bar, stats["cpu"])
            self._set_card("ram", self.ram_value, self.ram_bar, stats["ram"])
            self._set_card("disk", self.disk_value, self.disk_bar, stats["disk"])

    # ------------------------------------------------------------------
    # Tarama
    # ------------------------------------------------------------------

    def start_diagnostic(self):
        if self.diagnostic_thread or self.repair_thread:
            return

        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Taranıyor...")
        self.bulk_repair_btn.setEnabled(False)
        self.progress.setValue(0)
        self.set_progress_color(ACCENT)
        self.set_status("Sistem taraması başlatılıyor...")
        self.log.clear()
        self.issue_list.clear()
        self.result_summary.setText("Taranıyor...")
        self.detail_box.setHtml(EMPTY_DETAIL_HTML)
        self.log.append("Sistem taraması başlatılıyor...")

        # Onarım sonrası doğrulama taramasında yalnızca onarımdan SONRAKİ
        # kayıtlar taranır (aynı boot'un eski hata kayıtları tekrar görünmesin).
        since = self._scan_since
        self._scan_since = None

        if since:
            self.log.append(f"Doğrulama taraması: yalnızca {since} sonrası kayıtlar taranıyor.")

        self.diagnostic_thread = QThread()
        self.diagnostic_worker = DiagnosticWorker(since=since)
        self.diagnostic_worker.moveToThread(self.diagnostic_thread)

        self.diagnostic_thread.started.connect(self.diagnostic_worker.run)
        self.diagnostic_worker.progress_changed.connect(self.update_progress)
        self.diagnostic_worker.result_ready.connect(self.diagnostic_finished)
        self.diagnostic_worker.error_occurred.connect(self.worker_error)
        self.diagnostic_worker.finished.connect(self.diagnostic_thread.quit)
        self.diagnostic_worker.finished.connect(self.diagnostic_worker.deleteLater)
        self.diagnostic_thread.finished.connect(self.diagnostic_thread.deleteLater)
        self.diagnostic_thread.finished.connect(self.diagnostic_thread_done)

        self.diagnostic_thread.start()

    def update_progress(self, value, message):
        self.progress.setValue(value)
        self.set_status(f"%{value} · {message}")
        self.log.append(f"[{value:03d}%] {message}")

    def diagnostic_finished(self, data):
        self.diagnostic_results = data.get("results", [])

        # Yalnızca gerçekten çalıştırılabilir komutu olan çözümler (veya
        # yeniden başlatma gerektirenler) "Tümünü Onar"ı etkinleştirir.
        self.pending_actions, self.pending_reboot = collect_actionable(
            self.diagnostic_results
        )

        has_repair = bool(self.pending_actions) or self.pending_reboot
        self.bulk_repair_btn.setEnabled(has_repair)

        if has_repair:
            self.bulk_repair_btn.setToolTip("Bulunan sorunlar için otomatik onarım uygular.")
            self.set_status(
                f"Tarama tamamlandı · {len(self.diagnostic_results)} kayıt, "
                "otomatik onarım uygulanabilir.", GREEN
            )
        else:
            self.bulk_repair_btn.setToolTip(
                "Otomatik onarım gerektiren sorun yok: bulunan kayıtlar "
                "yalnızca bilgilendirme amaçlı veya el ile inceleme gerektiriyor."
            )
            if self.diagnostic_results:
                self.set_status(
                    "Tarama tamamlandı · otomatik onarım gerektiren sorun yok "
                    "(kayıtlar bilgilendirme/inceleme amaçlı).", MUTED
                )
                self.log.append(
                    "Otomatik onarım gerektiren sorun bulunamadı; kayıtlar yalnızca "
                    "bilgilendirme/inceleme amaçlı. Ayrıntılar için bir sonuca tıklayın."
                )
            else:
                self.set_status("Tarama tamamlandı · sorun bulunamadı.", GREEN)

        self.set_progress_color(GREEN)
        self.render_results()

    def diagnostic_thread_done(self):
        self.diagnostic_thread = None
        self.diagnostic_worker = None
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Sistemi Tara")

    # ------------------------------------------------------------------
    # Sonuçların gösterimi
    # ------------------------------------------------------------------

    def build_result_detail(self, result):
        group = result.get("group", {})
        analysis = result.get("analysis", {})
        root = result.get("root_cause", {})
        rule = result.get("rule", {})
        repair = result.get("repair")

        category = analysis.get("category", "unknown")
        problem = analysis.get("problem", "unknown")
        severity = self.normalize_severity(analysis.get("severity", "low"))
        confidence = int(float(analysis.get("confidence", 0)) * 100)
        action = rule.get("action", "manual_review")

        info = build_issue_details(
            category.lower(),
            problem,
            analysis.get("message", ""),
            action,
        )

        unit = analysis.get("unit")

        detail = {
            "category": category.upper(),
            "problem": problem,
            "unit": unit,
            "severity": severity,
            "confidence": confidence,
            "count": group.get("count", 1),
            "explanation": info["explanation"],
            "action": info["action"],
            "root_explanation": root.get("explanation", ""),
            "reason": rule.get("reason", ""),
            "diagnostic_output": result.get("diagnostic_output", []),
        }

        if repair is not None:
            if repair.get("success"):
                solution = repair.get("solution", {})
                detail["repair_description"] = solution.get("description", "")
                detail["command"] = solution.get("command")
                detail["commands"] = solution.get("commands", [])
                detail["manual_steps"] = solution.get("manual_steps", [])
                detail["requires_reboot"] = solution.get("requires_reboot", False)
            else:
                detail["repair_error"] = repair.get("error", "")

        return detail

    def render_results(self):
        self.issue_list.clear()

        if not self.diagnostic_results:
            self.result_summary.setText("Sorun bulunamadı ✓")
            self.detail_box.setHtml(
                f"<div align='center' style='margin-top:24px;'>"
                f"<h3 style='color:{GREEN};'>Sorun bulunamadı ✓</h3>"
                f"<p style='color:{MUTED};'>Bu taramada hata kaydı tespit edilmedi.</p></div>"
            )
            return

        counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "INFO": 0}

        for result in self.diagnostic_results:
            detail = self.build_result_detail(result)
            icon = self.severity_icon(detail["severity"])
            counts[detail["severity"]] += 1

            title = detail["problem"] + (f" ({detail['unit']})" if detail.get("unit") else "")

            item = QListWidgetItem(f"{icon}  {title}")
            item.setToolTip(f"{detail['category']} · {detail['severity']} · Güven %{detail['confidence']}")
            item.setForeground(QColor(TEXT))
            item.setData(Qt.UserRole, detail)
            self.issue_list.addItem(item)

        high = counts["CRITICAL"] + counts["HIGH"]
        parts = [f"{len(self.diagnostic_results)} kayıt"]
        if high:
            parts.append(f"{high} yüksek")
        if counts["MEDIUM"]:
            parts.append(f"{counts['MEDIUM']} orta")
        if counts["INFO"]:
            parts.append(f"{counts['INFO']} bilgi")
        self.result_summary.setText(" · ".join(parts))

        self.tabs.setCurrentIndex(0)
        self.issue_list.setCurrentRow(0)
        self.show_issue_detail(self.issue_list.currentItem())

    @staticmethod
    def format_output(entries):
        blocks = []

        for entry in entries:
            text = entry.get("output", "")
            if len(text) > MAX_OUTPUT_IN_DETAIL:
                text = text[:MAX_OUTPUT_IN_DETAIL] + "\n... (kısaltıldı)"
            blocks.append(f"$ {entry.get('command', '')}\n{text}")

        return "\n\n".join(blocks)

    @staticmethod
    def badge(text, color):
        return (
            f"<span style='background-color:{color}; color:#0c1226; font-weight:bold;'>"
            f"&nbsp;{esc(text)}&nbsp;</span>"
        )

    def build_detail_html(self, detail):
        color = SEVERITY_COLORS.get(detail.get("severity", "INFO"), ACCENT)

        def section(title, body):
            return (
                f"<p style='margin-top:14px; margin-bottom:2px; color:{MUTED}; "
                f"font-size:11px;'><b>{esc(title)}</b></p>{body}"
            )

        def code(text):
            return (
                f"<pre style='background-color:#0b111c; color:#8ae7a2; "
                f"font-family:monospace; font-size:12px;'>{esc(text)}</pre>"
            )

        badges = [
            self.badge(detail.get("severity", "LOW"), color),
            self.badge(detail.get("category", "UNKNOWN"), "#3b4870"),
        ]
        meta = []
        if detail.get("unit"):
            meta.append(f"Unit: {esc(detail['unit'])}")
        # Bilgi tabanı kayıtlarında güven skoru yoktur
        if detail.get("confidence") is not None:
            meta.append(f"Güven: %{esc(detail['confidence'])}")
        if detail.get("count"):
            meta.append(f"Tekrar: {esc(detail['count'])}")

        parts = [
            f"<h2 style='margin-bottom:4px;'>{esc(detail.get('problem', 'Bilinmeyen sorun'))}</h2>",
            "<p>" + "&nbsp;".join(badges)
            + (f"&nbsp;&nbsp;<span style='color:{MUTED};'>" + " · ".join(meta) + "</span>" if meta else "")
            + "</p>",
            section("Açıklama", f"<p>{esc(self.build_issue_summary(detail))}</p>"),
            section("Önerilen eylem", f"<p>{esc(detail.get('action', 'Manuel kontrol önerilir.'))}</p>"),
        ]

        if detail.get("reason"):
            parts.append(section("Gerekçe", f"<p>{esc(detail['reason'])}</p>"))

        solution = []
        if detail.get("repair_description"):
            solution.append(f"<p>{esc(detail['repair_description'])}</p>")
        if detail.get("command"):
            solution.append(
                f"<p style='color:{AMBER};'>Bu komut sistemde değişiklik yapar; çalıştırmadan önce onayınız istenir.</p>"
                + code("$ " + detail["command"])
            )
        if detail.get("requires_reboot"):
            solution.append(f"<p style='color:{AMBER};'>Bu çözüm sistemin yeniden başlatılmasını gerektirir.</p>")
        if detail.get("manual_steps"):
            steps = "".join(f"<li>{esc(step)}</li>" for step in detail["manual_steps"])
            solution.append(f"<p>Elle yapılacaklar:</p><ul>{steps}</ul>")
        if solution:
            parts.append(section("Çözüm", "".join(solution)))

        if detail.get("repair_error"):
            parts.append(section("Onarım bilgisi", f"<p>{esc(detail['repair_error'])}</p>"))

        if detail.get("diagnostic_output"):
            blocks = []
            for entry in detail["diagnostic_output"]:
                text = entry.get("output", "")
                if len(text) > MAX_OUTPUT_IN_DETAIL:
                    text = text[:MAX_OUTPUT_IN_DETAIL] + "\n... (kısaltıldı)"
                blocks.append(code(f"$ {entry.get('command', '')}\n{text}"))
            parts.append(section("Tanı çıktısı", "".join(blocks)))

        return "".join(parts)

    def show_issue_detail(self, item):
        if item is None:
            self.detail_box.setHtml(EMPTY_DETAIL_HTML)
            return

        detail = item.data(Qt.UserRole)
        if not detail:
            self.detail_box.setPlainText("Detay bilgisi yok.")
            return

        self.detail_box.setHtml(self.build_detail_html(detail))

    # ------------------------------------------------------------------
    # Bilgi tabanı
    # ------------------------------------------------------------------

    def load_knowledge(self):
        base = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "knowledge_base"))
        self.knowledge_items = []

        if not os.path.isdir(base):
            return

        for filename in sorted(os.listdir(base)):
            if not filename.endswith(".json"):
                continue
            path = os.path.join(base, filename)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, list):
                    for item in data:
                        entry = dict(item)
                        entry["category"] = filename[:-5]
                        self.knowledge_items.append(entry)
            except (OSError, json.JSONDecodeError):
                pass

        self.filter_knowledge("")

    def filter_knowledge(self, text):
        text = text.lower().strip()
        self.knowledge_box.clear()

        # Arama yapılırken bilgi tabanı sekmesini göster
        if text:
            self.tabs.setCurrentWidget(self.kb_page)

        for entry in self.knowledge_items:
            searchable = " ".join(str(v) for v in entry.values()).lower()
            if text and text not in searchable:
                continue

            category = entry.get("category", "-")
            problem = entry.get("problem", "Bilinmeyen problem")

            info = build_issue_details(
                category,
                problem,
                entry.get("pattern", ""),
                entry.get("solution", "manual_review"),
            )

            detail = {
                "category": category.upper(),
                "problem": problem,
                "severity": self.normalize_severity(entry.get("severity")),
                "explanation": info["explanation"],
                "action": info["action"],
            }

            item = QListWidgetItem(f"{problem}   ·   {category}")
            item.setData(Qt.UserRole, detail)
            self.knowledge_box.addItem(item)

    # ------------------------------------------------------------------
    # Onarım
    # ------------------------------------------------------------------

    def start_bulk_repair(self):
        if self.repair_thread or self.diagnostic_thread:
            return

        actions = list(self.pending_actions)
        reboot_needed = self.pending_reboot

        if not actions and not reboot_needed:
            QMessageBox.information(
                self,
                "Onarım",
                "Uygulanabilir otomatik çözüm bulunmuyor."
            )
            return

        msg = "Bulunan sorunlar:\n"
        if reboot_needed:
            msg += "• Sistemin yeniden başlatılması gerekiyor\n"
        if actions:
            msg += f"• {len(actions)} onarım komutu çalıştırılacak\n"
        msg += "\nAşağıdaki 'Ayrıntılar' bölümünde çalıştırılacak komutları görebilirsiniz.\n"
        msg += "Devam etmek istiyor musunuz?"

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Çözüm Önerileri")
        box.setText(msg)

        if actions:
            box.setDetailedText(
                "\n\n".join(
                    f"• {a['description']}\n    $ {a['command']}" for a in actions
                )
            )

        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)

        if box.exec_() != QMessageBox.Yes:
            return

        if not actions:
            # Yalnızca yeniden başlatma gerekiyor; çalıştırılacak komut yok
            self.offer_reboot()
            return

        self.repair_thread = QThread()
        self.repair_worker = BulkRepairWorker(actions, reboot_needed)
        self.repair_worker.moveToThread(self.repair_thread)

        self.repair_thread.started.connect(self.repair_worker.run)
        self.repair_worker.progress_changed.connect(self.repair_progress_update)
        self.repair_worker.result_ready.connect(self.bulk_repair_finished)
        self.repair_worker.error_occurred.connect(self.worker_error)
        self.repair_worker.finished.connect(self.repair_thread.quit)
        self.repair_worker.finished.connect(self.repair_worker.deleteLater)
        self.repair_thread.finished.connect(self.repair_thread.deleteLater)
        self.repair_thread.finished.connect(self.repair_thread_done)

        self.scan_btn.setEnabled(False)
        self.bulk_repair_btn.setEnabled(False)
        self.bulk_repair_btn.setText("Onarılıyor...")
        self.progress.setValue(0)
        self.set_progress_color(GREEN)
        self.set_status("Onarım başlatılıyor...")
        self._rescan_after_repair = True
        self.repair_thread.start()

    def repair_progress_update(self, value, message):
        self.progress.setValue(value)
        self.set_status(f"%{value} · {message}")
        self.log.append(f"[{value:03d}%] {message}")

    def bulk_repair_finished(self, data):
        results = data.get("results", [])
        self._repair_finished_at = time.strftime("%Y-%m-%d %H:%M:%S")

        for entry in results:
            first_line = (entry.get("output") or "").strip().splitlines()
            summary = first_line[0][:120] if first_line else ""
            mark = "✓" if entry.get("returncode") == 0 else "✗"
            self.log.append(f"{mark} {entry.get('command', '')[:80]}  {summary}")

        successful = data.get("successful", 0)
        failed = data.get("failed", 0)

        # Çıkış kodu 0 = komut hatasız bitti; sorunun çözüldüğünü doğrulamak için
        # onarımdan sonra otomatik yeniden tarama yapılır.
        text = (
            f"Başarılı: {successful}, Başarısız: {failed}\n\n"
            "Doğrulama için onarımdan sonra yeniden başlatma önerilir."
        )

        if failed:
            self.set_progress_color(RED)
            self.set_status(f"Onarım tamamlandı · {failed} komut başarısız.", RED)
            failures = "\n\n".join(
                f"$ {e['command'][:100]}\n{(e.get('output') or '')[:300]}"
                for e in results
                if e.get("returncode") != 0
            )
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Onarım Tamamlandı (hatalarla)")
            box.setText(text)
            box.setDetailedText(failures)
            box.exec_()
        else:
            self.set_status("Onarım başarıyla tamamlandı.", GREEN)
            QMessageBox.information(self, "Tamamlandı", text)

        if data.get("reboot_needed") and not failed:
            self.offer_reboot()

    def offer_reboot(self):
        answer = QMessageBox.question(
            self,
            "Yeniden Başlatma",
            "Değişikliklerin geçerli olması için sistemin yeniden başlatılması gerekiyor.\n\n"
            "Şimdi yeniden başlatılsın mı? (Açık işlerinizi kaydedin.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )

        if answer != QMessageBox.Yes:
            return

        if reboot_system():
            self._rescan_after_repair = False
            self.log.append("Sistem yeniden başlatılıyor...")
        else:
            QMessageBox.warning(
                self,
                "Yeniden Başlatma",
                "Yeniden başlatma başlatılamadı. Lütfen sistemi elle yeniden başlatın.",
            )

    def repair_thread_done(self):
        self.repair_thread = None
        self.repair_worker = None
        self.scan_btn.setEnabled(True)
        self.bulk_repair_btn.setText("Tümünü Onar")

        # Aynı onarımların tekrar çalıştırılmaması için eski sonuçları temizle;
        # yeni tarama güncel durumu gösterecek.
        self.pending_actions = []
        self.pending_reboot = False
        self.bulk_repair_btn.setEnabled(False)

        if self._rescan_after_repair:
            self._rescan_after_repair = False
            self._scan_since = self._repair_finished_at
            QTimer.singleShot(500, self.start_diagnostic)

    def worker_error(self, message):
        self.set_progress_color(RED)
        self.set_status(f"Hata: {message}", RED)
        self.log.append(f"[HATA] {message}")
        QMessageBox.warning(self, "Hata", message)

    def closeEvent(self, event):
        if self.repair_thread:
            QMessageBox.information(
                self,
                "Onarım sürüyor",
                "Onarım işlemi devam ediyor. Bitmeden pencere kapatılamaz."
            )
            event.ignore()
            return

        if self.diagnostic_thread:
            self.diagnostic_thread.quit()
            self.diagnostic_thread.wait(3000)

        event.accept()


if __name__ == "__main__":
    app = QApplication([])
    window = AppWindow()
    window.show()
    app.exec_()
