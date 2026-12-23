"""Kimo sends messages for you - but only after you press Send.

Kimo writes the message, then a card pops up (like Siri) where you can
fix the words, pick the app (Mail, Gmail, Messages or WhatsApp) and press
Send. Nothing is ever sent without that click.

  Mail      - sent straight from Apple Mail
  Messages  - sent straight from Messages (iMessage)
  Gmail     - opens Gmail with everything filled in, you press Send there
  WhatsApp  - opens WhatsApp with everything filled in, you press Send there

Names are looked up in your Contacts (macOS asks for permission the first time).
"""

import os
import platform
import re
import subprocess
import webbrowser
from urllib.parse import quote, urlencode

APPS = {
    "mail": "Mail",
    "gmail": "Gmail",
    "messages": "Messages",
    "whatsapp": "WhatsApp",
}

# What each app needs in the "To" box
NEEDS_EMAIL = {"mail", "gmail"}

FIND_CONTACT = '''
on run argv
    set wanted to item 1 of argv
    tell application "Contacts"
        set found to (every person whose name contains wanted)
        if found is {} then set found to (every person whose nickname contains wanted)
        if found is {} then return ""
        set p to item 1 of found
        set out to (name of p) & "||"
        repeat with e in emails of p
            set out to out & (value of e) & ";"
        end repeat
        set out to out & "||"
        repeat with n in phones of p
            set out to out & (value of n) & ";"
        end repeat
        return out
    end tell
end run
'''

SEND_MAIL = '''
on run argv
    tell application "Mail"
        set m to make new outgoing message with properties {subject:(item 2 of argv), content:(item 3 of argv), visible:false}
        tell m to make new to recipient at end of to recipients with properties {address:(item 1 of argv)}
        send m
    end tell
end run
'''

SEND_IMESSAGE = '''
on run argv
    tell application "Messages"
        set s to 1st account whose service type = iMessage
        send (item 2 of argv) to participant (item 1 of argv) of s
    end tell
end run
'''


def available_apps():
    """The apps this computer can send with."""
    if platform.system() != "Darwin":
        return ["gmail", "whatsapp"]
    apps = ["mail", "gmail", "messages"]
    if any(os.path.exists(p) for p in ["/Applications/WhatsApp.app",
                                        os.path.expanduser("~/Applications/WhatsApp.app")]):
        apps.append("whatsapp")
    return apps


def _osascript(script, *args, timeout=15):
    return subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True,
                          timeout=timeout)


def lookup_contact(name):
    """Find someone in Contacts. Returns {"name", "emails", "phones"} (empty lists if not found)."""
    empty = {"name": name, "emails": [], "phones": []}
    if not name or platform.system() != "Darwin":
        return empty
    if "@" in name or re.search(r"\d{5,}", name):  # already an address or number
        return {"name": name, "emails": [name] if "@" in name else [], "phones": [] if "@" in name else [name]}
    try:
        found = _osascript(FIND_CONTACT, name, timeout=8).stdout.strip()
    except Exception:
        return empty
    if "||" not in found:
        return empty
    full, emails, phones = (found.split("||") + ["", ""])[:3]
    return {"name": full or name,
            "emails": [e for e in emails.split(";") if e],
            "phones": [p for p in phones.split(";") if p]}


def best_address(contact, app):
    """Email for the email apps, phone number (or Apple ID email) for chat apps."""
    if app in NEEDS_EMAIL:
        return (contact["emails"] or [""])[0]
    return (contact["phones"] or contact["emails"] or [""])[0]


def send(app, to, subject, body):
    """Send (or open, for Gmail/WhatsApp). Returns (worked, what to say)."""
    to = to.strip()
    if app == "gmail":
        webbrowser.open("https://mail.google.com/mail/?" + urlencode(
            {"view": "cm", "fs": "1", "to": to, "su": subject, "body": body}))
        return True, "It's ready in Gmail. Just press send."
    if app == "whatsapp":
        digits = re.sub(r"[^\d]", "", to)
        if platform.system() == "Darwin" and any(os.path.exists(p) for p in [
                "/Applications/WhatsApp.app", os.path.expanduser("~/Applications/WhatsApp.app")]):
            url = f"whatsapp://send?text={quote(body)}" + (f"&phone={digits}" if digits else "")
            subprocess.run(["open", url])
        else:
            webbrowser.open(f"https://wa.me/{digits}?text={quote(body)}")
        return True, "It's ready in WhatsApp. Just press send."
    if not to:
        return False, "I need an email address or phone number first."
    if app == "mail":
        if "@" not in to:
            return False, "Mail needs an email address."
        result = _osascript(SEND_MAIL, to, subject or "(no subject)", body, timeout=30)
        if result.returncode == 0:
            return True, "Email sent."
        print("!! Mail couldn't send:", result.stderr.strip())
        return False, "Mail couldn't send it. Is Mail set up on this Mac?"
    if app == "messages":
        result = _osascript(SEND_IMESSAGE, to, body, timeout=30)
        if result.returncode == 0:
            return True, "Message sent."
        print("!! Messages couldn't send:", result.stderr.strip())
        return False, "Messages couldn't send it. Check the number, and that Messages is signed in."
    return False, "I don't know that app."


def parse_ai_action(raw):
    """'message Mom | whatsapp | I'll be late' -> draft dict. Also 'email Sam | any | Subject | Text'."""
    parts = [p.strip() for p in raw.split("|")]
    head = parts[0].split(None, 1)
    kind = head[0].lower() if head else "message"
    who = head[1].strip() if len(head) > 1 else ""
    who = re.sub(r"^(to)\s+", "", who, flags=re.I)
    app = parts[1].lower() if len(parts) > 1 else "any"
    if kind == "email":
        subject = parts[2] if len(parts) > 2 else ""
        body = " | ".join(parts[3:]) if len(parts) > 3 else ""
    else:
        subject, body = "", " | ".join(parts[2:]) if len(parts) > 2 else ""
    return draft(kind, who, body, subject, app)


def parse_spoken(text):
    """Without the AI: 'send a message to mom saying i'll be late'."""
    found = re.search(r"\b(message|text|imessage|whatsapp|email|mail)\b(?:\s+to)?\s+(.+?)\s+"
                      r"(?:saying|that says|telling (?:them|him|her)|to say|that|about)\s+(.+)", text)
    if not found:
        return None
    word, who, body = found.groups()
    kind = "email" if word in ("email", "mail") else "message"
    app = "whatsapp" if word == "whatsapp" or "whatsapp" in text else (
        "gmail" if "gmail" in text else "any")
    body = body[:1].upper() + body[1:]
    return draft(kind, who, body, "", app)


def draft(kind, who, body, subject="", app="any"):
    apps = available_apps()
    if app not in apps:
        app = "mail" if kind == "email" else ("messages" if "messages" in apps else apps[0])
    contact = lookup_contact(who)
    return {"kind": kind, "who": contact["name"] or who, "contact": contact, "app": app,
            "to": best_address(contact, app), "subject": subject, "body": body}
