"""Render an offline, chronological PDF for one person."""

import io
from itertools import groupby
import os
from pathlib import Path
import re
from threading import Lock
import unicodedata

from journal_feelings import DEFAULT_FEELING_RANGES, feeling_label


class ChineseFontUnavailable(RuntimeError):
    """A Chinese TrueType font is required to make a portable PDF."""


_RENDER_LOCK = Lock()
_CHAR_RUNS = re.compile(r"[\w]+|[ \t]+|[^\n]", re.ASCII)
_NO_LINE_START = frozenset("，。！？；：、）》」』】〕”’")
_PAGE = (595.28, 841.89)
_INK = "#263d34"
_PINE = "#3f6655"
_MUTED = "#566960"
_LINE = "#dce3d8"
_PAPER = "#fffcf5"
_GOLD = "#b77b37"
_SOFT_GOLD = "#f8ebc8"


class _Type:
    """Select embedded fonts and use the same widths for wrapping and drawing."""

    def __init__(self):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont, TTFError

        class UnicodeTTFont(TTFont):
            def addObjects(self, doc):
                # ReportLab 4 writes supplementary characters as scalar hex in
                # ToUnicode, which requires UTF-16BE for emoji and rare names.
                state = self.state.get(doc)
                subsets = [
                    self.getSubsetInternalName(i, doc)[1:]
                    for i, subset in enumerate(state.subsets)
                    if any(code > 0xFFFF for code in subset)
                ] if state else []
                super().addObjects(doc)
                for name in subsets:
                    font = doc.idToObject[name]
                    cmap = doc.idToObject[font.ToUnicode.name]
                    cmap.content = re.sub(
                        r"(?m)^(<[0-9A-F]{2}> )<([0-9A-F]{5,6})>$",
                        lambda m: m[1] + "<" + chr(int(m[2], 16)).encode("utf-16-be").hex().upper() + ">",
                        cmap.content,
                    )

        windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        custom_path = os.environ.get("HAPPINESS_PDF_FONT")
        body_candidates = [
            windows / "msyh.ttc",
            windows / "NotoSansSC-VF.ttf",
            windows / "simhei.ttf",
            Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
            Path("/System/Library/Fonts/PingFang.ttc"),
            Path("/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansSC-VF.ttf"),
            Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        ]
        if custom_path:
            body_candidates.insert(0, Path(custom_path).expanduser())
        font_paths = {
            "JournalBody": body_candidates,
            "JournalHeading": [windows / "simfang.ttf"],
            "JournalSymbols": [windows / "seguiemj.ttf", windows / "seguisym.ttf"],
            "JournalExtensionB": [windows / "simsunb.ttf"],
            "JournalExtensionG": [windows / "SimsunExtG.ttf"],
        }
        self.faces = {}
        for name, candidates in font_paths.items():
            if name in pdfmetrics.getRegisteredFontNames():
                self.faces[name] = pdfmetrics.getFont(name).face.charWidths
                continue
            for path in candidates:
                if not path.is_file():
                    continue
                try:
                    font = UnicodeTTFont(name, str(path), subfontIndex=0)
                except (TTFError, OSError):
                    continue
                if name == "JournalBody" and not all(ord(char) in font.face.charWidths for char in "幸福日记"):
                    continue
                pdfmetrics.registerFont(font)
                self.faces[name] = font.face.charWidths
                break
        if "JournalBody" not in self.faces:
            raise ChineseFontUnavailable("请安装 Noto Sans SC TrueType 字体，或设置 HAPPINESS_PDF_FONT 指向该字体。")
        self.body = "JournalBody"
        self.heading = "JournalHeading" if "JournalHeading" in self.faces else self.body
        self._default_widths = {name: pdfmetrics.getFont(name).face.defaultWidth for name in self.faces}
        self._font_cache = {}

    def _font_for(self, char, preferred):
        key = (char, preferred)
        if key not in self._font_cache:
            for name in (preferred, self.body, "JournalExtensionB", "JournalExtensionG", "JournalSymbols"):
                if ord(char) in self.faces.get(name, {}):
                    self._font_cache[key] = name
                    break
            else:
                self._font_cache[key] = preferred
        return self._font_cache[key]

    def width(self, text, size, preferred):
        total = 0
        for char in text:
            font = self._font_for(char, preferred)
            total += self.faces[font].get(ord(char), self._default_widths[font])
        return total * size / 1000

    def draw(self, canvas, x, y, text, size, preferred, color=_INK):
        line = canvas.beginText(x, y)
        line.setFillColor(color)
        for font, chars in groupby(text, lambda char: self._font_for(char, preferred)):
            line.setFont(font, size)
            line.textOut("".join(chars))
        canvas.drawText(line)

    def lines(self, text, max_width, size, preferred):
        cleaned = "".join(char for char in str(text).replace("\r\n", "\n").replace("\r", "\n")
                          if char in "\t\n" or unicodedata.category(char) != "Cc")
        for paragraph in cleaned.expandtabs(4).split("\n"):
            line, used = "", 0
            for token in _CHAR_RUNS.findall(paragraph):
                token_width = self.width(token, size, preferred)
                if line and used + token_width > max_width:
                    # Leave a previous character with Chinese closing punctuation.
                    if token in _NO_LINE_START and len(line) > 1:
                        carry = line[-1]
                        yield line[:-1].rstrip()
                        line, used = carry, self.width(carry, size, preferred)
                    else:
                        yield line.rstrip()
                        line, used = "", 0
                    if token.isspace():
                        continue
                if token_width > max_width:
                    for char in token:
                        char_width = self.width(char, size, preferred)
                        if line and used + char_width > max_width:
                            yield line.rstrip()
                            line, used = "", 0
                        line += char
                        used += char_width
                else:
                    line += token
                    used += token_width
            yield line.rstrip()


def _sunrise(canvas, x, y):
    """Small vector sunrise printed in the corner of the first page."""
    canvas.setFillColor(_SOFT_GOLD)
    canvas.circle(x, y + 5, 37, fill=1, stroke=0)
    canvas.setFillColor("#e2b574")
    canvas.circle(x, y + 5, 22, fill=1, stroke=0)
    canvas.setFillColor("#9cb1a0")
    hill = canvas.beginPath()
    hill.moveTo(x - 37, y + 1)
    hill.curveTo(x - 11, y + 10, x + 14, y - 13, x + 37, y - 2)
    hill.curveTo(x + 35, y - 20, x + 23, y - 32, x, y - 32)
    hill.curveTo(x - 22, y - 32, x - 36, y - 18, x - 37, y + 1)
    canvas.drawPath(hill, stroke=0, fill=1)
    canvas.setStrokeColor(_GOLD)
    canvas.setLineWidth(1.05)
    canvas.setLineCap(1)
    for dx, dy, tx, ty in [(-30, 28, -34, 32), (-15, 37, -17, 42), (0, 41, 0, 47),
                            (15, 37, 17, 42), (30, 28, 34, 32)]:
        canvas.line(x + dx, y + dy, x + tx, y + ty)


class _Diary:
    left, axis, content, right, bottom = 49, 126, 150, _PAGE[0] - 49, 70

    def __init__(self, canvas, fonts, name, date_range, count, feeling_ranges):
        self.canvas = canvas
        self.fonts = fonts
        self.name = name
        self.date_range = date_range
        self.count = count
        self.feeling_ranges = feeling_ranges
        self.page = 0
        self.y = 0
        self.axis_end = None

    def text(self, x, y, value, size, *, heading=False, color=_INK):
        font = self.fonts.heading if heading else self.fonts.body
        self.fonts.draw(self.canvas, x, y, str(value), size, font, color)

    def rule(self, x, y, end_x, end_y, color=_LINE, width=0.8):
        self.canvas.setStrokeColor(color)
        self.canvas.setLineWidth(width)
        self.canvas.line(x, y, end_x, end_y)

    def new_page(self):
        if self.page:
            self.end_page()
        self.page += 1
        canvas = self.canvas
        canvas.setFillColor(_PAPER)
        canvas.rect(0, 0, *_PAGE, fill=1, stroke=0)
        if self.page == 1:
            canvas.setFillColor("#eaf0e6")
            canvas.roundRect(self.left, 641, self.right - self.left, 145, 12, fill=1, stroke=0)
            _sunrise(canvas, self.right - 59, 707)
            self.text(self.left + 23, 711, "幸福日记", 37, heading=True)
            available = self.right - self.left - 139
            names = list(self.fonts.lines(self.name, available, 19, self.fonts.heading))
            if len(names) > 2:
                names[1] = names[1][:-1] + "…"
            for i, name in enumerate(names[:2]):
                self.text(self.left + 25, 678 - i * 24, name, 19, heading=True, color=_PINE)
            self.text(self.left, 611, self.date_range, 10, color=_MUTED)
            overview = f"{self.count} 个时刻"
            width = self.fonts.width(overview, 10, self.fonts.body)
            self.text(self.right - width, 611, overview, 10, color=_MUTED)
            self.rule(self.left, 594, self.right, 594)
            self.y = 564
        else:
            self.text(self.left, 788, "幸福日记", 16, heading=True, color=_PINE)
            self.rule(self.left, 771, self.right, 771)
            self.y = 740
        self.axis_end = None

    def end_page(self):
        self.rule(self.left, 55, self.right, 55)
        self.text(self.left, 36, "幸福日记", 8.5, color=_MUTED)
        page_number = f"{self.page:02d}"
        self.text(self.right - self.fonts.width(page_number, 9, self.fonts.body), 36,
                  page_number, 9, color=_MUTED)
        self.canvas.showPage()

    def dot(self, y):
        if self.axis_end is not None:
            self.rule(self.axis, self.axis_end - 4, self.axis, y + 4)
        self.axis_end = y
        self.canvas.setFillColor(_GOLD)
        self.canvas.circle(self.axis, y, 3.6, fill=1, stroke=0)

    def continuation(self, date):
        self.new_page()
        self.dot(self.y + 3)
        self.text(self.left, self.y, date, 10, color=_MUTED)
        self.text(self.content, self.y, "续记", 10, color=_PINE)
        self.y -= 25

    def write_lines(self, lines, *, date, size, leading, heading=False, color=_INK):
        for line in lines:
            if self.y < self.bottom:
                self.continuation(date)
            if line:
                self.text(self.content, self.y, line, size, heading=heading, color=color)
            self.y -= leading

    def event(self, entry):
        date = entry["date"]
        if self.y < self.bottom + 78:
            self.new_page()
        contribution = entry.get("contribution") or {}
        self.dot(self.y + 4)
        self.text(self.left, self.y + 1, date, 10, color=_PINE)
        width = self.right - self.content
        self.write_lines(self.fonts.lines(entry["display_title"], width, 20, self.fonts.heading),
                         date=date, size=20, leading=24, heading=True)
        feeling = feeling_label(contribution.get("score"), self.feeling_ranges)
        if feeling:
            self.write_lines(self.fonts.lines(f"本次幸福感 · {feeling}", width, 10, self.fonts.body),
                             date=date, size=10, leading=20, color=_PINE)
        body = entry.get("description") or ""
        if body:
            self.y -= 3
            self.write_lines(self.fonts.lines(body, width, 11, self.fonts.body),
                             date=date, size=11, leading=18)
        note = contribution.get("note") or ""
        if note:
            self.y -= 7
            if self.y < self.bottom + 36:
                self.continuation(date)
            self.write_lines(["与这个人有关的感受"], date=date, size=10, leading=21, color=_PINE)
            self.write_lines(self.fonts.lines(note, width, 11, self.fonts.body),
                             date=date, size=11, leading=18)
        if self.y >= self.bottom:
            self.rule(self.content, self.y + 1, self.right, self.y + 1)
        self.y -= 23


def render_person_diary(person_name, entries, *, feeling_ranges=DEFAULT_FEELING_RANGES):
    """Return a complete PDF timeline with the oldest moments first."""
    from reportlab.pdfgen.canvas import Canvas

    ordered = sorted(entries, key=lambda item: (item["date"], item.get("id", 0)))
    span = "记录日期  " + ordered[0]["date"] if ordered else "一起经历的时刻"
    if ordered and ordered[-1]["date"] != ordered[0]["date"]:
        span += " 至 " + ordered[-1]["date"]
    output = io.BytesIO()
    # ReportLab's embedded TrueType registrations are shared within the process.
    with _RENDER_LOCK:
        fonts = _Type()
        canvas = Canvas(output, pagesize=_PAGE, pageCompression=1)
        canvas.setTitle(f"{person_name} · 幸福日记")
        canvas.setSubject("幸福日记")
        diary = _Diary(canvas, fonts, person_name, span, len(ordered), feeling_ranges)
        diary.new_page()
        if not ordered:
            diary.text(diary.left, diary.y, "还没有共同记录的时刻。", 14, color=_MUTED)
        for entry in ordered:
            diary.event(entry)
        diary.end_page()
        canvas.save()
    output.seek(0)
    return output
