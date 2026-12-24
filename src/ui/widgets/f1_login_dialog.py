"""Native Qt6 dialog for optional Formula 1 / F1 TV account login in FastF1 v3.9+."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.core.f1_auth import has_valid_f1tv_token, sign_in_f1tv, sign_out_f1tv
from src.ui.theme import BG_CARD, BG_INPUT, BORDER, TEXT_SECONDARY


class F1LoginDialog(QDialog):
    """Allows optional sign-in to an F1 TV account without ever touching a CLI terminal."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connessione Account Formula 1 / F1 TV")
        self.setMinimumWidth(460)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        info_lbl = QLabel(
            "<b>Nota importante:</b> tutte le stagioni dal <b>2023 a oggi</b> funzionano già "
            "<b>gratuitamente e senza alcun account</b> grazie al motore integrato <i>OpenF1 + FastF1</i>.<br><br>"
            "L'accesso con un abbonamento <b>F1 TV</b> serve unicamente se desideri sbloccare "
            "l'archivio storico Formula 1 <b>2018 – 2022</b> su <i>livetiming.formula1.com</i>."
        )
        info_lbl.setWordWrap(True)
        info_lbl.setStyleSheet(
            f"background-color: {BG_CARD}; border: 1px solid {BORDER}; "
            "border-radius: 6px; padding: 10px; font-size: 12px;"
        )
        root.addWidget(info_lbl)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("font-weight: 700; color: #38BDF8;")
        root.addWidget(self.status_lbl)

        form = QFormLayout()
        form.setSpacing(8)

        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("email@esempio.com")
        self.email_edit.setStyleSheet(
            f"background-color: {BG_INPUT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 6px;"
        )
        form.addRow("Email F1:", self.email_edit)

        self.pass_edit = QLineEdit()
        self.pass_edit.setPlaceholderText("Password F1 TV")
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_edit.setStyleSheet(
            f"background-color: {BG_INPUT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 6px;"
        )
        form.addRow("Password:", self.pass_edit)
        root.addLayout(form)

        note_sec = QLabel(
            "La password non viene salvata: FastF1 memorizza localmente solo il token temporaneo F1 TV."
        )
        note_sec.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px;")
        note_sec.setWordWrap(True)
        root.addWidget(note_sec)

        btns = QHBoxLayout()
        self.logout_btn = QPushButton("Disconnetti Token")
        self.logout_btn.clicked.connect(self._on_logout)
        btns.addWidget(self.logout_btn)

        btns.addStretch(1)

        close_btn = QPushButton("Chiudi")
        close_btn.clicked.connect(self.reject)
        btns.addWidget(close_btn)

        self.login_btn = QPushButton("Accedi a F1 TV")
        self.login_btn.setObjectName("PrimaryButton")
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.clicked.connect(self._on_login)
        btns.addWidget(self.login_btn)

        root.addLayout(btns)
        self._refresh_status()

    def _refresh_status(self) -> None:
        valid, msg = has_valid_f1tv_token()
        self.status_lbl.setText(f"Stato attuale: {msg}")
        self.status_lbl.setStyleSheet(
            f"font-weight: 700; color: {'#22C55E' if valid else '#38BDF8'};"
        )
        self.logout_btn.setEnabled(valid)

    def _on_login(self) -> None:
        self.login_btn.setEnabled(False)
        self.login_btn.setText("Accesso in corso...")
        self.repaint()
        try:
            msg = sign_in_f1tv(self.email_edit.text(), self.pass_edit.text())
            self._refresh_status()
            QMessageBox.information(self, "F1 TV Connesso", msg)
            self.accept()
        except Exception as exc:
            QMessageBox.warning(self, "Accesso F1 TV non riuscito", str(exc))
        finally:
            self.login_btn.setEnabled(True)
            self.login_btn.setText("Accedi a F1 TV")

    def _on_logout(self) -> None:
        sign_out_f1tv()
        self._refresh_status()
