# Kimo

**Your own voice assistant, like Jarvis, but real.** Say **"Hey Kimo"** and a
Jarvis-style HUD drops from the top of your screen, he listens, thinks, and
answers out loud.

Made by **Yasin**.

## What Kimo can do

- **Answer anything** with AI (Groq for quick answers, Gemini for writing): "Hey Kimo, why is the sky blue?"
- **Keep chatting:** after he answers, just keep talking. No need to say "Hey Kimo" again.
- **Control your computer:** open apps and websites, search Google or YouTube,
  play / pause music, change the volume, take screenshots, lock your Mac.
- **Send messages:** "Hey Kimo, text Mom that I'll be late". He writes it, a card pops up
  (like Siri) where you pick Mail, Gmail, Messages or WhatsApp, and **nothing sends until you press Send**.
- **Documents and presentations with pictures:** "Hey Kimo, make a presentation about volcanoes with 6 slides".
  He writes it, adds real photos (from Wikimedia Commons, with credit) or AI pictures
  ("...with AI pictures"), and opens a real Word / PowerPoint file (saved in Documents/Kimo).
- **AI pictures:** "Hey Kimo, draw a dragon riding a skateboard".
- **Ideas:** "Hey Kimo, give me ideas for my science project".
- **Useful stuff:** time, date, weather, battery, timers, maths, jokes.
- **Your name:** tell him your name in Settings and he'll say "Yeah Yasin?" instead of "bro".
- **8 voices:** British and American, boys and girls.
- **Two looks on Mac:** grows out of the notch on Macs that have one, and a floating island
  on Macs that don't. (A Windows look is ready too, for the Windows version.)

## Install (Mac)

You need [Python 3](https://www.python.org/downloads/) and [Homebrew](https://brew.sh).

```bash
git clone https://github.com/Yassin-Mohammed6/Kimo.git
cd Kimo
brew install portaudio flac
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 make_app.py
open Kimo.app
```

The first time, allow the microphone, then type your name in Settings.
Kimo lives in your menu bar (the little arc-reactor icon).

Windows version: coming soon.

## About Kimo's AI brain (please read)

Out of the box, Kimo uses **Kimo Cloud**, a free shared brain, so he works
straight away with no setup. Quick chat goes to **Groq** (super fast), and
documents and presentations go to **Gemini** (best at writing).

Because everyone shares it, it can get **busy or slow** when lots of people use
it at once. If that happens (or you just want Kimo to be faster and more
reliable), get your **own free Gemini API key** from Google. It takes a minute:

1. Go to <https://aistudio.google.com/apikey> and sign in with Google.
2. Click **Create API key** and copy it.
3. Open Kimo's **Settings** (menu bar icon) and paste it in the **Gemini API key** box.

Your key is saved only on your computer, and is only ever sent to Google.
**Never share your key or put it on GitHub.**

Prefer offline? Install [Ollama](https://ollama.com), run `ollama pull qwen2.5`,
and choose **Ollama only** in Settings.

## Files

| File | What it is |
| --- | --- |
| `kimo.py` | The brain: works out what you asked and does it |
| `voice.py` | His mouth (edge-tts) and ears (faster-whisper) |
| `brain.py` | His AI brain: Groq, Gemini or Ollama |
| `hud.py` | The Jarvis-style Dynamic Island |
| `settings_window.py` | Settings and the menu bar icon |
| `messaging.py`, `message_card.py` | Writing and sending messages (you press Send) |
| `documents.py` | Writing documents and presentations |
| `images.py` | Real photos (Wikimedia Commons) and AI pictures |
| `make_app.py` | Builds `Kimo.app` |
| `cloud/` | Kimo Cloud, the relay on Cloudflare that keeps the shared key secret |

## Try it without talking

```bash
python3 kimo.py --demo                   # see the HUD
python3 kimo.py --demo --style windows   # see the other looks
```
