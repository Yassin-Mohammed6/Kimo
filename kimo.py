"""Kimo - your own voice assistant, with a Jarvis-style HUD.

Say "Hey Kimo" and the HUD drops out of the top of the screen. Then ask
him something, or say it all in one go: "Hey Kimo, what time is it".
Say "Hey Kimo, what can you do" to hear everything he knows.

Change the voice, what Kimo says back, his ears and his brain in kimo_settings.json.
To use Gemini as his brain: python3 kimo.py --gemini-key YOUR_KEY
Run with --demo to see the HUD without talking to it, and add
--style notch / floating / windows to preview the other looks.
Press Control + C in Terminal to stop.

Files:
  kimo.py   - the brain: works out what you asked and does it
  voice.py  - his mouth (edge-tts) and ears (faster-whisper)
  brain.py  - his AI brain (Gemini online, or Ollama on your computer)
  hud.py    - the Jarvis-style Dynamic Island
  settings_window.py - the Settings window and menu bar icon
  messaging.py / message_card.py - writing and sending messages (you press Send)
  documents.py - writing documents and presentations (with pictures)
  images.py - real photos (Wikimedia Commons) and AI pictures (Kimo Cloud)
"""

import datetime
import difflib
import json
import os
import platform
import random
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from urllib.parse import quote_plus
from urllib.request import urlopen

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QApplication

import brain as ai
import documents
import images
import messaging
import voice
from hud import Island
from message_card import MessageCard
from settings_window import MenuBarIcon, SettingsWindow

# ---------------------------------------------------------------- settings

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "kimo_settings.json")

DEFAULT_SETTINGS = {
    "name": "",               # what Kimo calls you (empty = "bro")
    "voice": "boy",
    "reply": "Yeah {name}?",  # what Kimo says when you call him; {name} = your name
    "speak_reply": False,     # False = like Siri: just a chime, start talking right away
    "voices": {"boy": "en-GB-RyanNeural", "girl": "en-GB-SoniaNeural",
               "andrew": "en-US-AndrewMultilingualNeural", "ava": "en-US-AvaMultilingualNeural",
               "brian": "en-US-BrianMultilingualNeural", "emma": "en-US-EmmaMultilingualNeural",
               "guy": "en-US-GuyNeural", "jenny": "en-US-JennyNeural"},
    "ears": "base.en",        # base.en = fast, small.en = more accurate but slower
    "hud_style": "auto",  # auto, notch, floating or windows
    "brain": "auto",          # auto (fastest available), groq, gemini or ollama
    "brain_model": "auto",    # which Ollama model to think with, e.g. "qwen2.5"
    "gemini_model": "auto",   # auto picks the fastest Gemini models your key can use
    "cloud_url": "https://kimo-brain.levelupcode.workers.dev",  # Kimo Cloud: used when you haven't added your own Gemini key
}

# Ways Kimo's name might get heard
WAKE_WORDS = ["kimo", "keemo", "kiemo", "kimmo", "kemo", "kymo", "chemo", "kimi", "kimu", "keymo",
              "kim", "kimmy", "kemmo", "kino", "keno", "camo", "cuomo", "nemo", "timo", "kima"]
GREETINGS = ["hey", "hi", "hello", "ok", "okay", "yo", "a"]
# Saying one of these ends a conversation
DONE_WORDS = ["no", "nope", "nothing", "no thanks", "no thank you", "that's all", "that's it",
              "thanks", "thank you", "thanks kimo", "all good", "i'm good", "stop", "never mind"]


def load_settings():
    """Read kimo_settings.json, or use the defaults if it's missing."""
    try:
        with open(SETTINGS_FILE) as f:
            return {**DEFAULT_SETTINGS, **json.load(f)}
    except (FileNotFoundError, json.JSONDecodeError):
        return dict(DEFAULT_SETTINGS)


def saved_settings_on_disk():
    try:
        with open(SETTINGS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_settings():
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


settings = load_settings()
def nick():
    """What Kimo calls you: your name if you set one, otherwise bro."""
    name = settings.get("name", "").strip()
    return " ".join(w[:1].upper() + w[1:] for w in name.split()) or "bro"


ai.USER_NAME = nick() if settings.get("name", "").strip() else ""


def cloud_url():
    return settings.get("cloud_url") or DEFAULT_SETTINGS["cloud_url"]


def reply_line():
    return settings["reply"].replace("{name}", nick())


def current_voice():
    voices = {**DEFAULT_SETTINGS["voices"], **settings.get("voices", {})}
    return voices.get(settings["voice"], "en-GB-RyanNeural")


def sounds_like_kimo(word):
    word = word.strip("'s")
    if word in WAKE_WORDS:
        return True
    close = difflib.SequenceMatcher(None, word, "kimo").ratio()
    return close >= 0.6 or (close >= 0.5 and word[:1] in "kcq")


def after_wake_word(heard):
    """None if Kimo wasn't called, otherwise whatever came after his name.

    Speech recognition often mishears "Kimo" ("Kim", "key mo", "chemo"...),
    so this is forgiving: a word that sounds close counts, and so does just
    "hey something" on its own.
    """
    words = heard.split()
    for i, word in enumerate(words):
        if sounds_like_kimo(word):
            return " ".join(words[i + 1:])
        if i + 1 < len(words) and sounds_like_kimo(word + words[i + 1]):  # "key mo"
            return " ".join(words[i + 2:])
    if len(words) == 2 and words[0] in GREETINGS:  # "hey only", "hey kin"...
        return ""
    return None


# ------------------------------------------------------------- helpers

WEBSITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "instagram": "https://www.instagram.com",
    "tiktok": "https://www.tiktok.com",
    "netflix": "https://www.netflix.com",
    "gmail": "https://mail.google.com",
    "claude": "https://claude.ai",
    "wikipedia": "https://www.wikipedia.org",
    "maps": "https://maps.google.com",
}

# What you say -> the app's real name on a Mac
APP_NAMES = {
    "settings": "System Settings",
    "system settings": "System Settings",
    "app store": "App Store",
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "chrome": "Google Chrome",
    "calculator": "Calculator",
    "notes": "Notes",
    "music": "Music",
    "photos": "Photos",
    "messages": "Messages",
    "whatsapp": "WhatsApp",
    "spotify": "Spotify",
    "xcode": "Xcode",
    "terminal": "Terminal",
    "finder": "Finder",
    "safari": "Safari",
    "camera": "Photo Booth",
    "photo booth": "Photo Booth",
    "facetime": "FaceTime",
    "calendar": "Calendar",
    "mail": "Mail",
    "arduino": "Arduino IDE",
    "unity": "Unity Hub",
}

JOKES = [
    "Why do programmers mix up Halloween and Christmas? Because Oct 31 is Dec 25.",
    "Why did the computer go to the doctor? It had a virus.",
    "I would tell you a UDP joke, but you might not get it.",
    "Why do Java developers wear glasses? Because they don't C sharp.",
    "There are 10 kinds of people. Those who understand binary, and those who don't.",
]

NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fifteen": 15,
                "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}


def timer_seconds(text):
    """'5 minutes' -> 300. Returns 0 if there's no length in it."""
    total = 0
    for amount, unit in re.findall(r"(\d+|[a-z]+)\s+(second|minute|hour)", text):
        number = int(amount) if amount.isdigit() else NUMBER_WORDS.get(amount, 0)
        total += number * {"second": 1, "minute": 60, "hour": 3600}[unit]
    if "half an hour" in text:
        total += 1800
    return total


def say_duration(seconds):
    if seconds % 3600 == 0:
        n, unit = seconds // 3600, "hour"
    elif seconds % 60 == 0:
        n, unit = seconds // 60, "minute"
    else:
        n, unit = seconds, "second"
    return f"{n} {unit}" + ("s" if n != 1 else "")


def maths(text):
    """'what is 5 plus 3' -> 8. None if it isn't a sum."""
    sum_text = text
    for word, sign in [("multiplied by", "*"), ("divided by", "/"), ("plus", "+"),
                       ("minus", "-"), ("times", "*"), (" x ", " * "), ("×", "*"), ("÷", "/")]:
        sum_text = sum_text.replace(word, sign)
    sum_text = re.sub(r"^(what is|what's|whats|calculate)\s*", "", sum_text).strip(" ?")
    if not re.fullmatch(r"[\d\s.+\-*/()]+", sum_text) or not re.search(r"\d\s*[+\-*/]", sum_text):
        return None
    try:
        answer = eval(sum_text, {"__builtins__": {}})  # only digits and + - * / ( ) get here
    except Exception:
        return None
    answer = round(answer, 4)
    return int(answer) if answer == int(answer) else answer


def weather():
    try:
        with urlopen("https://wttr.in/?format=%C|%t", timeout=6) as page:
            condition, temp = page.read().decode().strip().split("|")
        temp = temp.replace("+", "").replace("°C", " degrees").replace("°F", " degrees")
        return f"It's {condition.lower()} and {temp} outside."
    except Exception:
        return "I couldn't get the weather right now."


def battery():
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    found = re.search(r"(\d+)%", out)
    if not found:
        return "I couldn't find a battery."
    charging = "and charging" if "charging" in out and "discharging" not in out else ""
    return f"Your battery is at {found.group(1)} percent {charging}".strip() + "."


def mac_script(script):
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True)
    except OSError as error:  # not a Mac
        print("!! Couldn't do that here:", error)


def music_app(text, action):
    app = "Spotify" if "spotify" in text else "Music"
    mac_script(f'tell application "{app}" to {action}')


def strip_words(text, words):
    for word in sorted(words, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text)
    return " ".join(text.split())

# ------------------------------------------------------------------ brain


class Brain(QThread):
    """Listens in the background and tells the island what's going on."""

    status = Signal(str, str)  # mode, text
    done = Signal()
    quit_app = Signal()
    compose = Signal(dict)     # show the message card
    card_command = Signal(str)  # "send" / "cancel" said out loud while the card is open
    card_open = False

    def say(self, text, cache=False):
        self.status.emit("speaking", text)
        voice.speak(text, current_voice(), cache=cache)

    ai = None  # the AI brain (brain.py), switched on in run()
    ears_ref = None

    def handle(self, command, from_ai=False):
        """Work out what you asked for and do it. Checked top to bottom.
        Anything Kimo has no command for goes to the AI brain at the end."""
        c = command or ""
        has = lambda *words: any(w in c for w in words)

        if not c:
            self.say(f"I didn't catch that, {nick()}.")

        # --- chatting
        elif has("what can you do") or c in ("help", "help me"):
            self.say("I can tell the time, date and weather, open apps and websites, "
                     "search Google or YouTube, set timers, do maths, control music and volume, "
                     "take screenshots, check your battery and change my voice. "
                     "And anything else, just ask me. I'll think about it.")
        elif has("how are you"):
            self.say("I'm good, thanks for asking. How about you?")
        elif has("your name", "who are you"):
            self.say("I'm Kimo, your assistant.")
        elif has("who made you", "who created you"):
            self.say("Yasin built me.")
        elif has("thank"):
            self.say("Anytime.")
        elif has("hello", "hi kimo") or c in ("hi", "hey"):
            self.say("Hey! What do you need?")
        elif has("joke"):
            self.say(random.choice(JOKES))
        elif has("flip a coin", "toss a coin"):
            self.say(f"It's {random.choice(['heads', 'tails'])}.")
        elif has("roll a dice", "roll a die", "dice"):
            self.say(f"You rolled a {random.randint(1, 6)}.")

        # --- settings
        elif has("voice") and has("girl", "female", "woman"):
            settings["voice"] = "girl"
            save_settings()
            self.say("Done. This is my new voice.")
        elif has("voice") and has("boy", "male", "man"):
            settings["voice"] = "boy"
            save_settings()
            self.say("Done. This is my new voice.")
        elif has("goodbye", "go to sleep", "stop listening", "shut down kimo"):
            self.say(f"Bye, {nick()}. See you later.")
            self.quit_app.emit()

        # --- time and stuff
        elif has("timer"):
            seconds = timer_seconds(c)
            if not seconds:
                self.say("How long? Say something like, set a timer for 5 minutes.")
            else:
                threading.Timer(seconds, self.timer_done).start()
                self.say(f"Timer set for {say_duration(seconds)}.")
        elif has("what time", "the time", "time is it"):
            now = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
            self.say(f"It's {now}.")
        elif has("weather", "temperature", "hot outside", "cold outside"):
            self.say(weather())
        elif has("the date", "what day", "date today", "today's date"):
            self.say(datetime.datetime.now().strftime("It's %A, %B %d."))
        elif has("battery"):
            self.say(battery())
        elif maths(c) is not None:
            self.say(f"That's {maths(c)}.")

        # --- music and volume
        elif has("pause", "stop the music", "stop music"):
            music_app(c, "pause")
            self.say("Paused.")
        elif has("next song", "skip"):
            music_app(c, "next track")
            self.say("Next one.")
        elif has("play music", "play some music", "resume"):
            music_app(c, "play")
            self.say("Playing.")
        elif has("unmute"):
            mac_script("set volume without output muted")
            self.say("Sound's back on.")
        elif has("mute"):
            self.say("Muting.")
            mac_script("set volume with output muted")
        elif has("volume up", "louder", "turn it up"):
            mac_script("set volume output volume ((output volume of (get volume settings)) + 15)")
            self.say("Louder.")
        elif has("volume down", "quieter", "turn it down"):
            mac_script("set volume output volume ((output volume of (get volume settings)) - 15)")
            self.say("Quieter.")

        # --- computer
        elif has("screenshot", "screen shot"):
            stamp = datetime.datetime.now().strftime("%H-%M-%S")
            path = os.path.expanduser(f"~/Desktop/Kimo screenshot {stamp}.png")
            self.say("Say cheese.", cache=True)
            subprocess.run(["screencapture", "-x", path])
            self.say("Screenshot saved on your desktop.")
        elif re.search(r"\block\b", c):
            self.say("Locking your Mac.")
            subprocess.run(["pmset", "displaysleepnow"])

        # --- messages and documents
        elif self.card_open and has("send it", "send", "yes", "go ahead"):
            self.card_command.emit("send")
        elif self.card_open and has("cancel", "don't send", "never mind"):
            self.card_command.emit("cancel")
        elif re.search(r"\b(message|text|email|whatsapp|imessage)\b", c) and not from_ai:
            if self.ai and self.ai.ready:
                self.think(c)  # the AI writes it nicely
            else:
                draft = messaging.parse_spoken(c)
                if draft:
                    self.show_draft(draft)
                else:
                    self.say("Who's it to, and what should it say?")
        elif re.search(r"\b(draw|paint)\b", c) or re.search(
                r"\b(make|create|generate)\b.*\b(picture|image|drawing)\b", c):
            self.make_picture(c)
        elif has("presentation", "slides", "slideshow"):
            self.make_file("presentation", c)
        elif has("document", "essay", "report", "write me", "write a"):
            self.make_file("document", c)

        # --- web
        elif c.startswith("open ") or " open " in f" {c} ":
            self.open_thing(c.split("open", 1)[1].strip(" .!?"))
        elif "youtube" in c and has("search", "play", "find"):
            query = strip_words(c, ["search", "youtube", "for", "on", "play", "find"])
            webbrowser.open("https://www.youtube.com/results?search_query=" + quote_plus(query))
            self.say(f"Here's {query} on YouTube.")
        elif has("search for", "google", "look up", "search"):
            query = strip_words(c, ["search for", "search", "google", "look up", "for"])
            webbrowser.open("https://www.google.com/search?q=" + quote_plus(query))
            self.say(f"Searching for {query}.")

        else:
            self.think(c, from_ai)

    def think(self, said, from_ai=False):
        """No command for this, so ask the AI brain."""
        if from_ai or not self.ai:
            self.say("I'm not sure how to do that yet.")
            return
        self.status.emit("thinking", said)
        reply = self.ai.think(said)
        if not reply and self.ai.ready:
            self.say(f"Sorry {nick()}, my brain took too long. Ask me again.")
        elif not reply:
            self.say("My AI brain is off right now. Add a Gemini key or open the Ollama app.")
        elif reply.upper().startswith("DO:"):
            self.do_ai_action(reply)
        else:
            self.say(reply)

    def do_ai_action(self, reply):
        """The AI picked an action ('DO: ...'). Messages and files keep their exact words."""
        raw = reply[3:].strip()
        word = raw.split(None, 1)[0].lower() if raw else ""
        print(f"   (AI chose: {raw[:80]})")
        if word in ("message", "email"):
            self.show_draft(messaging.parse_ai_action(raw))
        elif word in ("document", "presentation"):
            self.make_file(word, raw.split(None, 1)[1] if " " in raw else raw)
        elif word == "picture":
            self.make_picture(raw.split(None, 1)[1] if " " in raw else "")
        else:
            self.handle(voice.tidy(raw), from_ai=True)

    def show_draft(self, draft):
        """Pop up the message card. Nothing is sent until the Send button (or 'send it')."""
        if not draft.get("body"):
            self.say("What should the message say?")
            return
        self.card_open = True
        self.compose.emit(draft)
        app = messaging.APPS.get(draft["app"], draft["app"])
        self.say(f"Here's your message to {draft['who']} on {app}. Press send, or say send it.")

    def make_file(self, kind, about):
        """Write a document or presentation with the AI and open it."""
        if not (self.ai and self.ai.ready):
            self.say("I need my AI brain for that. Add a Gemini key in Settings.")
            return
        topic = re.sub(r"^(make|create|write|do)( me)?( a| an)?\s*", "", about).strip() or about
        self.status.emit("thinking", f"Writing your {kind}…")
        self.say(f"On it. Writing your {kind} now.", cache=True)
        lowered = about.lower()
        if any(w in lowered for w in ("no pictures", "no photos", "without pictures", "no images")):
            pictures = None
        else:  # real photos, unless they asked for AI ones
            mode = "ai" if re.search(r"\b(ai|generated|made up)\b.*\b(pictures?|images?|photos?)\b",
                                     lowered) else "photo"
            pictures = lambda description: images.get_picture(description, mode, cloud_url())  # noqa: E731
        try:
            if kind == "presentation":
                path, title = documents.make_presentation(topic, self.ai, documents.slide_count(about),
                                                          pictures)
            else:
                path, title = documents.make_document(topic, self.ai, pictures=pictures)
        except ImportError:
            self.say("I need two helpers for that. Run: pip install python-docx python-pptx")
            return
        except Exception as error:
            print("!! Couldn't make the file:", error)
            self.say(f"Sorry {nick()}, that didn't work. Try asking again.")
            return
        print(f"   (saved {path})")
        self.say(f"Done! {title} is open, and saved in Documents, in the Kimo folder.")

    def make_picture(self, description):
        """Draw a brand new picture with AI, save it and open it."""
        description = re.sub(r"^(draw|make|create|generate|paint)( me)?( a| an)?\s*"
                             r"((ai )?(picture|image|photo|drawing)s?( of)?\s*)?", "", description).strip()
        if not description:
            self.say("What should I draw?")
            return
        self.status.emit("thinking", f"Drawing {description}…")
        self.say("Drawing it now.", cache=True)
        data = images.ai_picture(description, cloud_url())
        if not data:
            self.say(f"Sorry {nick()}, I couldn't draw that right now.")
            return
        path = images.save_picture(data, description, os.path.join(documents.FOLDER, "Pictures"))
        print(f"   (saved {path})")
        subprocess.run(["open", path]) if platform.system() == "Darwin" else None
        self.say("Here you go!")

    def open_thing(self, name):
        """Open a website or an app by name."""
        for word, url in WEBSITES.items():
            if word in name:
                webbrowser.open(url)
                self.say(f"Opening {word.title()}.")
                return
        app = APP_NAMES.get(name, name)
        found = subprocess.run(["open", "-a", app], capture_output=True).returncode == 0
        self.say(f"Opening {app}." if found else f"I couldn't find an app called {name}.")

    def timer_done(self):
        voice.chime()
        self.status.emit("wake", "")
        self.say("Time's up!", cache=True)
        time.sleep(1.0)
        self.done.emit()

    def run(self):
        self.ai = ai.Brain(settings.get("brain", "auto"), settings.get("brain_model", "auto"),
                           settings.get("gemini_model", "auto"), cloud_url())
        threading.Thread(target=self.ai.connect, daemon=True).start()
        threading.Thread(target=self.warm_up_voice, daemon=True).start()
        ears = self.ears_ref = voice.Ears(settings.get("ears", "base.en"))
        ears.calibrate()
        print("Kimo is listening. Say 'Hey Kimo'.")
        while True:
            try:
                heard = ears.listen()
            except Exception as error:  # the mic hiccuped: wait a moment and keep going
                print("!! Listening problem:", error)
                time.sleep(1)
                continue
            if heard:
                print(f"You: {heard}")
            command = after_wake_word(heard)
            if command is None:
                continue

            try:
                self.answer_call(ears, command)
            except Exception:  # one broken command must never make Kimo deaf
                import traceback
                traceback.print_exc()
                self.say(f"Sorry {nick()}, something went wrong there.")
            self.done.emit()

    def answer_call(self, ears, command):
        """Someone said "Hey Kimo": listen, answer, and keep chatting."""
        self.status.emit("wake", "")
        if command:  # "Hey Kimo, why is the sky blue?" all in one go
            voice.chime()
            self.respond(ears.last_audio, command)
        else:  # just "Hey Kimo"
            if settings.get("speak_reply"):  # he says "Yeah bro?" out loud, then beeps
                voice.chime()
                self.say(reply_line(), cache=True)
                said = self.ask(ears, "Go ahead.")
            else:  # like Siri: a chime, and he's listening straight away
                voice.chime(wait=True)
                said = self.ask(ears, reply_line(), beep=False)
            if said is None:  # one more try before giving up
                self.say("Say that again?", cache=True)
                said = self.ask(ears, "Listening…")
            if said is None:
                self.say(f"I didn't catch that, {nick()}.")
        self.conversation(ears)

    def warm_up_voice(self):
        """Get the things he says a lot ready before you ask, so nothing is slow the first time."""
        for line in [reply_line(), "Say that again?", f"Anytime, {nick()}."]:
            voice.prepare(line, current_voice())

    def reconnect_brain(self):
        """Settings changed: switch the AI brain on again with the new choices."""
        self.ai = ai.Brain(settings.get("brain", "auto"), settings.get("brain_model", "auto"),
                           settings.get("gemini_model", "auto"), cloud_url())
        threading.Thread(target=self.ai.connect, daemon=True).start()
        threading.Thread(target=self.warm_up_voice, daemon=True).start()

    def respond(self, audio, text=None):
        """Work out what was said and answer it. Returns what was heard ('' if nothing).

        With Gemini on, the recording goes straight to Gemini, which hears it far
        better than the little speech model, and answers in the same trip.
        """
        if audio is not None and self.ai and self.ai.can_hear():
            self.status.emit("thinking", text or "…")
            waiting = [True]
            if text is None and self.ears_ref:  # show his own quick guess while Gemini works
                def quick_guess():
                    guess = self.ears_ref.transcribe(audio)
                    if guess and waiting[0]:
                        self.status.emit("thinking", guess)
                threading.Thread(target=quick_guess, daemon=True).start()
            result = self.ai.hear_and_think(audio.get_wav_data(convert_rate=16000))
            waiting[0] = False
            if result is not None:
                heard, reply = result
                heard = voice.tidy(heard)
                print(f"You (heard): {heard or '(nothing)'}")
                if not heard:
                    return ""
                heard = after_wake_word(heard) or heard
                if heard in DONE_WORDS:
                    return heard
                self.status.emit("thinking", heard)
                if reply.upper().startswith("DO:"):
                    self.do_ai_action(reply)
                else:
                    self.say(reply or f"Hmm, I'm not sure, {nick()}.")
                return heard
        # No Gemini (or it failed): use the speech model's words
        if text is None:
            text = self.ears_ref.transcribe(audio) if (audio is not None and self.ears_ref) else ""
            print(f"You: {text or '(nothing)'}")
        if not text:
            return ""
        if text in DONE_WORDS:
            return text
        self.status.emit("thinking", text)
        self.handle(text)
        return text

    def conversation(self, ears):
        """Keep chatting without 'Hey Kimo' each time, until you go quiet or say no."""
        for _ in range(6):
            self.status.emit("listening", "Anything else?")
            audio = ears.record(timeout=6)
            if audio is None:
                return
            said = self.respond(audio)
            if not said:
                return
            if said in DONE_WORDS:
                self.say(f"Anytime, {nick()}.", cache=True)
                time.sleep(0.6)
                return

    def ask(self, ears, prompt, beep=True):
        """Show 'listening' (and beep), wait up to 8 seconds for you to talk, and answer.
        Returns what was heard, or None if nothing was."""
        self.status.emit("listening", prompt)
        if beep:
            voice.ready_beep()
        print("   (listening... talk now)")
        audio = ears.record(timeout=8)
        if audio is None:
            return None
        said = self.respond(audio)
        return said or None


class DemoBrain(Brain):
    """Plays ONE pretend conversation so you can see the island. Not listening!"""

    def run(self):
        print("DEMO: this is pretend. Kimo is NOT listening to you in demo mode.")
        time.sleep(1.0)
        voice.chime()
        self.status.emit("wake", "")
        time.sleep(0.5)
        self.say(reply_line(), cache=True)
        self.status.emit("listening", "Go ahead.")
        time.sleep(2.0)
        self.status.emit("thinking", "what time is it (pretend)")
        time.sleep(1.2)
        self.handle("what time is it")
        time.sleep(1.2)
        self.done.emit()
        time.sleep(0.6)
        print("DEMO finished. Run 'python3 kimo.py' (no --demo) to really talk to Kimo.")
        self.quit_app.emit()

# -------------------------------------------------------------------- go


def hide_dock_icon():
    if platform.system() == "Darwin":
        try:
            from AppKit import NSApplication
            NSApplication.sharedApplication().setActivationPolicy_(1)
        except Exception:
            pass


def main():
    if "--gemini-key" in sys.argv:  # python3 kimo.py --gemini-key YOUR_KEY
        position = sys.argv.index("--gemini-key")
        if position + 1 >= len(sys.argv):
            print("Put your key after it, like: python3 kimo.py --gemini-key YOUR_KEY")
            return
        ai.save_gemini_key(sys.argv[position + 1])
        print("Saved your Gemini key in kimo_secrets.json (it never goes to GitHub).")
        print("Now run: python3 kimo.py")
        return

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Control + C stops Kimo
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    hide_dock_icon()

    style = settings.get("hud_style", "auto")
    if "--style" in sys.argv[:-1]:  # e.g. python3 kimo.py --demo --style windows
        style = sys.argv[sys.argv.index("--style") + 1]
    island = Island(style)
    brain = DemoBrain() if "--demo" in sys.argv else Brain()
    brain.status.connect(island.set_status)
    brain.done.connect(island.tuck)
    brain.quit_app.connect(app.quit)

    # Settings window + menu bar icon
    window = SettingsWindow(settings, save_settings, ai.save_gemini_key, lambda: bool(ai.gemini_key()),
                            ai.save_groq_key, lambda: bool(ai.groq_key()))

    def settings_saved():
        ai.USER_NAME = nick() if settings.get("name", "").strip() else ""
        if not isinstance(brain, DemoBrain):
            brain.reconnect_brain()

    window.saved.connect(settings_saved)

    # The message card (Kimo writes it, you press Send)
    card = MessageCard()
    brain.compose.connect(card.show_draft)
    brain.card_command.connect(card.command)

    def message_finished(worked, words):
        card.done(worked, words)
        if worked or words.startswith("Okay"):
            brain.card_open = False
        threading.Thread(target=brain.say, args=(words,), daemon=True).start()

    card.finished.connect(message_finished)
    show_log = None
    if "--app" in sys.argv:  # started from Kimo.app: his prints go to a log file
        log_file = os.path.join(HERE, "kimo.log")
        show_log = lambda: subprocess.Popen(["open", "-a", "Console", log_file])  # noqa: E731
    tray = MenuBarIcon(window.open, app.quit, show_log)  # noqa: F841 (must stay alive)
    if "name" not in saved_settings_on_disk():  # first time: say hello and ask their name
        window.open()

    brain.start()
    app.exec()
    os._exit(0)  # end at once: the listening thread is stuck waiting on the mic, and that's fine


if __name__ == "__main__":
    main()
