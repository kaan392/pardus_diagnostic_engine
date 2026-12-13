import json
import os
import time

from PyQt5.QtCore import Qt, QThread, QTimer
from PyQt5.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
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
)

from app.gui.workers import DiagnosticWorker, BulkRepairWorker
from app.collectors.system import collect_system_info
from app.collectors.hardware import collect_hardware_info
from app.analyzers.issue_details import build_issue_details
from app.core.pipeline import collect_actionable
from app.repair.executor import reboot_system

PLACEHOLDER_TEXT = "Sorun seçin; detay açıklama burada görünecek."
MAX_OUTPUT_IN_DETAIL = 1200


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
        self.resize(1000, 700)
        self.setMinimumSize(800, 500)

        self.diagnostic_thread = None
        self.diagnostic_worker = None
        self.diagnostic_results = []
        self.knowledge_items = []

        self.pending_actions = []
        self.pending_reboot = False
        self._rescan_after_repair = False
        self._scan_since = None
        self._repair_finished_at = None
        self._last_summary_text = ""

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

    def build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        header = QHBoxLayout()

        self.title = QLabel("Pardus Diagnostic Engine")
        self.title.setStyleSheet("font-size: 22px; font-weight: bold; color: #dfe7ff;")
        header.addWidget(self.title)
        header.addStretch()

        self.scan_btn = QPushButton("Sistemi Tara")
        self.scan_btn.setStyleSheet(
            "QPushButton { background: #7c9cff; color: white; border: none; padding: 10px 18px; border-radius: 8px; font-weight: bold; } "
            "QPushButton:hover { background: #5d7df0; }"
        )
        self.scan_btn.clicked.connect(self.start_diagnostic)
        header.addWidget(self.scan_btn)

        self.bulk_repair_btn = QPushButton("Tümünü Onar")
        self.bulk_repair_btn.setEnabled(False)
        self.bulk_repair_btn.clicked.connect(self.start_bulk_repair)
        self.bulk_repair_btn.setStyleSheet(
            "QPushButton { background: #44c78b; color: #0b1b14; border: none; padding: 10px 18px; border-radius: 8px; font-weight: bold; } "
            "QPushButton:hover { background: #39b77f; } "
            "QPushButton:disabled { background: #2b3a34; color: #6b7a73; }"
        )
        header.addWidget(self.bulk_repair_btn)

        layout.addLayout(header)

        self.summary = QTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setMaximumHeight(140)
        self.summary.setStyleSheet(
            "QTextEdit { background: #1f2430; color: #dfe7ff; border: 1px solid #3c445c; border-radius: 8px; }"
        )
        layout.addWidget(self.summary)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(180)
        self.log.setStyleSheet(
            "QTextEdit { background: #101722; color: #8ae7a2; border: 1px solid #2e3749; border-radius: 8px; }"
        )
        layout.addWidget(self.log)

        bottom = QHBoxLayout()

        list_style = (
            "QListWidget { background: #171d2a; color: #dfe7ff; border: 1px solid #38415d; border-radius: 8px; }"
        )

        self.results_box = QTextEdit()
        self.results_box.setReadOnly(True)
        self.results_box.setStyleSheet(
            "QTextEdit { background: #171d2a; color: #dfe7ff; border: 1px solid #38415d; border-radius: 8px; }"
        )
        self.results_box.setMinimumHeight(250)

        # Tarama sonuçları ve bilgi tabanı artık AYRI listeler (ayrı sekmeler);
        # arama kutusu yalnızca bilgi tabanını filtreler.
        self.issue_list = QListWidget()
        self.issue_list.setStyleSheet(list_style)

        self.knowledge_box = QListWidget()
        self.knowledge_box.setStyleSheet(list_style)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.issue_list, "Tarama Sonuçları")
        self.tabs.addTab(self.knowledge_box, "Bilgi Tabanı")
        self.tabs.setMinimumWidth(320)

        self.detail_box = QTextEdit()
        self.detail_box.setReadOnly(True)
        self.detail_box.setPlaceholderText(PLACEHOLDER_TEXT)
        self.detail_box.setStyleSheet(
            "QTextEdit { background: #171d2a; color: #dfe7ff; border: 1px solid #38415d; border-radius: 8px; }"
        )
        self.detail_box.setMinimumHeight(180)

        issue_panel = QWidget()
        issue_layout = QVBoxLayout(issue_panel)
        issue_layout.setContentsMargins(0, 0, 0, 0)
        issue_layout.setSpacing(8)
        issue_layout.addWidget(self.tabs)
        issue_layout.addWidget(self.detail_box)

        bottom.addWidget(self.results_box, 2)
        bottom.addWidget(issue_panel, 1)
        layout.addLayout(bottom)

        self.issue_list.itemClicked.connect(self.show_issue_detail)
        self.knowledge_box.itemClicked.connect(self.show_issue_detail)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Bilgi tabanında ara...")
        self.search.textChanged.connect(self.filter_knowledge)
        layout.addWidget(self.search)

        self.setStyleSheet(
            "QMainWindow, QWidget { background: #111827; color: #dfe7ff; }"
            "QLabel { color: #dfe7ff; }"
            "QPushButton { border-radius: 8px; }"
            "QTabBar::tab { background: #1f2430; color: #dfe7ff; padding: 6px 12px; }"
            "QTabBar::tab:selected { background: #7c9cff; color: white; }"
        )

    # ------------------------------------------------------------------
    # Sistem özeti
    # ------------------------------------------------------------------

    def build_summary_text(self):
        system = collect_system_info()
        hardware = collect_hardware_info()
        return (
            f"İşletim Sistemi: {system.get('os', '-')}\n"
            f"Kernel: {system.get('kernel', '-')}\n"
            f"Mimari: {system.get('architecture', '-')}\n"
            f"CPU: {hardware.get('cpu_usage_percent', '-')}% | RAM: {hardware.get('ram_used_percent', '-')}% | Disk: {hardware.get('disk_used_percent', '-')}%"
        )

    def refresh_summary(self):
        try:
            text = self.build_summary_text()
        except Exception as exc:
            text = f"Sistem bilgileri alınamadı: {exc}"

        self._last_summary_text = text
        self.summary.setPlainText(text)

    def update_system_info_only(self):
        """Sadece sistem bilgilerini güncelle - hafif ve bloklamayan işlem"""
        try:
            text = self.build_summary_text()
        except Exception:
            return

        # Aynı metni tekrar yazmak seçimi/kaydırmayı sıfırlıyordu
        if text != self._last_summary_text:
            self._last_summary_text = text
            self.summary.setPlainText(text)

    # ------------------------------------------------------------------
    # Tarama
    # ------------------------------------------------------------------

    def start_diagnostic(self):
        if self.diagnostic_thread or self.repair_thread:
            return

        self.scan_btn.setEnabled(False)
        self.bulk_repair_btn.setEnabled(False)
        self.progress.setValue(0)
        self.log.clear()
        self.results_box.clear()
        self.issue_list.clear()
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
        else:
            self.bulk_repair_btn.setToolTip(
                "Otomatik onarım gerektiren sorun yok: bulunan kayıtlar "
                "yalnızca bilgilendirme amaçlı veya el ile inceleme gerektiriyor."
            )
            if self.diagnostic_results:
                self.log.append(
                    "Otomatik onarım gerektiren sorun bulunamadı; kayıtlar yalnızca "
                    "bilgilendirme/inceleme amaçlı. Ayrıntılar için bir sonuca tıklayın."
                )

        self.render_results()

    def diagnostic_thread_done(self):
        self.diagnostic_thread = None
        self.diagnostic_worker = None
        self.scan_btn.setEnabled(True)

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
            self.results_box.setPlainText("Sorun bulunamadı.")
            self.detail_box.setPlainText(PLACEHOLDER_TEXT)
            return

        lines = []

        for result in self.diagnostic_results:
            detail = self.build_result_detail(result)
            icon = self.severity_icon(detail["severity"])

            title = detail["problem"] + (f" ({detail['unit']})" if detail.get("unit") else "")
            lines.append(f"{icon} [{detail['category']}] {title}")
            lines.append(
                f"   Seviye: {detail['severity']} | Güven: {detail['confidence']}%"
                f" | Tekrar: {detail['count']}"
            )
            lines.append("")

            item = QListWidgetItem(f"{icon} {title}  |  {detail['severity']}")
            item.setData(Qt.UserRole, detail)
            self.issue_list.addItem(item)

        self.results_box.setPlainText("\n".join(lines))

        self.tabs.setCurrentWidget(self.issue_list)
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

    def show_issue_detail(self, item):
        if item is None:
            self.detail_box.setPlainText(PLACEHOLDER_TEXT)
            return

        detail = item.data(Qt.UserRole)
        if not detail:
            self.detail_box.setPlainText("Detay bilgisi yok.")
            return

        parts = [
            f"[ {detail.get('category', 'UNKNOWN')} ] {detail.get('problem', 'Bilinmeyen sorun')}",
            "",
            f"Seviye: {detail.get('severity', 'LOW')}",
        ]

        if detail.get("unit"):
            parts.append(f"Unit: {detail['unit']}")

        # Bilgi tabanı kayıtlarında güven skoru yoktur
        if detail.get("confidence") is not None:
            parts.append(f"Güven: {detail['confidence']}%")

        parts += [
            "",
            f"Açıklama:\n{self.build_issue_summary(detail)}",
            "",
            f"Önerilen eylem: {detail.get('action', 'Manuel kontrol önerilir.')}",
        ]

        if detail.get("reason"):
            parts += ["", f"Gerekçe: {detail['reason']}"]

        if detail.get("repair_description"):
            parts += ["", f"Çözüm: {detail['repair_description']}"]

        if detail.get("command"):
            parts += ["", f"Komut (onay gerekir):\n$ {detail['command']}"]

        if detail.get("requires_reboot"):
            parts += ["", "Bu çözüm sistemin yeniden başlatılmasını gerektirir."]

        for step in detail.get("manual_steps", []):
            parts.append(f"• Elle yapılacak: {step}")

        if detail.get("repair_error"):
            parts += ["", f"Onarım bilgisi: {detail['repair_error']}"]

        if detail.get("diagnostic_output"):
            parts += ["", "Tanı çıktısı:", self.format_output(detail["diagnostic_output"])]

        self.detail_box.setPlainText("\n".join(parts))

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
            self.tabs.setCurrentWidget(self.knowledge_box)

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

            item = QListWidgetItem(f"{problem} [{category}]")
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

        msg = "Bulduğum sorunlar:\n"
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
        self._rescan_after_repair = True
        self.repair_thread.start()

    def repair_progress_update(self, value, message):
        self.progress.setValue(value)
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
            "Doğrulama için onarımdan sonraki kayıtlar yeniden taranacak."
        )

        if failed:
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
