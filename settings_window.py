"""Kimo's Settings window and menu bar icon.

The icon sits in the menu bar (Mac) or the system tray (Windows). Click it
for Settings or to quit. The first time Kimo starts, Settings opens by
itself so you can tell him your name.
"""

import math
import platform

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

STYLE = """
QWidget { background: #050b12; color: #d6f8ff; font-size: 13px; }
QLabel#title { font-size: 22px; font-weight: 600; letter-spacing: 3px; color: #40e0ff; }
QLabel#hint { color: #78aabe; font-size: 11px; }
QCheckBox { spacing: 8px; }
QLineEdit, QComboBox {
    background: #0b1a26; border: 1px solid #1d4a5e; border-radius: 6px; padding: 6px 8px;
    selection-background-color: #40e0ff; selection-color: #001018;
}
QLineEdit:focus, QComboBox:focus { border-color: #40e0ff; }
QComboBox QAbstractItemView { background: #0b1a26; selection-background-color: #1d4a5e; }
QPushButton {
    background: #40e0ff; color: #001018; border: none; border-radius: 6px;
    padding: 8px 18px; font-weight: 600;
}
QPushButton:hover { background: #7deaff; }
QPushButton#quiet { background: transparent; color: #78aabe; border: 1px solid #1d4a5e; }
"""

VOICES = [("Andrew - American, most natural", "andrew"), ("Ava - American, most natural", "ava"),
          ("Brian - American, most natural", "brian"), ("Emma - American, most natural", "emma"),
          ("Ryan - British", "boy"), ("Sonia - British", "girl"),
          ("Guy - American", "guy"), ("Jenny - American", "jenny")]
EARS = [("Fast", "base.en"), ("Most accurate (a bit slower)", "small.en")]
LOOKS = [("Automatic", "auto"), ("Grows from the notch", "notch"),
         ("Floating island", "floating"), ("Windows card", "windows")]
BRAINS = [("Automatic (fastest available)", "auto"), ("Groq only (fastest)", "groq"),
          ("Gemini only", "gemini"), ("Ollama only (offline)", "ollama")]


def reactor_icon(size=64):
    """Draw Kimo's little arc-reactor icon (no image file needed)."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    c = QPointF(size / 2, size / 2)
    colour = QColor(0, 0, 0) if platform.system() == "Darwin" else QColor(64, 224, 255)
    p.setPen(QPen(colour, size * 0.07))
    r = size * 0.40
    for i in range(3):  # three outer arcs
        p.drawArc(QRectF(c.x() - r, c.y() - r, r * 2, r * 2), (i * 120 + 20) * 16, 80 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(colour)
    p.drawEllipse(c, size * 0.16, size * 0.16)
    for i in range(6):  # little ring of dots
        a = math.radians(i * 60)
        p.drawEllipse(QPointF(c.x() + math.cos(a) * size * 0.27, c.y() + math.sin(a) * size * 0.27),
                      size * 0.035, size * 0.035)
    p.end()
    icon = QIcon(pix)
    if platform.system() == "Darwin":
        icon.setIsMask(True)  # turns white/black with the menu bar
    return icon


class SettingsWindow(QWidget):
    saved = Signal()

    def __init__(self, settings, save_settings, save_gemini_key, has_gemini_key,
                 save_groq_key=None, has_groq_key=lambda: False):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.settings = settings
        self._save_settings = save_settings
        self._save_gemini_key = save_gemini_key
        self._has_key = has_gemini_key
        self._save_groq_key = save_groq_key
        self._has_groq = has_groq_key
        self.setWindowTitle("Kimo Settings")
        self.setWindowIcon(reactor_icon(128))
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(460)

        title = QLabel("K I M O")
        title.setObjectName("title")
        subtitle = QLabel("Your own voice assistant. Say “Hey Kimo” any time.")
        subtitle.setObjectName("hint")

        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Yasin  (empty = he calls you bro)")
        self.voice = self._combo(VOICES)
        self.ears = self._combo(EARS)
        self.reply = QLineEdit()
        self.reply.setPlaceholderText("Yeah {name}?")
        self.look = self._combo(LOOKS)
        self.brain = self._combo(BRAINS)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.groq = QLineEdit()
        self.groq.setEchoMode(QLineEdit.Password)

        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignRight)
        form.addRow("Your name", self.name)
        form.addRow("Kimo's voice", self.voice)
        self.speak_reply = QCheckBox("Say it out loud")
        form.addRow("When you call him", self._with_hint(self.reply, "{name} becomes your name"))
        form.addRow("", self._with_hint(
            self.speak_reply, "Off = like Siri: just a chime and he's listening, so you can talk straight away."))
        form.addRow("Hearing", self._with_hint(
            self.ears, "Used for “Hey Kimo”. With Gemini on, Gemini hears your questions."))
        form.addRow("Look", self._with_hint(self.look, "Changing the look or hearing needs a restart"))
        form.addRow("Brain", self.brain)
        form.addRow("Groq API key", self._with_hint(
            self.groq, "Optional, fastest. Free at console.groq.com/keys."))
        form.addRow("Gemini API key", self._with_hint(
            self.key, "Optional. Free at aistudio.google.com/apikey. Without your own keys Kimo uses "
                      "the shared Kimo Cloud, which can get busy. Keys are saved only on this computer."))

        save = QPushButton("Save")
        save.clicked.connect(self.save)
        close = QPushButton("Close")
        close.setObjectName("quiet")
        close.clicked.connect(self.hide)
        buttons = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("hint")
        buttons.addWidget(self.status)
        buttons.addStretch()
        buttons.addWidget(close)
        buttons.addWidget(save)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(14)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addLayout(form)
        layout.addLayout(buttons)

    @staticmethod
    def _combo(options):
        box = QComboBox()
        for label, value in options:
            box.addItem(label, value)
        return box

    @staticmethod
    def _with_hint(widget, hint):
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        column.addWidget(widget)
        label = QLabel(hint)
        label.setObjectName("hint")
        label.setWordWrap(True)
        column.addWidget(label)
        return holder

    @staticmethod
    def _choose(box, value):
        index = box.findData(value)
        box.setCurrentIndex(index if index >= 0 else 0)

    def open(self):
        """Fill in the current settings and bring the window to the front."""
        s = self.settings
        self.name.setText(s.get("name", ""))
        self._choose(self.voice, s.get("voice", "boy"))
        self.reply.setText(s.get("reply", "Yeah {name}?"))
        self._choose(self.ears, s.get("ears", "base.en"))
        self.speak_reply.setChecked(bool(s.get("speak_reply", False)))
        self._choose(self.look, s.get("hud_style", "auto"))
        self._choose(self.brain, s.get("brain", "auto"))
        self.key.clear()
        self.key.setPlaceholderText("Saved ✓  (paste a new one to replace it)" if self._has_key()
                                    else "Paste your key here")
        self.groq.clear()
        self.groq.setPlaceholderText("Saved ✓  (paste a new one to replace it)" if self._has_groq()
                                     else "Paste your key here")
        self.status.setText("")
        self.show()
        self.raise_()
        self.activateWindow()
        if platform.system() == "Darwin":
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except Exception:
                pass

    def save(self):
        s = self.settings
        s["name"] = self.name.text().strip()
        s["voice"] = self.voice.currentData()
        s["reply"] = self.reply.text().strip() or "Yeah {name}?"
        s["ears"] = self.ears.currentData()
        s["speak_reply"] = self.speak_reply.isChecked()
        s["hud_style"] = self.look.currentData()
        s["brain"] = self.brain.currentData()
        self._save_settings()
        if self.key.text().strip():
            self._save_gemini_key(self.key.text().strip())
            self.key.clear()
            self.key.setPlaceholderText("Saved ✓  (paste a new one to replace it)")
        if self.groq.text().strip() and self._save_groq_key:
            self._save_groq_key(self.groq.text().strip())
            self.groq.clear()
            self.groq.setPlaceholderText("Saved ✓  (paste a new one to replace it)")
        self.status.setText("Saved ✓")
        self.saved.emit()


class MenuBarIcon(QSystemTrayIcon):
    def __init__(self, open_settings, quit_app, show_log=None):
        super().__init__(reactor_icon())
        self.setToolTip("Kimo")
        menu = QMenu()
        title = QAction("Kimo is listening", menu)
        title.setEnabled(False)
        menu.addAction(title)
        menu.addSeparator()
        settings = QAction("Settings…", menu)
        settings.triggered.connect(open_settings)
        menu.addAction(settings)
        if show_log:
            log = QAction("Show log (what Kimo heard)", menu)
            log.triggered.connect(show_log)
            menu.addAction(log)
        quit_action = QAction("Quit Kimo", menu)
        quit_action.triggered.connect(quit_app)
        menu.addAction(quit_action)
        self.menu = menu  # keep it alive
        self.setContextMenu(menu)
        self.show()
