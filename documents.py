"""Kimo writes documents and presentations for you.

"Hey Kimo, make a presentation about volcanoes with 6 slides"
"Hey Kimo, write a document about the water cycle"

The AI plans and writes it, then Kimo builds a real Word document (.docx)
or PowerPoint (.pptx), saves it in Documents/Kimo and opens it. They open
in Pages / Keynote too, so you can change anything you like.
"""

import datetime
import io
import json
from concurrent.futures import ThreadPoolExecutor
import os
import re
import subprocess
import platform

FOLDER = os.path.expanduser("~/Documents/Kimo")

DOC_PROMPT = """Write a {kind} for a student about: {topic}
Make it clear, accurate, well organised and in simple English. Use your own words.
Reply with ONLY this JSON:
{{"title": "...", "picture": "<a few words: what a good photo for the top of it shows>",
  "sections": [{{"heading": "...", "paragraphs": ["...", "..."]}}]}}
Use 3 to 6 sections, each with 1 to 3 paragraphs."""

SLIDES_PROMPT = """Make a presentation for a student about: {topic}
Use {count} content slides. Keep bullets short (under 12 words), 3 to 5 per slide.
For every slide, also say in a few words what a good picture for it would show.
Reply with ONLY this JSON:
{{"title": "...", "subtitle": "...", "cover_picture": "...",
  "slides": [{{"title": "...", "bullets": ["...", "..."], "picture": "..."}}]}}"""


def _safe_name(title):
    name = re.sub(r"[^\w\s-]", "", title).strip() or "Kimo"
    return name[:60]


def _save_path(title, extension):
    os.makedirs(FOLDER, exist_ok=True)
    path = os.path.join(FOLDER, f"{_safe_name(title)}.{extension}")
    if os.path.exists(path):  # don't overwrite an older one
        stamp = datetime.datetime.now().strftime("%H-%M-%S")
        path = os.path.join(FOLDER, f"{_safe_name(title)} {stamp}.{extension}")
    return path


def _open(path):
    if platform.system() == "Darwin":
        subprocess.run(["open", path])
    elif platform.system() == "Windows":
        os.startfile(path)  # noqa (Windows only)


def _parse(text):
    text = re.sub(r"^```(json)?|```$", "", text.strip()).strip()
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])


def slide_count(text, default=6):
    found = re.search(r"(\d+)\s*slides?", text)
    return max(2, min(15, int(found.group(1)))) if found else default


def _fetch_pictures(descriptions, pictures):
    """Get all the pictures at once (in parallel), so it's quick. None where one failed."""
    if not pictures:
        return [None] * len(descriptions)
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(lambda d: pictures(d) if d else None, descriptions))


def make_document(topic, ai, kind="document", pictures=None):
    """Ask the AI to write it, build the .docx, open it. Returns the file path.
    pictures: a function 'description -> (image bytes, credit)' or None for no pictures."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    plan = _parse(ai.write(DOC_PROMPT.format(kind=kind, topic=topic)))
    doc = Document()
    styles = doc.styles
    styles["Normal"].font.name = "Calibri"
    styles["Normal"].font.size = Pt(12)
    heading = doc.add_heading(plan.get("title", topic.title()), level=0)
    for run in heading.runs:
        run.font.color.rgb = RGBColor(0x0B, 0x3D, 0x5C)
    picture = _fetch_pictures([plan.get("picture") or topic], pictures)[0]
    if picture:
        from images import fit
        doc.add_picture(io.BytesIO(fit(picture[0], 16, 9)), width=Inches(6.3))
        credit = doc.add_paragraph(picture[1])
        credit.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for run in credit.runs:
            run.font.size, run.font.italic = Pt(8), True
            run.font.color.rgb = RGBColor(0x78, 0x78, 0x78)
    for section in plan.get("sections", []):
        doc.add_heading(section.get("heading", ""), level=1)
        for paragraph in section.get("paragraphs", []):
            doc.add_paragraph(paragraph)
    path = _save_path(plan.get("title", topic), "docx")
    doc.save(path)
    _open(path)
    return path, plan.get("title", topic)


def make_presentation(topic, ai, count=6, pictures=None):
    """Ask the AI to plan the slides, build a Jarvis-blue .pptx, open it. Returns the file path.
    pictures: a function 'description -> (image bytes, credit)' or None for no pictures."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    plan = _parse(ai.write(SLIDES_PROMPT.format(topic=topic, count=count)))
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    navy, cyan, ice = RGBColor(0x05, 0x0B, 0x12), RGBColor(0x40, 0xE0, 0xFF), RGBColor(0xD6, 0xF8, 0xFF)

    def dark(slide):
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = navy

    def text_box(slide, left, top, width, height, text, size, colour, bold=False):
        box = slide.shapes.add_textbox(left, top, width, height)
        frame = box.text_frame
        frame.word_wrap = True
        frame.text = text
        for paragraph in frame.paragraphs:
            for run in paragraph.runs:
                run.font.size, run.font.bold, run.font.color.rgb = Pt(size), bold, colour
        return frame

    from images import fit
    grey = RGBColor(0x78, 0xAA, 0xBE)

    def add_picture(slide, picture, left, top, width, height):
        data = fit(picture[0], width, height)
        slide.shapes.add_picture(io.BytesIO(data), Inches(left), Inches(top), Inches(width), Inches(height))
        text_box(slide, Inches(left), Inches(top + height + 0.05), Inches(width), Inches(0.3),
                 picture[1], 9, grey)

    slides = plan.get("slides", [])
    found = _fetch_pictures([plan.get("cover_picture") or topic] + [s.get("picture") for s in slides],
                            pictures)
    cover_picture, slide_pictures = found[0], found[1:]

    blank = deck.slide_layouts[6]
    cover = deck.slides.add_slide(blank)
    dark(cover)
    text_width = 6.2 if cover_picture else 11.5
    if cover_picture:
        add_picture(cover, cover_picture, 7.1, 0.0, 6.233, 7.2)
    text_box(cover, Inches(0.9), Inches(2.4), Inches(text_width), Inches(1.6), plan.get("title", topic), 48, ice, True)
    text_box(cover, Inches(0.9), Inches(4.3), Inches(text_width), Inches(1), plan.get("subtitle", ""), 22, cyan)

    for item, picture in zip(slides, slide_pictures):
        slide = deck.slides.add_slide(blank)
        dark(slide)
        text_width = 6.4 if picture else 11.5
        text_box(slide, Inches(0.9), Inches(0.6), Inches(11.5), Inches(1.1), item.get("title", ""), 36, cyan, True)
        if picture:
            add_picture(slide, picture, 7.7, 1.7, 4.9, 4.9)
        frame = text_box(slide, Inches(0.9), Inches(1.9), Inches(text_width), Inches(5), "", 24, ice)
        for number, bullet in enumerate(item.get("bullets", [])):
            paragraph = frame.paragraphs[0] if number == 0 else frame.add_paragraph()
            paragraph.space_after = Pt(14)
            run = paragraph.add_run()
            run.text = "•  " + bullet
            run.font.size, run.font.color.rgb = Pt(24), ice

    path = _save_path(plan.get("title", topic), "pptx")
    deck.save(path)
    _open(path)
    return path, plan.get("title", topic)
