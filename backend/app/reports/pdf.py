import io
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle

FONTS = Path(__file__).parent / "fonts"
BLUE, INK, MUTED, LINE = HexColor("#2700EE"), HexColor("#14122B"), HexColor("#5E5B78"), HexColor("#D9D7E8")
CONF = {"low": "низька", "medium": "середня", "high": "висока"}
MAX_ROWS = 400


def _fonts() -> None:
    if "LBR" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("LBR", FONTS / "DejaVuSans.ttf"))
        pdfmetrics.registerFont(TTFont("LBR-Bold", FONTS / "DejaVuSans-Bold.ttf"))
        pdfmetrics.registerFont(TTFont("LBR-Mono", FONTS / "DejaVuSansMono.ttf"))


def render(content: dict, sha256: str) -> bytes:
    _fonts()
    st = lambda name, **k: ParagraphStyle(name, fontName=k.pop("font", "LBR"), textColor=k.pop("color", INK), **k)  # noqa: E731
    body, cell = st("b", fontSize=9, leading=13), st("c", fontSize=7, leading=9.5, wordWrap="CJK")
    mono = st("m", font="LBR-Mono", fontSize=6.3, leading=8.6, wordWrap="CJK")
    small = st("s", fontSize=7.5, leading=10.5, color=MUTED)
    h1 = st("h1", font="LBR-Bold", fontSize=17, leading=22, spaceAfter=4, wordWrap="CJK")
    h2 = st("h2", font="LBR-Bold", fontSize=11, leading=15, spaceBefore=12, spaceAfter=5)
    buf = io.BytesIO()
    width = A4[0] - 36 * mm

    def frame(c, doc):
        c.saveState()
        c.setFillColor(BLUE)
        c.rect(0, A4[1] - 13 * mm, A4[0], 13 * mm, stroke=0, fill=1)
        c.setFillColor(white)
        c.setFont("LBR-Bold", 9)
        c.drawString(18 * mm, A4[1] - 8.4 * mm, "LOST BITCOIN RESEARCH")
        c.setFillColor(MUTED)
        c.setFont("LBR", 6.5)
        c.drawString(18 * mm, 9 * mm, f"SHA-256 вмісту: {sha256}")
        c.drawRightString(A4[0] - 18 * mm, 9 * mm, f"стор. {doc.page}")
        c.restoreState()

    doc = BaseDocTemplate(buf, pagesize=A4, title=content["title"], author=content["author"], topMargin=22 * mm, bottomMargin=17 * mm, leftMargin=18 * mm, rightMargin=18 * mm)
    doc.addPageTemplates(PageTemplate(frames=[Frame(18 * mm, 17 * mm, width, A4[1] - 39 * mm, 0, 0, 0, 0)], onPage=frame))

    def p(text, style):
        return Paragraph(escape(str(text)), style)

    def auto(text):
        t = str(text)
        return p(t, mono if len(t) > 24 and " " not in t else cell)

    flow = [p(content["title"], h1), p(f"Склав(ла): {content['author']}. Створено: {content['generated_at'][:16].replace('T', ' ')} UTC", small)]
    for s in content["sections"]:
        head = p(s["title"], h2)
        if s["type"] == "kv":
            t = Table([[p(k, small), auto(v)] for k, v in s["rows"]], colWidths=[width * 0.3, width * 0.7])
            t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
            flow += [head, t]
        elif s["type"] == "table":
            if not s["rows"]:
                flow += [head, p("Записів немає.", small)]
                continue
            n = len(s["columns"])
            weight = [max(6, min(36, max(len(str(r[i])) for r in [s["columns"], *s["rows"][:50]]))) for i in range(n)]
            white_cell = st("w", font="LBR-Bold", fontSize=7, leading=9.5, color=white)
            rows = [[p(c, white_cell) for c in s["columns"]], *([auto(c) for c in r] for r in s["rows"][:MAX_ROWS])]
            t = Table(rows, colWidths=[width * w / sum(weight) for w in weight], repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BLUE), ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
            flow += [head, t]
            if len(s["rows"]) > MAX_ROWS:
                flow.append(p(f"У PDF показано {MAX_ROWS} рядків із {len(s['rows'])}. Повний перелік містять CSV та JSON.", small))
            if s.get("note"):
                flow.append(p(s["note"], small))
        elif s["type"] in ("facts", "assumptions"):
            items = []
            for i in s["items"]:
                items.append(p("•  " + i["text"], body))
                if i.get("ref"):
                    items.append(p(i["ref"], mono))
                if "confidence" in i:
                    items.append(p(f"Упевненість: {CONF[i['confidence']]}. Підстава: {i['basis']}", small))
                items.append(Spacer(1, 3))
            flow.append(KeepTogether([head, *(items[:4] or [p("Немає.", small)])]))
            flow += items[4:]
        else:
            flow += [head, p(s["text"], body)]
    doc.build(flow)
    return buf.getvalue()
