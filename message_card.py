"""The message card: Kimo's draft, ready for you to check and send (like Siri).

You can fix the words, change who it's to, pick the app, then press Send.
Saying "send it" or "cancel" works too while the card is open.
"""

import platform
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QTextEdit, QVBoxLayout, QWidget)

import messaging
from settings_window import STYLE, reactor_icon

CARD_STYLE = STYLE + """
QWidget#card { border: 1px solid #1d4a5e; border-radius: 14px; }
QLabel#header { color: #40e0ff; font-size: 12px; letter-spacing: 3px; font-weight: 600; }
QTextEdit { background: #0b1a26; border: 1px solid #1d4a5e; border-radius: 8px; padding: 6px; }
QPushButton#app { background: #0b1a26; color: #d6f8ff; border: 1px solid #1d4a5e; font-weight: 500; }
QPushButton#app:checked { background: #133447; border-color: #40e0ff; color: #40e0ff; }
"""

HINTS = {
    "mail": "Sends straight from Apple Mail.",
    "messages": "Sends straight from Messages.",
    "gmail": "Opens Gmail ready to go. You press Send there.",
    "whatsapp": "Opens WhatsApp ready to go. You press Send there.",
}


class MessageCard(QWidget):
    finished = Signal(bool, str)   # worked?, what Kimo should say

    def __init__(self):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Kimo - New message")
        self.setWindowIcon(reactor_icon(128))
        self.setStyleSheet(CARD_STYLE)
        self.setMinimumWidth(480)
        self.draft = {}
        self.auto_to = ""
        self.busy = False

        self.header = QLabel("NEW MESSAGE")
        self.header.setObjectName("header")
        self.to = QLineEdit()
        self.to.setPlaceholderText("Email or phone number")
        self.subject = QLineEdit()
        self.subject.setPlaceholderText("Subject")
        self.body = QTextEdit()
        self.body.setMinimumHeight(120)

        self.app_row = QHBoxLayout()
        self.app_group = QButtonGroup(self)
        self.app_group.setExclusive(True)
        self.app_buttons = {}
        for key in messaging.available_apps():
            button = QPushButton(messaging.APPS[key])
            button.setObjectName("app")
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key: self.pick_app(k))
            self.app_group.addButton(button)
            self.app_buttons[key] = button
            self.app_row.addWidget(button)
        self.hint = QLabel("")
        self.hint.setObjectName("hint")

        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self.send)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("quiet")
        cancel.clicked.connect(self.cancel)
        buttons = QHBoxLayout()
        buttons.addWidget(self.hint, 1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.send_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(self.header)
        layout.addWidget(self.to)
        layout.addWidget(self.subject)
        layout.addWidget(self.body)
        layout.addLayout(self.app_row)
        layout.addLayout(buttons)

    # ------------------------------------------------------------ showing

    def show_draft(self, draft):
        self.draft = draft
        self.busy = False
        self.header.setText(f"{'EMAIL' if draft['kind'] == 'email' else 'MESSAGE'} TO {draft['who'].upper()}")
        self.body.setPlainText(draft.get("body", ""))
        self.subject.setText(draft.get("subject", ""))
        self.pick_app(draft.get("app", "mail"))
        self.send_button.setEnabled(True)
        self.adjustSize()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.center().x() - self.width() // 2, screen.top() + 150)  # under the HUD
        self.show()
        self.raise_()
        self.activateWindow()
        if platform.system() == "Darwin":
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except Exception:
                pass

    def pick_app(self, key):
        if key not in self.app_buttons:
            key = next(iter(self.app_buttons))
        self.app = key
        self.app_buttons[key].setChecked(True)
        # Fill "To" with the right kind of address, unless you've typed your own
        if self.to.text() in ("", self.auto_to) and self.draft:
            self.auto_to = messaging.best_address(self.draft["contact"], key) or (
                "" if key in ("gmail", "whatsapp") else "")
            self.to.setText(self.auto_to)
        self.to.setPlaceholderText("Email address" if key in messaging.NEEDS_EMAIL
                                   else "Phone number (or Apple ID email)")
        self.subject.setVisible(key in messaging.NEEDS_EMAIL)
        self.hint.setText(HINTS.get(key, ""))

    # ------------------------------------------------------------ actions

    def command(self, what):
        """'send' or 'cancel', said out loud."""
        if not self.isVisible():
            return
        self.send() if what == "send" else self.cancel()

    def send(self):
        if self.busy:
            return
        self.busy = True
        self.send_button.setEnabled(False)
        self.send_button.setText("Sending…")
        app, to = self.app, self.to.text()
        subject, body = self.subject.text(), self.body.toPlainText()

        def work():  # in the background, so the window doesn't freeze
            try:
                worked, words = messaging.send(app, to, subject, body)
            except Exception as error:
                print("!! Sending failed:", error)
                worked, words = False, "Sorry, that didn't send."
            self.finished.emit(worked, words)

        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        self.hide()
        self.finished.emit(False, "Okay, I won't send it.")

    def done(self, worked, words):
        """Called after sending: close on success, stay open to fix things on failure."""
        self.send_button.setText("Send")
        self.send_button.setEnabled(True)
        self.busy = False
        if worked or words.startswith("Okay"):
            self.hide()
        else:
            self.hint.setText(words)
