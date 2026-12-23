"""Kimo's HUD: a Jarvis-style Dynamic Island.

A dark panel with a spinning arc reactor, Kimo's status, what he's saying
and a live waveform. It picks its look from the computer it's on:

  notch    - Macs with a notch / Dynamic Island: grows out of the notch
  floating - Macs without one (like the MacBook Neo): a floating island
             just under the menu bar
  windows  - Windows: a card that rises up from just above the taskbar

Force one with "hud_style" in kimo_settings.json, or --style windows.
"""

import datetime
import math
import os
import platform

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QLinearGradient,
                           QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QWidget

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_FILE = os.path.join(HERE, "fonts", "Orbitron-SemiBold.ttf")

STYLES = ("notch", "floating", "windows")

# Panel size when tucked away and when open, per style
SIZES = {
    "notch": ((200, 34), (580, 136)),
    "floating": ((180, 34), (560, 116)),
    "windows": ((180, 34), (560, 116)),
}
COLLAPSED, EXPANDED = SIZES["notch"]  # (used by the preview script)

# Where things sit inside the panel, as a fraction of its height
LAYOUT = {
    "notch": dict(header=0.36, text_top=0.42, text_h=0.30, wave=0.84, reactor=0.57,
                  bracket_top=0.20, bracket_bottom=0.94),
    "floating": dict(header=0.29, text_top=0.35, text_h=0.33, wave=0.80, reactor=0.50,
                     bracket_top=0.13, bracket_bottom=0.90),
}
LAYOUT["windows"] = LAYOUT["floating"]

CYAN = QColor(64, 224, 255)
ICE = QColor(214, 248, 255)
AMBER = QColor(255, 178, 64)
STEEL = QColor(120, 170, 190)

STATUS = {"listening": "LISTENING", "speaking": "RESPONDING", "thinking": "PROCESSING"}
SPIN_SPEED = {"listening": 1.4, "speaking": 1.0, "thinking": 3.0}


def mac_notch():
    """(width, height) of the Mac's notch / Dynamic Island, or None if it has none."""
    try:
        from AppKit import NSScreen
        screen = NSScreen.screens()[0]  # the one with the menu bar
        top = screen.safeAreaInsets().top
        if top <= 0:
            return None
        width = (screen.frame().size.width - screen.auxiliaryTopLeftArea().size.width
                 - screen.auxiliaryTopRightArea().size.width)
        return (int(width) if width > 60 else 200, int(top))
    except Exception:
        return None


def detect_style():
    if platform.system() == "Windows":
        return "windows"
    if platform.system() == "Darwin" and mac_notch():
        return "notch"
    return "floating"


def faded(colour, amount):
    c = QColor(colour)
    c.setAlphaF(max(0.0, min(1.0, amount)))
    return c


class Island(QWidget):
    def __init__(self, style="auto"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)  # don't vanish when another app is in front

        self.style = style if style in STYLES else detect_style()
        self.collapsed, self.expanded = SIZES[self.style]
        if self.style == "notch":
            notch = mac_notch()
            if notch:  # start exactly the size of the real notch
                self.collapsed = notch
        self.layout_at = LAYOUT[self.style]
        self.margin = 0 if self.style == "notch" else 16  # room for the glow
        print(f"HUD style: {self.style}")
        self.mode = "idle"
        self.text = ""
        self.tick = 0.0
        self.spin = 0.0
        self.closing = False
        self.mac_ready = False

        family = None
        if os.path.exists(FONT_FILE):
            loaded = QFontDatabase.addApplicationFont(FONT_FILE)
            families = QFontDatabase.applicationFontFamilies(loaded) if loaded >= 0 else []
            family = families[0] if families else None
        self.title_font = QFont(family) if family else QFont()
        self.mono_font = QFontDatabase.systemFont(QFontDatabase.FixedFont)

        self.anim = QPropertyAnimation(self, b"geometry", self)
        self.anim.finished.connect(self._anim_done)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._frame)
        self.timer.start(16)

    # ----------------------------------------------------- showing / hiding

    def _rect(self, w, h):
        """Window position for a panel of size w x h."""
        screen = QGuiApplication.primaryScreen()
        m = self.margin
        if self.style == "notch":  # stuck to the very top, over the notch
            x, y = screen.geometry().center().x() - w // 2, screen.geometry().top()
        elif self.style == "floating":  # just under the menu bar
            area = screen.availableGeometry()
            x, y = area.center().x() - w // 2, area.top() + 8
        else:  # windows: just above the taskbar
            area = screen.availableGeometry()
            x, y = area.center().x() - w // 2, area.bottom() - h - 18
        return QRect(x - m, y - m, w + 2 * m, h + 2 * m)

    def _animate_to(self, size, curve, ms):
        self.anim.stop()
        self.anim.setDuration(ms)
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(self._rect(*size))
        self.anim.setEasingCurve(curve)
        self.anim.start()

    def pop(self):
        self.closing = False
        if not self.isVisible():
            self.setGeometry(self._rect(*self.collapsed))
            self.show()
        self._float_above_menu_bar()  # every time, in case macOS reset it
        self._animate_to(self.expanded, QEasingCurve.OutBack, 480)

    def tuck(self):
        self.closing = True
        self._animate_to(self.collapsed, QEasingCurve.InCubic, 260)

    def _anim_done(self):
        if self.closing:
            self.hide()
            self.mode = "idle"

    def set_status(self, mode, text):
        if mode == "wake":
            self.mode, self.text = "listening", "Online."
            self.pop()
        else:
            self.mode, self.text = mode, text

    def _float_above_menu_bar(self):
        """On a Mac: show over every app, on every desktop, even full screen ones."""
        if platform.system() != "Darwin":
            return
        try:
            import objc
            window = objc.objc_object(c_void_p=int(self.winId())).window()
            window.setHidesOnDeactivate_(False)  # the big one: stay visible when Terminal isn't in front
            window.setCanHide_(False)
            window.setLevel_(25)  # status-bar level, above normal windows and the menu bar
            # all desktops (1) + stationary (16) + skip Cmd-Tab cycling (64) + over full screen apps (256)
            window.setCollectionBehavior_(1 | 16 | 64 | 256)
            window.setHasShadow_(False)
            window.orderFrontRegardless()
        except Exception as error:
            if not self.mac_ready:
                print("(HUD couldn't float over other apps:", error, ")")
        self.mac_ready = True

    # -------------------------------------------------------------- drawing

    def _frame(self):
        if self.isVisible():
            self.tick += 0.016
            self.spin += 0.016 * SPIN_SPEED.get(self.mode, 1.0)
            self.update()

    def _level(self):
        """How 'loud' Kimo looks right now, 0 to 1."""
        t = self.tick
        if self.mode == "speaking":
            return 0.35 + 0.65 * abs(math.sin(t * 11) * math.sin(t * 3.7 + 1))
        if self.mode == "listening":
            return 0.3 + 0.15 * math.sin(t * 4)
        return 0.45

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        m = self.margin
        p.translate(m, m)
        w, h = self.width() - 2 * m, self.height() - 2 * m
        r = QRectF(0, 0, w, h)

        opened = (w - self.collapsed[0]) / (self.expanded[0] - self.collapsed[0])
        fade = max(0.0, min(1.0, (opened - 0.35) / 0.45))
        accent = AMBER if self.mode == "thinking" else CYAN
        level = self._level()

        # Panel shape
        if self.style == "notch":  # flat on top so it melts into the notch
            radius = min(h / 2, 30)
            shape = QPainterPath()
            shape.addRoundedRect(r, radius, radius)
            top = QPainterPath()
            top.addRect(QRectF(0, 0, w, h / 2))
            shape = shape.united(top)
        else:  # a floating island (Mac) or a Windows 11 style card
            radius = min(h / 2, 30 if self.style == "floating" else 12)
            shape = QPainterPath()
            shape.addRoundedRect(r, radius, radius)
            # glow around the outside, since it's floating
            p.setBrush(Qt.NoBrush)
            for width, alpha in [(22, 0.035), (12, 0.06), (5, 0.10)]:
                p.setPen(QPen(faded(accent, alpha * max(fade, 0.3)), width))
                p.drawPath(shape)

        bg = QLinearGradient(0, 0, 0, h)
        bg.setColorAt(0, QColor(0, 0, 0) if self.style == "notch" else QColor(3, 10, 18))
        bg.setColorAt(1, QColor(2, 16, 26))
        p.fillPath(shape, bg)

        if opened < 0.35:
            if self.style != "notch":
                p.setPen(QPen(faded(accent, 0.5), 1))
                p.drawPath(shape)
            return

        p.save()
        p.setClipPath(shape)
        self._draw_backdrop(p, w, h, fade)
        p.restore()

        # Glowing rim
        p.save()
        p.setBrush(Qt.NoBrush)
        inset = QPainterPath()
        inset.addRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), radius, radius)
        if self.style == "notch":  # no line along the top of the screen
            p.setClipRect(QRectF(0, 3, w, h))
            flat_top = QPainterPath()
            flat_top.addRect(QRectF(0.75, 0, w - 1.5, h / 2))
            inset = inset.united(flat_top)
        p.setPen(QPen(faded(accent, 0.10 * fade), 5))
        p.drawPath(inset)
        p.setPen(QPen(faded(accent, (0.55 * fade) if self.style == "notch" else 0.5 + 0.2 * fade), 1.2))
        p.drawPath(inset)
        p.restore()

        L = self.layout_at
        self._draw_reactor(p, QPointF(70, h * L["reactor"]), 44 if self.style == "notch" else 40,
                           accent, level, fade)
        self._draw_text(p, w, h, accent, fade)
        self._draw_wave(p, 140, w - 28, h * L["wave"], accent, level, fade)

    def _draw_backdrop(self, p, w, h, fade):
        # faint grid
        p.setPen(QPen(faded(CYAN, 0.045 * fade), 1))
        x = 8.0
        while x < w:
            p.drawLine(QPointF(x, 0), QPointF(x, h))
            x += 16
        y = 8.0
        while y < h:
            p.drawLine(QPointF(0, y), QPointF(w, y))
            y += 16
        # slow scanline sweeping down
        sy = (self.tick * 70) % (h + 40) - 20
        band = QLinearGradient(0, sy - 18, 0, sy + 18)
        band.setColorAt(0, faded(CYAN, 0))
        band.setColorAt(0.5, faded(CYAN, 0.07 * fade))
        band.setColorAt(1, faded(CYAN, 0))
        p.fillRect(QRectF(0, sy - 18, w, 36), band)

    def _arc(self, p, centre, radius, start_deg, span_deg, colour, width):
        p.setPen(QPen(colour, width, Qt.SolidLine, Qt.FlatCap))
        box = QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2)
        p.drawArc(box, int(start_deg * 16), int(span_deg * 16))

    def _draw_reactor(self, p, c, R, accent, level, fade):
        p.setBrush(Qt.NoBrush)
        s = self.spin

        # soft glow behind everything
        glow = QRadialGradient(c, R * 1.35)
        glow.setColorAt(0, faded(accent, 0.28 * fade))
        glow.setColorAt(0.6, faded(accent, 0.08 * fade))
        glow.setColorAt(1, faded(accent, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, R * 1.35, R * 1.35)
        p.setBrush(Qt.NoBrush)

        # outer ring: three long arcs turning clockwise
        for i in range(3):
            self._arc(p, c, R, -s * 70 + i * 120, 78, faded(accent, 0.9 * fade), 2.2)
        # hairline ring
        self._arc(p, c, R * 0.88, 0, 360, faded(accent, 0.22 * fade), 1)

        # tick marks turning the other way
        p.save()
        p.translate(c)
        p.rotate(s * 35)
        for i in range(48):
            long_tick = i % 4 == 0
            p.setPen(QPen(faded(ICE if long_tick else accent, (0.75 if long_tick else 0.4) * fade), 1.3))
            p.drawLine(QPointF(0, -R * 0.80), QPointF(0, -R * (0.70 if long_tick else 0.75)))
            p.rotate(7.5)
        p.restore()

        # chunky inner segments that brighten with Kimo's voice
        for i in range(6):
            self._arc(p, c, R * 0.55, s * 110 + i * 60, 38,
                      faded(accent, (0.30 + 0.6 * level) * fade), 5)

        # thinking: a fast sweep
        if self.mode == "thinking":
            self._arc(p, c, R * 0.66, -s * 240, 90, faded(AMBER, 0.95 * fade), 1.8)

        # the core
        core_r = R * 0.30 * (0.85 + 0.35 * level)
        core = QRadialGradient(c, core_r)
        core.setColorAt(0, faded(QColor(255, 255, 255), fade))
        core.setColorAt(0.45, faded(ICE, 0.9 * fade))
        core.setColorAt(1, faded(accent, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(core)
        p.drawEllipse(c, core_r, core_r)

    def _draw_text(self, p, w, h, accent, fade):
        left = 140.0
        right = w - 28

        # header: K I M O // STATUS ●
        title = QFont(self.title_font)
        title.setPixelSize(12)
        title.setLetterSpacing(QFont.AbsoluteSpacing, 4)
        p.setFont(title)
        p.setPen(faded(ICE, 0.95 * fade))
        L = self.layout_at
        header_y = h * L["header"]
        p.drawText(QPointF(left, header_y), "KIMO")
        title_w = p.fontMetrics().horizontalAdvance("KIMO")

        mono = QFont(self.mono_font)
        mono.setPixelSize(10)
        mono.setLetterSpacing(QFont.AbsoluteSpacing, 2)
        p.setFont(mono)
        status = STATUS.get(self.mode, "STANDBY")
        p.setPen(faded(accent, 0.85 * fade))
        p.drawText(QPointF(left + title_w + 12, header_y), f"//  {status}")
        if int(self.tick * 2.5) % 2 == 0:  # blinking light
            dot_x = left + title_w + 12 + p.fontMetrics().horizontalAdvance(f"//  {status}") + 10
            p.setPen(Qt.NoPen)
            p.setBrush(faded(accent, fade))
            p.drawEllipse(QPointF(dot_x, header_y - 3.5), 2.6, 2.6)

        # clock readout, top right
        clock = datetime.datetime.now().strftime("%H:%M:%S")
        p.setPen(faded(STEEL, 0.8 * fade))
        cw = p.fontMetrics().horizontalAdvance(clock)
        p.drawText(QPointF(right - cw, header_y), clock)

        # main line: what Kimo is saying / what you said
        text = f"“{self.text}”" if self.mode == "thinking" else self.text
        main = QFont(self.title_font)
        main.setPixelSize(17 if len(text) <= 30 else 13)
        main.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)
        p.setFont(main)
        p.setPen(faded(ICE, fade))
        box = QRectF(left, h * L["text_top"], right - left, h * L["text_h"])
        flags = Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap
        text = self._fit(text, main, box, flags)
        p.drawText(box, flags, text)

        # HUD corner brackets around the text area
        p.setPen(QPen(faded(accent, 0.45 * fade), 1.2))
        p.setBrush(Qt.NoBrush)
        bx0, by0, bx1, by1, k = left - 12, h * L["bracket_top"], right + 10, h * L["bracket_bottom"], 7
        for x, y, dx, dy in [(bx0, by0, 1, 1), (bx1, by0, -1, 1), (bx0, by1, 1, -1), (bx1, by1, -1, -1)]:
            p.drawLine(QPointF(x, y), QPointF(x + k * dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + k * dy))

    def _fit(self, text, font, box, flags):
        """Cut long answers down to what fits in the box, ending with '…'."""
        if (text, box.width()) == getattr(self, "_fit_cache", (None, None))[:2]:
            return self._fit_cache[2]
        metrics = QFontMetrics(font)
        words, shown = text.split(), text
        while words and metrics.boundingRect(box.toRect(), flags, shown).height() > box.height():
            words.pop()
            shown = " ".join(words) + "…"
        self._fit_cache = (text, box.width(), shown)
        return shown

    def _draw_wave(self, p, x0, x1, y, accent, level, fade):
        t = self.tick
        p.setPen(QPen(faded(accent, 0.18 * fade), 1))
        p.drawLine(QPointF(x0, y), QPointF(x1, y))
        if self.mode == "thinking":
            # dashes racing along the line
            span = x1 - x0
            for i in range(6):
                pos = x0 + ((t * 160 + i * span / 6) % span)
                p.setPen(QPen(faded(AMBER, 0.9 * fade), 2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(pos, y), QPointF(min(pos + 14, x1), y))
            return
        path = QPainterPath()
        steps = 90
        for i in range(steps + 1):
            u = i / steps
            x = x0 + (x1 - x0) * u
            envelope = math.sin(math.pi * u)  # quiet at the ends, loud in the middle
            wobble = (math.sin(u * 22 - t * 9) * 0.6 + math.sin(u * 47 + t * 13) * 0.3
                      + math.sin(u * 9 - t * 4) * 0.4)
            yy = y + wobble * envelope * 9 * level
            path.moveTo(x, yy) if i == 0 else path.lineTo(x, yy)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(faded(accent, 0.25 * fade), 4))
        p.drawPath(path)
        p.setPen(QPen(faded(ICE, 0.9 * fade), 1.3))
        p.drawPath(path)
