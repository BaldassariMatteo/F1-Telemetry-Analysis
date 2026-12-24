"""Qt QThreadPool background worker utilities to keep the 60 FPS UI responsive."""

from __future__ import annotations

from collections.abc import Callable
import traceback
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Signal, Slot


class WorkerSignals(QObject):
    """Signals emitted by a background TaskWorker."""

    started = Signal()
    progress = Signal(str)
    result = Signal(object)
    error = Signal(str, str)  # (short_message, full_traceback)
    finished = Signal()


class TaskWorker(QRunnable):
    """Generic background task runner for FastF1 I/O and heavy processing."""

    def __init__(self, fn: Callable[..., Any], *args: Any, accepts_progress: bool = False, **kwargs: Any) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.accepts_progress = accepts_progress
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        self.signals.started.emit()
        try:
            if self.accepts_progress:
                self.kwargs["progress_cb"] = self.signals.progress.emit
            res = self.fn(*self.args, **self.kwargs)
            self.signals.result.emit(res)
        except Exception as exc:
            tb = traceback.format_exc()
            self.signals.error.emit(str(exc), tb)
        finally:
            self.signals.finished.emit()
