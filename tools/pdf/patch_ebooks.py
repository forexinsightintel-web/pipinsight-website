"""Patch the store ebooks (playbooks, SMC books, bonus sheets) in place.

Their original HTML render templates are not in the repo, so this edits the finished
PDFs with PyMuPDF:
  * old-brand lines (Trading Foundry University, PIP:Insight, pip-insight.co.uk, First
    Edition, "of 15") are removed and re-typeset in the same font, size and colour;
  * the playbooks' "Continue your journey" page is rebuilt with the new site links and a
    QR code to the companion film next to the channel QR;
  * one-to-five-line orphan pages are merged onto the previous page (slight scale-down);
  * every URL in the text and every QR code becomes a clickable link;
  * PDF title/author metadata is set.

  python3 tools/pdf/patch_ebooks.py            # patches content/ebooks from tools/pdf originals dir
Reads from ORIG (default /home/claude/tfsite/pdf-originals/ebooks) and writes to content/ebooks.
"""
import glob
import io
import json
import os
import re
import tempfile

import pymupdf as fitz
import segno
from PIL import Image
from pyzbar import pyzbar

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ORIG = os.environ.get("ORIG", "/home/claude/tfsite/pdf-originals/ebooks")
OUT = os.environ.get("OUTDIR", os.path.join(ROOT, "content", "ebooks"))
FONTS = {
    "Inter-Regular": "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
    "Inter-Bold": "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
    "InterTight-Regular": os.path.join(ROOT, "tools", "pdf", "fonts", "InterTight-Regular.ttf"),
    "LiberationSans": "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "LiberationSans-Bold": "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
}
SITE = "https://www.tradingfoundry.co.uk"
CHANNEL = "https://www.youtube.com/@thetradingfoundry"

# companion film for each playbook's last page (by film title in content/films.json)
FILM_FOR = {
    "trend-following-market-structure": "Stop Fighting the Trend: Trend Following Explained",
    "candlestick-price-action": "Candlestick Patterns Explained: The Only 6 You Need (2026)",
    "moving-average-systems": "Why You’re Losing Trades (And How the Pullback Fixes It)",
    "breakout-retest-trading": "Don't Trade the Breakout Until You See This",
    "chart-patterns-decoded": "The Ultimate Guide to Trading: 4 Core Patterns to Get You Started",
    "rsi-divergence-trading": "Why Your RSI Strategy Is Failing",
    "fibonacci-retracement-trading": "Why You’re Losing Trades (And How the Pullback Fixes It)",
    "supply-demand-zones": "Why Support Zones Beat Lines Every Single Time",
    "swing-trading-blueprint": "5-Minute vs Daily Charts: Why Your Win Rate Is Lying To You",
    "day-trading-the-sessions": "Why 90% of Day Traders Fail",
    "scalping-precision": "Scalping Like a Pro: The 4 Ts You Need to Know",
    "news-fundamentals-trading": "News Trading Explained: Why Your Stop Loss Gets Skipped",
    "smart-money-concepts": "Market Structure Explained: BOS vs CHOCH (Smart Money Concepts Ep 1)",
    "risk-management-position-sizing": "Position Sizing Explained: How Much to Risk Per Trade",
}

ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
           "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15}

LINE_RULES = [
    (re.compile(r"^Trading Foundry University — Playbook (\d+) of 15$"), r"The Trading Foundry — Playbook \1"),
    (re.compile(r"^First Edition — 2026$"), "Second Edition — 2026"),
    (re.compile(r"^This is Course (\d+) of the Trading Foundry University,"), r"This is Playbook \1 from The Trading Foundry,"),
    (re.compile(r"^This is Course (\d+) of 15 in the Trading Foundry University,"), r"This is Playbook \1 from The Trading Foundry,"),
    (re.compile(r"^This is the (\w+) course in the Trading Foundry University,"), r"This is the \1 playbook from The Trading Foundry,"),
    (re.compile(r"^This is Course 12 of 15 for a reason\."), "This is a later playbook for a reason."),
    (re.compile(r"^Every term used across Trading Foundry University,"), "Every term used across the Trading Foundry playbooks,"),
    (re.compile(r"is at Trading Foundry University\.$"), "is at tradingfoundry.co.uk/courses."),
    # bonus sheets
    (re.compile(r"^PIP:INSIGHT$"), "THE TRADING FOUNDRY"),
    (re.compile(r"^PIP:Insight — (.+?) · pip-$"), r"The Trading Foundry — \1 · tradingfoundry.co.uk"),
    (re.compile(r"^PIP:Insight — (.+?) · pip-insight\.co\.uk$"), r"The Trading Foundry — \1 · tradingfoundry.co.uk"),
    (re.compile(r"^insight\.co\.uk$"), ""),
    (re.compile(r"^Every term in the book, the school and the analysis —"), "Every term in the playbooks, the courses and the films —"),
]


def films_by_title():
    f = json.load(open(os.path.join(ROOT, "content", "films.json")))
    return {v[0]: k for k, v in f.items()}


def catalog():
    return {c["slug"]: c for c in json.load(open(os.path.join(ROOT, "content", "catalog.json")))}


def slug_of(fname):
    b = os.path.basename(fname)[:-4]
    m = re.match(r"course\d+_(.+)", b)
    return (m.group(1) if m else b).replace("support_resistance_mastery", "support-resistance-mastery")


def fontfile(name):
    for k, v in FONTS.items():
        if name.endswith(k):
            return v
    return None


def replace_lines(doc, log):
    for pno, page in enumerate(doc):
        todo = []
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                spans = [s for s in l["spans"] if s["text"]]
                if not spans:
                    continue
                text = "".join(s["text"] for s in spans).strip()
                for rx, rep in LINE_RULES:
                    if rx.search(text):
                        fonts = {s["font"] for s in spans if s["text"].strip()}
                        if len(fonts) != 1:
                            log.append(f"p{pno+1}: SKIPPED mixed-font line {text[:60]!r}")
                            break
                        new = rx.sub(rep, text)
                        todo.append((l, spans[0], text, new))
                        break
        if not todo:
            continue
        for l, s, old, new in todo:
            r = fitz.Rect(l["bbox"])
            page.add_redact_annot(fitz.Rect(r.x0 - 0.5, r.y0 + 1.2, r.x1 + 0.5, r.y1 - 1.2), fill=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        for l, s, old, new in todo:
            if not new:
                log.append(f"p{pno+1}: removed {old!r}")
                continue
            ff = fontfile(s["font"])
            if not ff:
                log.append(f"p{pno+1}: NO FONT for {s['font']} ({old[:40]!r})")
                continue
            font = fitz.Font(fontfile=ff)
            size = s["size"]
            maxw = page.rect.width - s["origin"][0] - 40
            while font.text_length(new, size) > maxw and size > s["size"] * 0.9:
                size -= 0.1
            tw = fitz.TextWriter(page.rect)
            tw.append(s["origin"], new, font=font, fontsize=size)
            c = s["color"]
            tw.write_text(page, color=((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255))
            log.append(f"p{pno+1}: {old[:70]!r} -> {new[:70]!r}" + (f" (size {s['size']:.1f}->{size:.1f})" if size != s["size"] else ""))


def qr_png(url, path):
    segno.make(url, error="m").save(path, scale=10, border=1, dark="#0B0D10")


def rebuild_last_page(doc, slug, no, film_id, film_title, log):
    page = doc[-1]
    if "CONTINUE YOUR JOURNEY" not in page.get_text():
        return False
    blocks = [b for b in page.get_text("blocks") if b[4].strip()]
    top = min(b[1] for b in blocks if "CONTINUE YOUR JOURNEY" not in b[4] and b[1] > 90) - 4
    bottom = max(b[3] for b in blocks) + 6
    area = fitz.Rect(40, top, page.rect.width - 40, bottom)
    page.add_redact_annot(area, fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)
    # the cream card behind the old QR is vector art: paint it out
    page.draw_rect(area, color=None, fill=(1, 1, 1), overlay=True)
    tmp = tempfile.mkdtemp()
    film_url = f"https://youtu.be/{film_id}"
    qr_png(film_url, os.path.join(tmp, "film.png"))
    qr_png(CHANNEL, os.path.join(tmp, "chan.png"))
    for k in ("Inter-Regular", "Inter-Bold"):
        os.symlink(FONTS[k], os.path.join(tmp, k + ".otf"))
    arch = fitz.Archive(tmp)
    css = """
    @font-face { font-family: I; src: url(Inter-Regular.otf); }
    @font-face { font-family: I; font-weight: bold; src: url(Inter-Bold.otf); }
    * { font-family: I; }
    body { font-size: 10.6pt; color: #16191e; line-height: 1.62; }
    p { margin: 0 0 9pt 0; }
    ul { margin: 0 0 18pt 0; padding-left: 16pt; }
    li { margin: 0 0 6pt 0; }
    table { border-collapse: separate; border-spacing: 0; width: 100%; margin: 0 0 22pt 0; }
    td.card { background-color: #F3F0E8; padding: 12pt; vertical-align: middle; }
    td.gap { width: 12pt; }
    td.qr { width: 76pt; background-color: #F3F0E8; padding: 12pt 0 12pt 12pt; }
    .k { font-size: 7pt; font-weight: bold; color: #C8932E; letter-spacing: 1.5pt; }
    .t { font-size: 10pt; font-weight: bold; margin-top: 3pt; }
    .u { font-size: 8.5pt; color: #5a5d62; margin-top: 2pt; }
    .thanks { font-size: 11.5pt; color: #3a3d42; }
    """
    html = f"""
    <p>This book is Playbook {no} from The Trading Foundry. Here is where to go next:</p>
    <ul>
      <li><b>The films</b> — complete strategy guides, free on YouTube: <b>youtube.com/@thetradingfoundry</b>.</li>
      <li><b>The courses</b> — full strategy courses with lessons, drills and quizzes: <b>tradingfoundry.co.uk/courses</b>.</li>
      <li><b>The playbooks</b> — every illustrated playbook in the series: <b>tradingfoundry.co.uk/playbooks</b>.</li>
      <li><b>The Foundry Journal</b> — log every trade and check it against your rules: <b>tradingfoundry.co.uk/journal</b> (opening soon).</li>
    </ul>
    <table><tr>
      <td class="qr"><img src="film.png" width="64" height="64"/></td>
      <td class="card"><div class="k">WATCH THE COMPANION FILM</div><div class="t">{film_title}</div><div class="u">youtu.be/{film_id}</div></td>
      <td class="gap"></td>
      <td class="qr"><img src="chan.png" width="64" height="64"/></td>
      <td class="card"><div class="k">SUBSCRIBE</div><div class="t">The Trading Foundry on YouTube</div><div class="u">youtube.com/@thetradingfoundry</div></td>
    </tr></table>
    <p class="thanks">Thank you for buying the book. It funds the free films.<br/>— The Trading Foundry</p>
    """
    rect = fitz.Rect(50.8, top + 2, page.rect.width - 50.8, page.rect.height - 50)
    spare, scale = page.insert_htmlbox(rect, html, css=css, archive=arch)
    if spare < 0:
        log.append("LAST PAGE OVERFLOW")
    log.append(f"last page rebuilt (Playbook {no}; companion film {film_id} {film_title!r})")
    return True


def content_box(page):
    ys0, ys1 = [], []
    for b in page.get_text("blocks"):
        if b[4].strip():
            ys0.append(b[1]); ys1.append(b[3])
    for x in page.get_images(full=True):
        for r in page.get_image_rects(x[0]):
            ys0.append(r.y0); ys1.append(r.y1)
    for d in page.get_drawings():
        r = d["rect"]
        if r.height < page.rect.height * 0.9 and r.width < page.rect.width * 0.95:
            ys0.append(r.y0); ys1.append(r.y1)
    return (min(ys0), max(ys1)) if ys0 else (0, 0)


def merge_orphans(doc, log, max_bottom=788, min_scale=0.88):
    """Merge a short tail page (<= ~110pt of content) onto the bottom of the page before it."""
    i = 1
    out = fitz.open()
    merged_any = False
    n = len(doc)
    skip = set()
    plan = {}
    for i in range(1, n - 1):
        p = doc[i]
        y0, y1 = content_box(p)
        prev0, prev1 = content_box(doc[i - 1])
        h = y1 - y0
        if 0 < h <= 110 and prev1 > 650 and not p.get_images():
            nxt0, _ = content_box(doc[i + 1])
            need = prev1 + 8 + h
            s = (max_bottom - prev0 * 0) / need
            s = min(1.0, (max_bottom) / need)
            if s >= min_scale:
                plan[i - 1] = (i, s, prev1, y0, y1)
                skip.add(i)
    for i in range(n):
        if i in skip:
            continue
        if i in plan:
            j, s, prev1, y0, y1 = plan[i]
            src = doc[i]
            W, H = src.rect.width, src.rect.height
            np_ = out.new_page(width=W, height=H)
            ax = 48 * (1 - s)
            ay = 50 * (1 - s)
            clipA = fitz.Rect(0, 0, W, prev1 + 4)
            np_.show_pdf_page(fitz.Rect(ax, ay, ax + W * s, ay + (prev1 + 4) * s), doc, i, clip=clipA)
            clipB = fitz.Rect(0, y0 - 4, W, y1 + 4)
            by = ay + (prev1 + 4) * s + 6 * s
            np_.show_pdf_page(fitz.Rect(ax, by, ax + W * s, by + (y1 - y0 + 8) * s), doc, j, clip=clipB)
            log.append(f"merged orphan page {j+1} ({int(y1-y0)}pt) onto page {i+1} at scale {s:.3f}")
            merged_any = True
        else:
            out.insert_pdf(doc, from_page=i, to_page=i)
    return out if merged_any else doc


URL_TEXT = [
    ("youtube.com/@thetradingfoundry", CHANNEL),
    ("tradingfoundry.co.uk/courses", SITE + "/courses"),
    ("tradingfoundry.co.uk/playbooks", SITE + "/playbooks"),
    ("tradingfoundry.co.uk/journal", SITE + "/journal"),
    ("tradingfoundry.co.uk", SITE),
]


def add_links(doc, log):
    n = 0
    for page in doc:
        taken = []
        for txt, url in URL_TEXT:
            for r in page.search_for(txt):
                if any(r.intersects(t) for t in taken):
                    continue
                page.insert_link({"kind": fitz.LINK_URI, "from": r, "uri": url}); taken.append(r); n += 1
        for r in page.search_for("youtu.be/"):
            line = [b for b in page.get_text("words") if fitz.Rect(b[:4]).intersects(r)]
            if line:
                w = line[0]
                page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(w[:4]), "uri": "https://" + w[4].rstrip(".")}); n += 1
        # QR codes -> links
        pix = page.get_pixmap(dpi=144)
        im = Image.open(io.BytesIO(pix.tobytes("png")))
        for c in pyzbar.decode(im):
            data = c.data.decode()
            if data.startswith("http"):
                k = 72 / 144
                r = fitz.Rect(c.rect.left * k, c.rect.top * k, (c.rect.left + c.rect.width) * k, (c.rect.top + c.rect.height) * k)
                page.insert_link({"kind": fitz.LINK_URI, "from": r, "uri": data}); n += 1
    log.append(f"{n} clickable links")


def process(src, dst, cat, films):
    slug = slug_of(src)
    log = []
    doc = fitz.open(src)
    before = len(doc)
    replace_lines(doc, log)
    c = cat.get(slug)
    if c and c.get("course_no") and "smc" not in slug:
        title = FILM_FOR.get(slug)
        fid = films.get(title) if title else None
        # if the book already carries film QRs inside (pages 2-3), keep the last page consistent with them
        inner = []
        for pg in list(doc)[1:3]:
            pix = pg.get_pixmap(dpi=110)
            for q in pyzbar.decode(Image.open(io.BytesIO(pix.tobytes("png")))):
                m = re.search(r"watch\?v=([\w-]{11})", q.data.decode())
                if m and m.group(1) in films.values():
                    inner.append(m.group(1))
        if inner and not fid:
            fid = inner[0]
            title = {v: k for k, v in films.items()}[fid]
        if fid:
            rebuild_last_page(doc, slug, c["course_no"], fid, title, log)
    doc = merge_orphans(doc, log)
    add_links(doc, log)
    if c:
        t = f"{c['title']} — Trading Foundry Playbook"
    elif "glossary" in src:
        t = "The Glossary — Trading Foundry"
    elif "cheatsheet" in src:
        t = "Levels Cheat Sheet — Trading Foundry"
    else:
        t = "Trading Foundry"
    doc.set_metadata({"title": t, "author": "The Trading Foundry", "creator": "The Trading Foundry", "producer": "The Trading Foundry",
                      "subject": (c or {}).get("strategy", "") if c else "", "keywords": "forex, trading, playbook, Trading Foundry"})
    doc.subset_fonts()
    tmp = dst + ".tmp"
    doc.save(tmp, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
    doc.close()
    os.replace(tmp, dst)
    return before, len(fitz.open(dst)), log


if __name__ == "__main__":
    import sys
    cat = catalog()
    films = films_by_title()
    files = sys.argv[1:] or (sorted(glob.glob(os.path.join(ORIG, "course*.pdf"))) + sorted(glob.glob(os.path.join(ORIG, "smc", "*.pdf")))
                             + [os.path.join(ORIG, "bonuses", "pip-insight-glossary.pdf"), os.path.join(ORIG, "bonuses", "pip-insight-levels-cheatsheet.pdf")])
    for f in files:
        if "course1_support" in f:
            continue  # fully old-branded and hidden from the store; left as-is
        rel = os.path.relpath(f, ORIG)
        dst = os.path.join(OUT, rel)
        b, a, log = process(f, dst, cat, films)
        print(f"== {rel}: {b} -> {a} pages")
        for l in log:
            print("   ", l)
