"""Pictures for Kimo.

  ai_picture("a dragon on a skateboard")  - makes a brand new picture with AI
                                            (free, on Kimo Cloud / Cloudflare)
  web_photo("volcano")                     - finds a real photo on Wikimedia Commons,
                                            free to use, with credit to who took it
"""

import base64
import io
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USER_AGENT = "Kimo/1.0 (voice assistant by Yasin; https://github.com)"


def ai_picture(prompt, cloud_url, timeout=40):
    """Returns JPEG bytes, or None if it didn't work."""
    if not cloud_url:
        return None
    try:
        request = Request(cloud_url.rstrip("/") + "/image",
                          data=json.dumps({"prompt": prompt}).encode(),
                          headers={"Content-Type": "application/json", "x-kimo": "1",
                                   "User-Agent": "Kimo/1.0 (voice assistant)"})
        with urlopen(request, timeout=timeout) as response:
            image = json.loads(response.read().decode()).get("image")
        return base64.b64decode(image) if image else None
    except Exception as error:
        print(f"   (AI picture failed: {error})")
        return None


def web_photo(query, timeout=15):
    """Find a real photo. Returns (JPEG bytes, credit line) or None."""
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 8,
        "prop": "imageinfo", "iiprop": "url|mime|extmetadata", "iiurlwidth": 1280,
    }
    try:
        request = Request("https://commons.wikimedia.org/w/api.php?" + urlencode(params),
                          headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=timeout) as response:
            pages = json.loads(response.read().decode()).get("query", {}).get("pages", {})
        for page in sorted(pages.values(), key=lambda p: p.get("index", 99)):
            info = (page.get("imageinfo") or [{}])[0]
            if info.get("mime") not in ("image/jpeg", "image/png") or not info.get("thumburl"):
                continue
            meta = info.get("extmetadata", {})
            artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", ""))
            artist = re.sub(r"\(?https?://\S*\)?", "", artist).strip(" ,()")
            licence = meta.get("LicenseShortName", {}).get("value", "")
            credit = "Photo: " + ", ".join(x for x in (artist[:60], licence, "Wikimedia Commons") if x)
            with urlopen(Request(info["thumburl"], headers={"User-Agent": USER_AGENT}),
                         timeout=timeout) as picture:
                return picture.read(), credit
    except Exception as error:
        print(f"   (photo search failed: {error})")
    return None


def get_picture(description, mode, cloud_url):
    """mode 'photo': real photo first, AI if none. mode 'ai': the other way round.
    Returns (bytes, credit) or None."""
    def ai():
        data = ai_picture(description, cloud_url)
        return (data, "AI picture") if data else None

    def photo():
        return web_photo(description)

    for attempt in ((ai, photo) if mode == "ai" else (photo, ai)):
        found = attempt()
        if found:
            return found
    return None


def fit(data, width, height):
    """Crop a picture to exactly fit a box of this shape (no squashing). Returns PNG/JPEG bytes."""
    from PIL import Image
    image = Image.open(io.BytesIO(data)).convert("RGB")
    target = width / height
    w, h = image.size
    if w / h > target:  # too wide: trim the sides
        new_w = int(h * target)
        image = image.crop(((w - new_w) // 2, 0, (w - new_w) // 2 + new_w, h))
    else:  # too tall: trim top and bottom
        new_h = int(w / target)
        image = image.crop((0, (h - new_h) // 2, w, (h - new_h) // 2 + new_h))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()


def save_picture(data, name, folder):
    os.makedirs(folder, exist_ok=True)
    safe = re.sub(r"[^\w\s-]", "", name).strip()[:50] or "Kimo picture"
    path = os.path.join(folder, f"{safe}.jpg")
    number = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{safe} {number}.jpg")
        number += 1
    with open(path, "wb") as f:
        f.write(data)
    return path
