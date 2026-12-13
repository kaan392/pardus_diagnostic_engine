from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot

from app.core.pipeline import run_diagnosis
from app.repair.executor import run_batch


class DiagnosticWorker(QObject):
    progress_changed = pyqtSignal(int, str)
    result_ready = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, since=None):
        super().__init__()
        self.since = since

    @pyqtSlot()
    def run(self):
        try:
            data = run_diagnosis(
                progress=self.progress_changed.emit,
                since=self.since
            )
            self.result_ready.emit(data)

        except Exception as exc:
            self.error_occurred.emit(str(exc))

        finally:
            self.finished.emit()


class BulkRepairWorker(QObject):
    """Onaylanan onarımları arka planda çalıştırır (yetkili olanlar tek pkexec ile)."""
    progress_changed = pyqtSignal(int, str)
    result_ready = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, actions, reboot_needed=False):
        super().__init__()
        self.actions = actions
        self.reboot_needed = reboot_needed

    @pyqtSlot()
    def run(self):
        try:
            commands = [action["command"] for action in self.actions]

            results = run_batch(
                commands,
                progress=self.progress_changed.emit
            )

            successful = sum(1 for r in results if r["returncode"] == 0)
            failed = len(results) - successful

            # Yeniden başlatma burada YAPILMAZ; arayüz kullanıcıya sorar.
            self.result_ready.emit({
                "success": failed == 0,
                "successful": successful,
                "failed": failed,
                "results": results,
                "reboot_needed": self.reboot_needed,
            })

        except Exception as exc:
            self.error_occurred.emit(str(exc))

        finally:
            self.finished.emit()
