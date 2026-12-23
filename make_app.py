"""Turn Kimo into a real Mac app: Kimo.app

Run once from the Kimo folder (with the venv switched on):
    python3 make_app.py
Then drag Kimo.app into your Applications folder (or the Dock) and open it
like any other app. It lives in the menu bar - no Terminal needed.

What Kimo prints (what he heard, how long things took) goes to kimo.log in
this folder. Open it from his menu bar icon: "Show log".
"""

import os
import platform
import plistlib
import shutil
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "Kimo.app")
PYTHON = os.path.join(HERE, "venv", "bin", "python3")


def make_icon(resources):
    """Draw the arc-reactor icon at every size macOS wants and pack it into Kimo.icns."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap, QRadialGradient

    QGuiApplication.instance() or QGuiApplication([])
    iconset = os.path.join(resources, "Kimo.iconset")
    os.makedirs(iconset, exist_ok=True)
    for size in (16, 32, 64, 128, 256, 512, 1024):
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        s, c = size, QPointF(size / 2, size / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(4, 12, 20))
        p.drawRoundedRect(QRectF(s * 0.05, s * 0.05, s * 0.9, s * 0.9), s * 0.22, s * 0.22)
        glow = QRadialGradient(c, s * 0.42)
        glow.setColorAt(0, QColor(64, 224, 255, 120))
        glow.setColorAt(1, QColor(64, 224, 255, 0))
        p.setBrush(glow)
        p.drawEllipse(c, s * 0.42, s * 0.42)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(64, 224, 255), max(1.0, s * 0.045)))
        r = s * 0.30
        for i in range(3):
            p.drawArc(QRectF(c.x() - r, c.y() - r, r * 2, r * 2), (i * 120 + 20) * 16, 80 * 16)
        core = QRadialGradient(c, s * 0.14)
        core.setColorAt(0, QColor(255, 255, 255))
        core.setColorAt(0.5, QColor(214, 248, 255))
        core.setColorAt(1, QColor(64, 224, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(core)
        p.drawEllipse(c, s * 0.14, s * 0.14)
        p.end()
        if size in (16, 32, 128, 256, 512):
            pix.save(os.path.join(iconset, f"icon_{size}x{size}.png"))
        if size // 2 in (16, 32, 128, 256, 512):
            pix.save(os.path.join(iconset, f"icon_{size // 2}x{size // 2}@2x.png"))
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", os.path.join(resources, "Kimo.icns")],
                   check=True)
    shutil.rmtree(iconset)


LAUNCHER_C = r"""
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>

/* Kimo's launcher: a real Mac program (not a script), so macOS treats Kimo.app
   as the app asking for the microphone. It swaps itself for Kimo's Python. */
int main(void) {
    chdir("%(here)s");
    int log = open("%(log)s", O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (log >= 0) { dup2(log, 1); dup2(log, 2); }
    char *args[] = {"%(python)s", "-u", "-X", "faulthandler", "%(script)s", "--app", NULL};
    execv(args[0], args);
    perror("Kimo couldn't start Python");
    return 1;
}
"""


def make_real_launcher(path, log, script):
    """Compile the little C launcher. Returns False if there's no compiler."""
    compiler = shutil.which("clang") or shutil.which("cc")
    if not compiler:
        return False
    source = path + ".c"
    with open(source, "w") as f:
        f.write(LAUNCHER_C % {"here": HERE, "log": log, "python": PYTHON, "script": script})
    made = subprocess.run([compiler, "-O2", "-o", path, source], capture_output=True, text=True)
    os.remove(source)
    if made.returncode != 0:
        print("(Couldn't build the launcher:", made.stderr.strip()[:200], ")")
        return False
    return True


def main():
    if platform.system() != "Darwin":
        print("make_app.py makes a Mac app. (The Windows version comes later.)")
        return
    if not os.path.exists(PYTHON):
        print("Couldn't find Kimo's Python at venv/bin/python3. Set up the venv first.")
        return

    shutil.rmtree(APP, ignore_errors=True)
    macos = os.path.join(APP, "Contents", "MacOS")
    resources = os.path.join(APP, "Contents", "Resources")
    os.makedirs(macos)
    os.makedirs(resources)

    launcher = os.path.join(macos, "Kimo")
    log = os.path.join(HERE, "kimo.log")
    script = os.path.join(HERE, "kimo.py")
    if not make_real_launcher(launcher, log, script):
        # No compiler? Fall back to a small shell script.
        with open(launcher, "w") as f:
            f.write(f'#!/bin/bash\ncd "{HERE}"\nexec "{PYTHON}" -u -X faulthandler "{script}" --app >> "{log}" 2>&1\n')
        os.chmod(launcher, os.stat(launcher).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    with open(os.path.join(APP, "Contents", "Info.plist"), "wb") as f:
        plistlib.dump({
            "CFBundleName": "Kimo",
            "CFBundleDisplayName": "Kimo",
            "CFBundleIdentifier": "com.yasin.kimo",
            "CFBundleVersion": "1.0",
            "CFBundleShortVersionString": "1.0",
            "CFBundleExecutable": "Kimo",
            "CFBundleIconFile": "Kimo",
            "CFBundlePackageType": "APPL",
            "LSUIElement": True,  # menu bar app: no Dock icon
            "NSMicrophoneUsageDescription": "Kimo listens for “Hey Kimo” and your questions.",
            "NSAppleEventsUsageDescription": "Kimo controls Music and the volume when you ask.",
        }, f)

    try:
        make_icon(resources)
    except Exception as error:
        print("(Couldn't make the icon, the app still works:", error, ")")

    # Give the app its own identity, so macOS can ask "Kimo wants to use the microphone"
    signed = subprocess.run(["codesign", "--force", "--deep", "--sign", "-", APP],
                            capture_output=True, text=True)
    if signed.returncode != 0:
        print("(Couldn't sign the app:", signed.stderr.strip(), ")")

    print(f"Made {APP}")
    print("Drag Kimo.app into Applications, then open it. The first time, allow the microphone.")
    print("Tip: open it once with right-click > Open if macOS says it can't check the app.")


if __name__ == "__main__":
    sys.exit(main())
