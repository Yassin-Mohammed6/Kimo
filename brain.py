"""Kimo's thinking brain.

When you say something Kimo has no command for, he asks an AI instead, so
he can answer anything ("why is the sky blue?", "help me name my cat").
The AI can also pick one of Kimo's commands, so "put on some tunes" still
plays music.

Three brains to choose from:
  groq   - runs Meta's Llama and Whisper super fast, free tier. Your own
           free key from https://console.groq.com/keys goes in Settings.
  gemini - Google's Gemini, online. Smart and fast. Out of the box Kimo
           uses the shared "Kimo Cloud" (a relay on Cloudflare that holds
           the key, see cloud/). It can get busy if lots of people use it,
           so you can paste your own free key from
           https://aistudio.google.com/apikey into Settings.
  ollama - a model running on your own computer in the Ollama app.
           Free, private, works offline.
With "brain": "auto", Kimo tries Groq first (fastest), then Gemini, then Ollama.

Your key lives in kimo_secrets.json, which is never uploaded to GitHub.
"""

import base64
import json
import os
import re
import shutil
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))
# Cloudflare turns away requests that say "Python-urllib", so Kimo says who he is
USER_AGENT = "Kimo/1.0 (voice assistant)"
SECRETS_FILE = os.path.join(HERE, "kimo_secrets.json")

OLLAMA = "http://localhost:11434"
OLLAMA_FAVOURITES = ["qwen2.5", "gemma4", "llama3.2", "gemma3", "mistral", "phi"]
GEMINI = "https://generativelanguage.googleapis.com/v1beta"

USER_NAME = ""  # set by kimo.py from the settings

PERSONALITY = """You are Kimo, a voice assistant on {user}'s computer. Yasin made you (he's your creator).
Everything you write is spoken out loud by a voice, so talk like a real person in a normal conversation:
- Sound like a relaxed, friendly mate chatting, not a robot, a hype post or a movie AI.
  Never say things like "operating at peak efficiency", "systems online", "how may I assist you",
  "as an AI" or "I'm just a program". No catchphrases, no hashtags.
- Match the question: a quick "how are you" gets a quick, natural answer ("I'm good, thanks! You?").
  Most answers are 1 or 2 short sentences; only go longer if they ask you to explain something.
- Plain spoken words only: no lists, markdown, emojis, symbols or links. Write numbers the way you'd say them.
- Use their name ({nick}) now and then, not in every reply.
- Be honest: if you don't know something current (news, prices, scores), say so.
- What they say comes through a microphone, so words can be misheard. Work out what they most likely meant,
  especially names: "new sala" is probably "Mo Salah", "elon mask" is "Elon Musk". Spell names correctly.

You can also make the computer do things. If they want one of these actions, reply with ONLY
"DO: " and the action, exactly as written, and nothing else:
DO: what time is it
DO: what's the date
DO: weather
DO: battery
DO: set a timer for <N> minutes
DO: open <app or website>
DO: search for <something>
DO: play <something> on youtube
DO: play music
DO: pause
DO: next song
DO: volume up
DO: volume down
DO: mute
DO: take a screenshot
DO: lock
DO: use a girl voice
DO: use a boy voice
DO: goodbye
DO: message <who> | <app they named, or any> | <the message, written ready to send, as if they wrote it>
DO: email <who> | <app they named, or any> | <subject> | <the email, written ready to send>
DO: document <what it's about, plus any details they gave>
DO: presentation <what it's about, plus any details they gave, like how many slides or "AI pictures">
DO: picture <a clear description of the picture to draw>
Example: they say "put on some tunes" -> you reply "DO: play music".
Otherwise just answer normally."""


def personality():
    return PERSONALITY.replace("{user}", USER_NAME or "your owner").replace("{nick}", USER_NAME or "bro")


def hear_instructions():
    return HEAR_INSTRUCTIONS.replace("{user}", USER_NAME or "your owner")


# ------------------------------------------------------------------ keys

def load_secrets():
    try:
        with open(SECRETS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_gemini_key(key):
    secrets = load_secrets()
    secrets["gemini_api_key"] = key.strip()
    with open(SECRETS_FILE, "w") as f:
        json.dump(secrets, f, indent=2)
    try:
        os.chmod(SECRETS_FILE, 0o600)  # only you can read it
    except OSError:
        pass


def gemini_key():
    return os.environ.get("GEMINI_API_KEY") or load_secrets().get("gemini_api_key")


def save_groq_key(key):
    secrets = load_secrets()
    secrets["groq_api_key"] = key.strip()
    with open(SECRETS_FILE, "w") as f:
        json.dump(secrets, f, indent=2)
    try:
        os.chmod(SECRETS_FILE, 0o600)
    except OSError:
        pass


def groq_key():
    return os.environ.get("GROQ_API_KEY") or load_secrets().get("groq_api_key")


def _json(url, payload=None, timeout=60, headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                                               **(headers or {})})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def clean(reply):
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S)  # some models think out loud
    return reply.replace("*", "").replace("#", "").strip()


# ------------------------------------------------------------------ groq

GROQ = "https://api.groq.com/openai/v1"
# Fastest good chat models first. Kimo checks which ones are actually available.
GROQ_FAVOURITES = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3",
                   "meta-llama/llama-4", "llama-3.3-70b", "llama-3.1-8b"]  # name starts


def _multipart(fields, file_field, filename, data, content_type):
    boundary = "----kimo" + os.urandom(8).hex()
    out = b""
    for name, value in fields.items():
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                f"{value}\r\n").encode()
    out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {content_type}\r\n\r\n").encode()
    out += data + f"\r\n--{boundary}--\r\n".encode()
    return out, f"multipart/form-data; boundary={boundary}"


class Groq:
    """Groq runs open models (like Meta's Llama) super fast, with a free tier.
    Its Whisper hears you in a fraction of a second."""
    name = "Groq"
    WAIT = 10

    def __init__(self, key, cloud_url=None):
        self.key = key
        self.base = GROQ if key else cloud_url.rstrip("/") + "/groq/openai/v1"
        self.auth = {"Authorization": f"Bearer {key}"} if key else {"x-kimo": "1"}
        if not key:
            self.name = "Groq via Kimo Cloud"
        self.model = None
        self.ears = "whisper-large-v3"  # the most accurate one: better with names and accents

    def discover(self):
        """Find which models we can use. Raises if Groq isn't available."""
        found = _json(f"{self.base}/models", headers=self.auth, timeout=8)
        ids = [m["id"] for m in found.get("data", []) if m.get("active", True)]
        chat = [m for start in GROQ_FAVOURITES for m in sorted(ids, reverse=True) if m.startswith(start)
                and not any(w in m for w in ("guard", "safeguard"))]
        if not chat:
            chat = [m for m in ids if not any(w in m for w in ("whisper", "guard", "tts", "orpheus",
                                                               "playai", "compound"))]
        if not chat:
            raise RuntimeError("no chat models")
        self.model = chat[0]
        whisper = sorted((m for m in ids if "whisper" in m), key=lambda m: "turbo" in m)
        if whisper and self.ears not in whisper:
            self.ears = whisper[0]

    def _chat(self, messages, max_tokens=500, json_mode=False, wait=None):
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens,
                "temperature": 0.7}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if "gpt-oss" in self.model:
            body["reasoning_effort"] = "low"   # think a little, answer fast
        elif "qwen3" in self.model:
            body["reasoning_format"] = "hidden"  # don't read its thinking out loud
        started = time.time()
        answer = _json(f"{self.base}/chat/completions", body, headers=self.auth,
                       timeout=wait or self.WAIT)
        print(f"   (Groq {self.model.split('/')[-1]} answered in {time.time() - started:.1f}s)")
        return answer["choices"][0]["message"]["content"] or ""

    def chat(self, history, said):
        messages = [{"role": "system", "content": personality()}] + history
        messages.append({"role": "user", "content": said})
        return self._chat(messages)

    def write(self, prompt):
        return self._chat([{"role": "user", "content": prompt}], max_tokens=6000, json_mode=True, wait=60)

    def transcribe(self, wav_bytes):
        body, content_type = _multipart(
            {"model": self.ears, "language": "en", "response_format": "json", "temperature": "0",
             # a hint about the kind of things said helps it spell names right
             "prompt": f"Hey Kimo, it's {USER_NAME or 'me'}. Make a document about Mohamed Salah."},
            "file", "kimo.wav", wav_bytes, "audio/wav")
        started = time.time()
        request = Request(f"{self.base}/audio/transcriptions", data=body,
                          headers={"Content-Type": content_type, "User-Agent": USER_AGENT, **self.auth})
        with urlopen(request, timeout=self.WAIT) as response:
            text = json.loads(response.read().decode()).get("text", "").strip()
        print(f"   (Groq heard you in {time.time() - started:.1f}s)")
        return text

    def hear(self, history, wav_bytes):
        heard = self.transcribe(wav_bytes)
        if not heard or heard.lower().strip(" .!?") in ("", "you", "thank you", "thanks for watching"):
            return "", ""
        return heard, self.chat(history, heard)


# ---------------------------------------------------------------- gemini

class Gemini:
    """Google's Gemini. Tries the quickest models first, with a short wait each,
    and moves on to the next model when one is busy or slow."""
    name = "Gemini"
    WAIT = 12  # seconds before giving up on a model

    def __init__(self, key, model="auto", cloud_url=None):
        self.key = key
        # No key of your own? Then go through Kimo Cloud, which adds the key on Cloudflare.
        self.base = GEMINI if key else cloud_url.rstrip("/") + "/v1beta"
        self.auth = {"x-goog-api-key": key} if key else {"x-kimo": "1"}
        if not key:
            self.name = "Gemini via Kimo Cloud"
        self.models = [] if model == "auto" else [model]
        self.models += ["gemini-flash-lite-latest", "gemini-flash-latest"]
        self.no_thinking_setting = set()  # models that refuse the 'think less' setting

    @property
    def model(self):
        return self.models[0]

    def discover(self):
        """Ask Google which models this key can use, fastest kind first."""
        found = _json(f"{self.base}/models?pageSize=500", headers=self.auth, timeout=10)
        names = [m["name"].split("/", 1)[1] for m in found.get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        usable = [n for n in names if "flash" in n and not any(
            word in n for word in ("image", "tts", "live", "audio", "embed", "robotics", "computer"))]

        def newest_first(name):
            version = re.search(r"(\d+(?:\.\d+)?)", name)
            return ("latest" in name, "preview" not in name and "exp" not in name,
                    float(version.group(1)) if version else 0.0)

        lite = sorted([n for n in usable if "lite" in n], key=newest_first, reverse=True)[:2]
        flash = sorted([n for n in usable if "lite" not in n], key=newest_first, reverse=True)[:2]
        wanted = [m for m in self.models if m in names and m not in ("gemini-flash-lite-latest",
                                                                      "gemini-flash-latest")]
        ordered = []
        for name in wanted + lite + flash:
            if name not in ordered:
                ordered.append(name)
        if ordered:
            self.models = ordered

    def _generate(self, contents, config):
        """Send to the first model that answers in time. Returns its text.
        Gives up after about 15 seconds in total, so Kimo never hangs for ages."""
        last_error = None
        deadline = time.time() + max(15, self.WAIT + 5)
        for model in list(self.models):
            left = deadline - time.time()
            if left < 2:
                break
            for attempt in range(2):  # a 2nd go only if the model refused the 'think less' setting
                settings = dict(config)
                if model not in self.no_thinking_setting:
                    settings["thinkingConfig"] = {"thinkingLevel": "minimal"}  # think less = faster
                started = time.time()
                try:
                    answer = _json(f"{self.base}/models/{model}:generateContent", {
                        "systemInstruction": {"parts": [{"text": personality()}]},
                        "contents": contents, "generationConfig": settings,
                    }, headers=self.auth, timeout=min(self.WAIT, left))
                except HTTPError as error:
                    if error.code == 400 and model not in self.no_thinking_setting:
                        self.no_thinking_setting.add(model)
                        continue
                    if error.code in (401, 403) or (error.code == 400 and "key" in str(error.read()).lower()):
                        if self.key:
                            print("!! Gemini didn't accept your API key. Paste it again in Kimo's Settings.")
                        else:
                            print("!! Kimo Cloud said no. Add your own free Gemini key in Settings.")
                        raise
                    if error.code == 429 and not self.key:
                        print("   (Kimo Cloud is busy. Your own free Gemini key in Settings fixes that.)")
                    print(f"   ({model} said {error.code}, trying the next one)")
                    last_error = error
                    break
                except Exception as error:  # timed out, or no internet
                    print(f"   ({model} took too long, trying the next one)")
                    last_error = error
                    break
                if model != self.models[0]:  # remember the one that worked
                    self.models.remove(model)
                    self.models.insert(0, model)
                print(f"   ({model} answered in {time.time() - started:.1f}s)")
                parts = answer["candidates"][0]["content"].get("parts", [])
                return "".join(p.get("text", "") for p in parts if not p.get("thought"))
        raise last_error or TimeoutError("Gemini took too long")

    @staticmethod
    def _history(history):
        return [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]} for m in history]

    def write(self, prompt):
        """Longer writing (documents, slides). Gets more time and more words."""
        old_wait, self.WAIT = self.WAIT, 45
        try:
            contents = [{"role": "user", "parts": [{"text": prompt}]}]
            return self._generate(contents, {"temperature": 0.7, "maxOutputTokens": 8192,
                                             "responseMimeType": "application/json"})
        finally:
            self.WAIT = old_wait

    def ping(self):
        """A tiny request to check Gemini answers (and warm it up)."""
        return self._generate([{"role": "user", "parts": [{"text": "Say hi in one word."}]}],
                              {"maxOutputTokens": 50})

    def chat(self, history, said):
        contents = self._history(history) + [{"role": "user", "parts": [{"text": said}]}]
        return self._generate(contents, {"temperature": 0.7, "maxOutputTokens": 1024})

    def hear(self, history, wav_bytes):
        """Send the recording itself: Gemini works out what was said AND answers, in one go.
        Returns (heard, reply)."""
        contents = self._history(history) + [{"role": "user", "parts": [
            {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav_bytes).decode()}},
            {"text": hear_instructions()},
        ]}]
        raw = self._generate(contents, {"temperature": 0.5, "maxOutputTokens": 1024,
                                        "responseMimeType": "application/json"}).strip()
        raw = re.sub(r"^```(json)?|```$", "", raw).strip()
        data = json.loads(raw)
        return str(data.get("heard", "")).strip(), str(data.get("reply", "")).strip()


HEAR_INSTRUCTIONS = """That recording is {user} talking to you right now (they may start with your name, Kimo).
Reply with ONLY this JSON: {"heard": "<exactly what he said, in English>", "reply": "<your answer, or DO: action>"}
If there's no clear speech in it, use {"heard": "", "reply": ""}."""


# ---------------------------------------------------------------- ollama

class Ollama:
    name = "Ollama"

    def __init__(self, model="auto"):
        self.wanted = model
        self.model = None

    def _start(self):
        path = (shutil.which("ollama") or next((p for p in [
            "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama",
            "/Applications/Ollama.app/Contents/Resources/ollama"] if os.path.exists(p)), None))
        if not path:
            return False
        subprocess.Popen([path, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(20):
            time.sleep(0.5)
            try:
                _json(f"{OLLAMA}/api/tags", timeout=2)
                return True
            except Exception:
                pass
        return False

    def connect(self):
        try:
            models = [m["name"] for m in _json(f"{OLLAMA}/api/tags", timeout=3)["models"]]
        except Exception:
            if not self._start():
                print("(Ollama is off, so there's no offline backup brain. That's fine if Gemini is on.)")
                return False
            models = [m["name"] for m in _json(f"{OLLAMA}/api/tags", timeout=3)["models"]]
        if not models:
            print("(Ollama has no models yet. Try: ollama pull qwen2.5)")
            return False
        if self.wanted != "auto" and any(m.startswith(self.wanted) for m in models):
            self.model = next(m for m in models if m.startswith(self.wanted))
        else:
            ranked = [m for name in OLLAMA_FAVOURITES for m in models if m.startswith(name)]
            self.model = (ranked or models)[0]
        try:  # load it into memory now, so the first answer is quick
            _json(f"{OLLAMA}/api/generate", {"model": self.model, "prompt": "hi", "keep_alive": "30m",
                                             "options": {"num_predict": 1}}, timeout=120)
        except Exception:
            pass
        return True

    def write(self, prompt):
        return _json(f"{OLLAMA}/api/chat", {
            "model": self.model, "messages": [{"role": "user", "content": prompt}], "stream": False,
            "format": "json", "keep_alive": "30m", "options": {"num_predict": 4000},
        }, timeout=300)["message"]["content"]

    def chat(self, history, said):
        messages = [{"role": "system", "content": personality()}] + history
        messages.append({"role": "user", "content": said})
        return _json(f"{OLLAMA}/api/chat", {
            "model": self.model, "messages": messages, "stream": False, "keep_alive": "30m",
            "options": {"num_predict": 160, "temperature": 0.7},
        }, timeout=90)["message"]["content"]


# ----------------------------------------------------------------- brain

class Brain:
    """Kimo's brains, best first: Groq (fastest), Gemini, then Ollama (offline).
    Your own keys always win over the shared Kimo Cloud."""

    def __init__(self, choice="auto", ollama_model="auto", gemini_model="auto", cloud_url=""):
        self.choice = choice
        g_key, q_key = gemini_key(), groq_key()
        self.groq = Groq(q_key, cloud_url) if (q_key or cloud_url) else None
        self.gemini = Gemini(g_key, gemini_model, cloud_url) if (g_key or cloud_url) else None
        self.ollama = Ollama(ollama_model)
        self.ready = []       # brains to try, best first
        self.connected = False
        self.history = []     # the last few things said, so follow-up questions make sense
        self.resting = {}     # brain -> time it can be tried again, after it failed

    def connect(self):
        """Switch on the brain(s). Returns True if at least one is ready."""
        self.ready = []
        if self.groq and self.choice in ("auto", "groq"):
            try:
                self.groq.discover()
                self.ready.append(self.groq)
            except Exception as error:
                print(f"(Groq isn't working: {error})")
        if self.gemini and self.choice in ("auto", "gemini"):
            try:
                self.gemini.discover()
            except Exception as error:
                print(f"   (couldn't list Gemini models: {error})")
            if not self.ready:  # warm Gemini up if it's the main brain
                try:
                    self.gemini.ping()
                except Exception:
                    print("(Gemini isn't answering right now - Google may be busy.)")
            self.ready.append(self.gemini)
        if self.choice in ("auto", "ollama") or not self.ready:
            if self.ollama.connect():
                self.ready.append(self.ollama)
        self.connected = True
        if self.ready:
            names = ", ".join(f"{b.name} ({b.model})" for b in self.ready)
            print(f">> Kimo's AI brain is on: {names}")
        else:
            print("(Kimo's AI brain is off. Add a Groq or Gemini key in Settings, or open Ollama.)")
        return bool(self.ready)

    def _ok(self, brain):
        return brain in self.ready and time.time() >= self.resting.get(brain.name, 0)

    def _failed(self, brain):
        self.resting[brain.name] = time.time() + 60
        print(f"   ({brain.name} is struggling, so Kimo will skip it for a minute)")

    def gemini_ok(self):
        return bool(self.gemini) and self._ok(self.gemini)

    def _remember(self, said, reply):
        if said and reply:
            self.history += [{"role": "user", "content": said},
                             {"role": "assistant", "content": reply}]
            self.history = self.history[-12:]

    def can_hear(self):
        """True if a brain that can listen to recordings (Groq or Gemini) is on."""
        if not self.connected:
            self.connect()
        return any(self._ok(b) for b in (self.groq, self.gemini) if b)

    def hear_and_think(self, wav_bytes):
        """Groq or Gemini listens to the recording and answers. Returns (heard, reply) or None."""
        for brain in (self.groq, self.gemini):
            if not brain or not self._ok(brain):
                continue
            try:
                heard, reply = brain.hear(self.history, wav_bytes)
            except Exception as error:
                print(f"!! {brain.name} couldn't hear that recording: {error}")
                self._failed(brain)
                continue
            reply = clean(reply)
            self._remember(heard, reply)
            return heard, reply
        return None

    def write(self, prompt):
        """Longer writing for documents and slides (Gemini first: it writes best)."""
        if not self.connected:
            self.connect()
        order = sorted(self.ready, key=lambda b: b is not self.gemini)
        last = None
        for brain in order:
            if not self._ok(brain):
                continue
            try:
                return brain.write(prompt)
            except Exception as error:
                print(f"!! {brain.name} couldn't write that: {error}")
                last = error
        raise last or RuntimeError("no AI brain is on")

    def think(self, said):
        """Ask the AI. Returns its answer, 'DO: <command>' for an action, or None."""
        if not self.connected:
            self.connect()
        for brain in self.ready:
            if not self._ok(brain):
                continue
            try:
                reply = clean(brain.chat(self.history, said))
            except Exception as error:
                print(f"!! {brain.name} had a problem: {error}")
                if brain is not self.ollama:
                    self._failed(brain)
                continue
            if reply:
                self._remember(said, reply)
                return reply
        return None
