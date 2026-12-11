"""주황 학회 발표 양식 (2026 전기학회 15분 발표본과 같은 서식) – python-pptx 도우미.

서식 요약 (13.33 × 7.5 in, 맑은 고딕)
- 표지: 왼쪽 6.2 in 주황 판(FA8619) + 오른쪽 사진, 흰 글자
- 본문: 왼쪽 위 주황 탭(장 번호) · 회색 머리말(13 pt) · 문장형 제목(24–26 pt, 3B3B3B)
- 회색 카드(F2F2F2, 강조 카드 FDE5CF) · 아래쪽 주황 핵심 띠(흰 굵은 글자)
- 바닥: 회색 선 · 발표 제목(9 pt) · 'n / N'
- 표: 주황 머리행(흰 굵은 글자) · 흰/F2F2F2 줄무늬 · 9.5–10.5 pt
- 끝: 전면 주황 '감사합니다'
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

OR, OR_L, INK, BODY, MUTED, LINE, CARD, WHITE = (
    "FA8619", "FDE5CF", "3B3B3B", "595959", "7F7F7F", "D9D9D9", "F2F2F2", "FFFFFF")
FONT = "Malgun Gothic"
L, R = 1.38, 12.5                      # 본문 왼쪽·오른쪽 끝 (in)
W = R - L


def rgb(h):
    return RGBColor.from_string(h)


class Deck:
    def __init__(self, footer: str):
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(13.333), Inches(7.5)
        self.blank = self.prs.slide_layouts[6]
        self.footer = footer
        self.pages = []                # (textbox, slide index) – 끝에서 'n / N' 채움

    def slide(self):
        return self.prs.slides.add_slide(self.blank)

    def save(self, out):
        n = len(self.prs.slides)
        for t, i in self.pages:
            _set_runs(t.text_frame.paragraphs[0], [(f"{i} / {n}", {})], 9, False, MUTED)
        self.prs.save(out)


# ── 기본 도형 ──
def _set_runs(p, runs, size, bold, color, font=FONT):
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    for text, o in runs:
        r = p.add_run()
        r.text = text
        f = r.font
        f.size = Pt(o.get("size", size))
        f.bold = o.get("bold", bold)
        f.color.rgb = rgb(o.get("color", color))
        f.name = font
        rPr = r._r.get_or_add_rPr()
        for tag in ("a:ea", "a:cs"):
            el = rPr.find(qn(tag))
            if el is None:
                el = rPr.makeelement(qn(tag), {})
                rPr.append(el)
            el.set("typeface", font)


def tb(s, x, y, w, h, paras, size=10.5, bold=False, color=INK, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
       lnspc=1.28, gap=0, name=None):
    """글상자. paras: 문자열 또는 [(글, {size,bold,color})] 의 목록."""
    t = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        t.name = name
    tf = t.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = lnspc
        if gap and i:
            p.space_before = Pt(gap)
        runs = [(para, {})] if isinstance(para, str) else para
        _set_runs(p, runs, size, bold, color)
    return t


def rect(s, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE, line=None, name=None):
    b = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        b.name = name
    b.shadow.inherit = False
    if fill:
        b.fill.solid()
        b.fill.fore_color.rgb = rgb(fill)
    else:
        b.fill.background()
    if line:
        b.line.color.rgb = rgb(line)
        b.line.width = Pt(0.75)
    else:
        b.line.fill.background()
    return b


def hline(s, x, y, w, color=LINE, width=0.75):
    c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x + w), Inches(y))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(width)
    return c


def vline(s, x, y, h, color=WHITE, width=1.0):
    c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x), Inches(y + h))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(width)
    return c


def fit_image(path: Path, w, h, tmp: Path, width_px=1800, crop=False):
    """그림을 상자 비율에 맞춰 JPEG 로 줄임. crop=True 면 상자를 꽉 채우게 가운데를 잘라냄."""
    im = Image.open(path).convert("RGB")
    if crop:
        r = w / h
        if im.width / im.height > r:
            nw = int(im.height * r)
            im = im.crop(((im.width - nw) // 2, 0, (im.width - nw) // 2 + nw, im.height))
        else:
            nh = int(im.width / r)
            im = im.crop((0, (im.height - nh) // 2, im.width, (im.height - nh) // 2 + nh))
    if im.width > width_px:
        im = im.resize((width_px, round(im.height * width_px / im.width)), Image.LANCZOS)
    out = tmp / (path.stem + ("_c" if crop else "") + ".jpg")
    im.save(out, "JPEG", quality=88)
    return out, im.width / im.height


def picture(s, path: Path, x, y, w, h, tmp: Path, crop=False, width_px=1800):
    """상자 (x, y, w, h) 안에 비율을 지켜 가운데 맞춤 (crop=True 면 꽉 채움)."""
    f, ar = fit_image(path, w, h, tmp, width_px, crop)
    if crop:
        return s.shapes.add_picture(str(f), Inches(x), Inches(y), Inches(w), Inches(h))
    if w / h > ar:
        pw, ph = h * ar, h
    else:
        pw, ph = w, w / ar
    return s.shapes.add_picture(str(f), Inches(x + (w - pw) / 2), Inches(y + (h - ph) / 2), Inches(pw), Inches(ph))


def notes(s, text):
    s.notes_slide.notes_text_frame.text = text


# ── 양식 요소 ──
def frame(D: Deck, no: str, kicker: str, title: str, tsize=24):
    """본문 장: 주황 탭(번호) · 머리말 · 제목 · 바닥."""
    s = D.slide()
    rect(s, 0.84, 0.0, 0.39, 1.46, OR, shape=MSO_SHAPE.ROUND_2_SAME_RECTANGLE, name="tab")
    if no:
        tb(s, 0.84, 1.08, 0.39, 0.3, [no], size=12, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    tb(s, L, 0.62, 9.0, 0.3, [kicker], size=13, bold=True, color=MUTED)
    tb(s, L, 0.95, 11.1, 0.75, [title], size=tsize, bold=True, color=INK, lnspc=1.0, name="title")
    hline(s, 0.84, 6.82, 11.66)
    tb(s, 0.84, 6.9, 9.0, 0.2, [D.footer], size=9, color=MUTED)
    pg = tb(s, 11.3, 6.9, 1.2, 0.2, [""], size=9, color=MUTED, align=PP_ALIGN.RIGHT)
    D.pages.append((pg, len(D.prs.slides)))
    return s


def bar(s, y, h, text, size=12.5):
    """아래쪽 주황 핵심 띠."""
    rect(s, L, y, W, h, OR)
    tb(s, L + 0.2, y, W - 0.4, h, [text], size=size, bold=True, color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


def label(s, x, y, w, text, size=12, color=INK):
    """작은 소제목 (굵게)."""
    return tb(s, x, y, w, 0.3, [text], size=size, bold=True, color=color)


def card(s, x, y, w, h, head=None, sub=None, lines=(), fill=CARD, note=None, body_size=10.5, head_size=12.5):
    """회색 카드: 주황 제목 · 굵은 부제 · 본문 · (선택) 아래 흰 칸."""
    rect(s, x, y, w, h, fill)
    cy = y + 0.1
    if head:
        tb(s, x + 0.17, cy, w - 0.34, 0.3, [head], size=head_size, bold=True, color=OR)
        cy += 0.34
    if sub:
        tb(s, x + 0.17, cy, w - 0.34, 0.3, [sub], size=11.5, bold=True, color=INK)
        cy += 0.36
    if lines:
        tb(s, x + 0.17, cy, w - 0.34, h - (cy - y) - (0.95 if note else 0.1), list(lines), size=body_size, color=BODY if sub else INK)
    if note:
        rect(s, x + 0.15, y + h - 0.95, w - 0.3, 0.8, WHITE)
        tb(s, x + 0.27, y + h - 0.9, w - 0.54, 0.7, [note], size=9.6, bold=True, color=INK, anchor=MSO_ANCHOR.MIDDLE)


def chevron(s, x, y):
    rect(s, x, y, 0.2, 0.3, OR, shape=MSO_SHAPE.CHEVRON)


def stat(s, x, y, w, h, lab, value, sub, fill=CARD, vcolor=OR, vsize=24):
    rect(s, x, y, w, h, fill)
    tb(s, x + 0.17, y + 0.12, w - 0.34, 0.28, [lab], size=10.5, bold=True, color=MUTED)
    tb(s, x + 0.17, y + 0.4, w - 0.34, 0.55, [value], size=vsize, bold=True, color=vcolor, lnspc=1.0)
    tb(s, x + 0.17, y + h - 0.38, w - 0.34, 0.3, [sub], size=9.5, color=BODY)


def table(s, x, y, w, rows, col_w, row_h=0.36, size=10, aligns=None, highlight=(), bold_first=True):
    """주황 머리행 표. 칸 값은 문자열 또는 [(글, {bold,color})]. highlight: 강조 행 번호(머리행 = 0)."""
    nr, nc = len(rows), len(rows[0])
    gs = s.shapes.add_table(nr, nc, Inches(x), Inches(y), Inches(w), Inches(row_h * nr))
    t = gs.table
    tblPr = t._tbl.tblPr
    for k in ("bandRow", "firstRow"):
        tblPr.set(k, "0")
    sid = tblPr.find(qn("a:tableStyleId"))
    if sid is not None:
        tblPr.remove(sid)
    tot = sum(col_w)
    for j, cw in enumerate(col_w):
        t.columns[j].width = Emu(int(Inches(w) * cw / tot))
    al = aligns or ([PP_ALIGN.LEFT] * nc)
    for i in range(nr):
        t.rows[i].height = Inches(row_h)
        for j in range(nc):
            c = t.cell(i, j)
            c.margin_left = c.margin_right = Inches(0.08)
            c.margin_top = c.margin_bottom = Inches(0.03)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            fill = OR if i == 0 else (OR_L if i in highlight else (WHITE if i % 2 else CARD))
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(fill)
            v = rows[i][j]
            runs = [(v, {})] if isinstance(v, str) else v
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER if i == 0 else al[j]
            c.text_frame.word_wrap = True
            bold = i == 0 or (bold_first and j == 0) or i in highlight
            _set_runs(p, runs, size, bold, WHITE if i == 0 else INK)
    return gs


def title_slide(D: Deck, org_lines, title_lines, points, event_lines, photo: Path, logo: Path, tmp: Path):
    s = D.slide()
    picture(s, photo, 6.2, 0.0, 7.133, 7.5, tmp, crop=True, width_px=2000)
    rect(s, 0.0, 0.0, 6.2, 7.5, OR)
    s.shapes.add_picture(str(logo), Inches(3.94), Inches(0.11), Inches(2.07), Inches(0.54))
    tb(s, 0.84, 0.75, 5.0, 0.75, org_lines, size=11.5, color=WHITE)
    tb(s, 0.84, 2.0, 5.2, 1.9, title_lines, size=30, bold=True, color=WHITE, lnspc=1.15, anchor=MSO_ANCHOR.BOTTOM)
    vline(s, 0.86, 4.15, 1.45)
    tb(s, 1.05, 4.2, 5.0, 1.4, points, size=14, color=WHITE, lnspc=1.35)
    tb(s, 0.84, 6.5, 5.2, 0.46, event_lines, size=11, color=WHITE)
    return s


def contents_slide(D: Deck, kicker, title, chapters):
    """목차: 왼쪽·오른쪽 두 열, 주황 번호 · 굵은 제목 · 회색 설명 · 구분선."""
    s = frame(D, "", kicker, title, tsize=26)
    half = (len(chapters) + 1) // 2
    for k, (no, t, sub) in enumerate(chapters):
        col, row = (0, k) if k < half else (1, k - half)
        x, y = (L, 6.98)[col], 1.85 + 1.18 * row
        tb(s, x, y, 0.9, 0.55, [no], size=24, bold=True, color=OR, lnspc=1.0)
        tb(s, x + 0.85, y, 4.6, 0.36, [t], size=14, bold=True, color=OR if k % 2 else INK)
        tb(s, x + 0.85, y + 0.38, 4.6, 0.6, [sub], size=10, color=BODY)
        hline(s, x, y + 1.05, 5.3)
    return s


def end_slide(D: Deck, title, message, sub, foot):
    s = D.slide()
    rect(s, 0.0, 0.0, 13.333, 7.5, OR)
    tb(s, 0.9, 2.3, 11.5, 1.0, [title], size=40, bold=True, color=WHITE)
    tb(s, 0.9, 3.5, 11.5, 1.8, [[(message, {"size": 17})], [(sub, {"size": 13})]], size=17, color=WHITE, gap=6)
    tb(s, 0.9, 6.4, 11.5, 0.5, [foot], size=10, color=WHITE)
    return s
