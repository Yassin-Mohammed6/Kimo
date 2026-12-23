"""Kimo's mouth and ears.

Mouth: edge-tts makes the voice, afplay plays it. Phrases Kimo says a lot
(like "Yeah bro?") are saved in voice_cache/ so they play instantly.

Ears: faster-whisper runs speech-to-text right on your computer. It's much
better at accents than the free Google one, and needs no internet once the
model is downloaded. If it isn't installed, Kimo falls back to Google.
"""

import hashlib
import math
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "voice_cache")
EDGE_TTS = shutil.which("edge-tts") or os.path.join(os.path.dirname(sys.executable), "edge-tts")


# ------------------------------------------------------------------ mouth

def play(path, wait=True):
    command = ["afplay", path]  # Mac for now; Windows gets its own later
    try:
        if wait:
            subprocess.run(command)
        else:
            subprocess.Popen(command)
    except OSError as error:
        print("!! Couldn't play sound:", error)


def _make_voice(text, voice, path):
    """Turn text into an mp3. Runs inside Kimo (no extra program to start = faster)."""
    try:
        import edge_tts
        edge_tts.Communicate(text, voice).save_sync(path)
        return True
    except ImportError:
        made = subprocess.run([EDGE_TTS, "--voice", voice, "--text", text, "--write-media", path],
                              capture_output=True, text=True)
        return made.returncode == 0


def prepare(text, voice):
    """Make a cached phrase ahead of time, so the first time he says it is instant too."""
    spoken = text.replace("Kimo", "Keemo")
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"{voice}|{spoken}".encode()).hexdigest()[:12]
    path = os.path.join(CACHE, key + ".mp3")
    if not os.path.exists(path):
        try:
            _make_voice(spoken, voice, path)
        except Exception:
            pass


def sentences(text):
    """Split an answer into sentences, joining tiny ones so it doesn't sound choppy."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    # Start talking sooner: if the first sentence is long, say its first bit on its own
    if parts and len(parts[0]) > 70:
        cut = re.search(r"^(.{20,60}?[,;])\s+", parts[0])
        if cut:
            parts[0:1] = [cut.group(1), parts[0][cut.end():]]
    joined = []
    for part in parts:
        if joined and len(joined[-1]) < 25:
            joined[-1] += " " + part
        else:
            joined.append(part)
    return joined or [text]


def for_speaking(text):
    """Tidy text so the voice reads it naturally: no emojis, markdown, links or odd symbols."""
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"[*_#`~>|]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)  # emojis
    text = text.replace("&", " and ").replace("%", " percent").replace("°C", " degrees")
    text = text.replace("...", ",").replace("…", ",").replace(" - ", ", ").replace(" — ", ", ")
    return " ".join(text.split())


def speak(text, voice, cache=False):
    """Say something out loud. cache=True keeps the sound file for next time.

    Long answers are made one sentence at a time: Kimo starts talking as soon
    as the first sentence is ready, while the next ones are made in the background.
    """
    print(f"Kimo: {text}")
    spoken = for_speaking(text).replace("Kimo", "Keemo")  # so the voice says the name right
    started = time.time()
    try:
        if cache:
            os.makedirs(CACHE, exist_ok=True)
            key = hashlib.md5(f"{voice}|{spoken}".encode()).hexdigest()[:12]
            path = os.path.join(CACHE, key + ".mp3")
            if os.path.exists(path) or _make_voice(spoken, voice, path):
                play(path)
            return

        ready = queue.Queue()

        def maker():
            for number, sentence in enumerate(sentences(spoken)):
                path = os.path.join(tempfile.gettempdir(), f"kimo_say_{number}.mp3")
                try:
                    ok = _make_voice(sentence, voice, path)
                except Exception as error:
                    print("!! Kimo's voice failed:", error)
                    ok = False
                if not ok:
                    break
                ready.put(path)
            ready.put(None)

        threading.Thread(target=maker, daemon=True).start()
        first = True
        while (path := ready.get()) is not None:
            if first:
                print(f"   (started talking after {time.time() - started:.1f}s)")
                first = False
            play(path)
    except Exception as error:
        print("!! Kimo's voice failed:", error)


def chime(wait=False):
    """A quick two-note 'I heard you' sound. wait=True: finish it before listening."""
    _tone("chime.wav", [(880, 0.07), (1318.5, 0.11)], wait=wait)


def ready_beep():
    """A tiny high blip that means 'talk now, I'm listening'."""
    _tone("ready.wav", [(1568, 0.06)], wait=True)  # wait, so the mic doesn't hear the beep


def _tone(name, notes, wait=False):
    """Make a little sound out of sine waves (only the first time), then play it."""
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        os.makedirs(CACHE, exist_ok=True)
        rate, frames = 44100, bytearray()
        for freq, length in notes:
            count = int(rate * length)
            for i in range(count):
                fade = min(1.0, i / 300) * (1 - i / count) ** 2
                frames += struct.pack("<h", int(9000 * fade * math.sin(2 * math.pi * freq * i / rate)))
        with wave.open(path, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(bytes(frames))
    play(path, wait=wait)


# ------------------------------------------------------------------- ears

def tidy(text):
    """Lowercase, and drop punctuation (but keep decimals like 2.5)."""
    text = text.lower().replace("×", " times ").replace("÷", " divided by ")
    text = re.sub(r"(?<!\d)[.,]|[.,](?!\d)|[!?;:\"]", " ", text)
    return " ".join(text.split())


class Ears:
    def __init__(self, model_name="base.en"):
        import speech_recognition as sr
        self.sr = sr
        self.recognizer = sr.Recognizer()
        self.recognizer.pause_threshold = 0.6         # how long a pause means you've finished
        self.recognizer.non_speaking_duration = 0.4
        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.dynamic_energy_ratio = 1.3     # pick up quieter voices
        self.mic = sr.Microphone(sample_rate=16000)
        self.whisper = None
        self.last_audio = None
        # Load the better ears in the background, so Kimo can start straight
        # away with Google's ears and switch over the moment they're ready.
        threading.Thread(target=self._load_whisper, args=(model_name,), daemon=True).start()

    def _load_whisper(self, model_name):
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            print("(faster-whisper isn't installed, so Kimo is using Google's free speech recognition)")
            return
        try:
            from faster_whisper.utils import download_model
            try:  # already downloaded? then this is instant
                path = download_model(model_name, local_files_only=True)
            except Exception:
                print(f"Downloading Kimo's new ears ({model_name}) in the background.")
                print("Kimo works with his old ears until it's done. Don't stop him!")
                path = download_model(model_name)
            self.whisper = WhisperModel(path, device="cpu", compute_type="int8")
            print(">> Kimo's new ears are ready.")
        except Exception as error:
            print("!! Couldn't load Kimo's new ears:", error, "- using Google instead")

    def calibrate(self):
        print("Getting used to the room noise...")
        with self.mic as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=1)
        # don't let a noisy moment make him deaf to normal talking
        self.recognizer.energy_threshold = min(self.recognizer.energy_threshold, 400)

    def record(self, timeout=None):
        """Wait for you to say something and return the recording (or None)."""
        with self.mic as source:
            try:
                return self.recognizer.listen(source, timeout=timeout, phrase_time_limit=12)
            except self.sr.WaitTimeoutError:
                if timeout:
                    print("   (heard nothing)")
                return None

    def listen(self, timeout=None):
        """Wait for you to say something and return it as tidy text.
        The recording is kept in self.last_audio too."""
        audio = self.last_audio = self.record(timeout)
        if audio is None:
            return ""
        text = self.transcribe(audio)
        if not text and timeout:
            print("   (heard a sound but couldn't make out any words)")
        return text

    def transcribe(self, audio):
        started = time.time()
        text = self._transcribe(audio)
        if text:
            print(f"   (understood in {time.time() - started:.1f}s)")
        return text

    def _transcribe(self, audio):
        if self.whisper:
            import numpy as np
            raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
            samples = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
            segments, _ = self.whisper.transcribe(
                samples, language="en", beam_size=1, vad_filter=True,
                hotwords="Kimo", condition_on_previous_text=False)
            text = " ".join(s.text for s in segments
                            if not (s.no_speech_prob > 0.8 and s.avg_logprob < -1.0))
            return tidy(text)
        try:
            return tidy(self.recognizer.recognize_google(audio))
        except (self.sr.UnknownValueError, self.sr.RequestError):
            return ""
