"""Course playbook PDF builder.

Builds content/course-pdfs/<slug>.pdf from content/academy/<slug>.json (the same lesson
HTML, quizzes and answers the website serves) plus content/academy/index.json metadata.

  python3 tools/pdf/course_pdf.py                 # all courses
  python3 tools/pdf/course_pdf.py breakout-retest # one course

Two passes: render, read back where each lesson starts, then render again with page
numbers in the contents. Running footers and PDF metadata are added with PyMuPDF.
"""
import html
import json
import os
import re
import sys
import tempfile

import pymupdf as fitz
import segno
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOLS = os.path.join(ROOT, "tools", "pdf")
PUBLIC = os.path.join(ROOT, "public")
SITE = "https://www.tradingfoundry.co.uk"
YT = "https://www.youtube.com/@TheTradingFoundry"
LETTERS = "ABCDEFGH"
PASSPORT = [("market", "Market"), ("wait_for", "Wait for"), ("trigger", "Trigger"), ("stop", "Stop"), ("target", "Target"), ("avoid", "Avoid")]
FOOT_FONT = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"

CSS = r"""
@import url('file://%(fonts)s/fonts.css');
@page { size: A4; margin: 19mm 18mm 21mm 18mm; }
@page cover { size: A4; margin: 0; }
:root { --ink:#16181c; --ink2:#3b4048; --mute:#7b818b; --line:#e3e0d8; --cream:#F4F1EA; --night:#0A0B0D; --gold:#E8B04A; --green:#12A36E; --red:#E0413A; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin:0; font-family:'Inter Tight', 'Inter', sans-serif; font-size:9.7pt; line-height:1.62; color:var(--ink); font-feature-settings:'ss01','cv11'; }
a { color: inherit; text-decoration: none; }
p { margin: 0 0 8pt; orphans: 3; widows: 3; }
strong, b { font-weight: 650; }
.k { font-size:6.9pt; font-weight:650; letter-spacing:.17em; text-transform:uppercase; color:var(--mute); }
.dot { color: var(--gold); }

/* cover + back cover */
.cover { page: cover; break-after: page; height: 297mm; width: 210mm; background: var(--night); color: #f2efe8; position: relative; overflow: hidden; }
.cover .in { position:absolute; inset: 0; padding: 26mm 19mm 18mm; display:flex; flex-direction:column; }
.cover .brand { display:flex; align-items:center; gap:9pt; font-size:8.4pt; font-weight:700; letter-spacing:.26em; }
.cover .brand img { width: 22pt; height: 22pt; }
.cover .kick { margin-top: 33mm; color: var(--gold); font-size:7.2pt; font-weight:650; letter-spacing:.2em; text-transform: uppercase; }
.cover h1 { font-size: 40pt; line-height: 1.0; letter-spacing: -.035em; font-weight: 700; margin: 12pt 0 0; }
.cover h1 .it { font-family:'Instrument Serif', serif; font-style: italic; font-weight: 400; color: var(--gold); letter-spacing: -.01em; }
.cover .bar { width: 33mm; height: 5pt; background: var(--gold); margin: 22pt 0 18pt; }
.cover .sub { font-size: 10.4pt; line-height: 1.55; color: #b9bcc3; max-width: 128mm; }
.cover .chart { margin-top: auto; width: 100%%; border-radius: 4pt; }
.cover .foot { margin-top: 12mm; font-size: 6.6pt; letter-spacing: .16em; text-transform: uppercase; color: #8d9199; line-height: 1.9; }
.cover .foot b { color:#d9d6cf; font-weight:650; }
.back h2 { font-size: 30pt; letter-spacing: -.03em; margin: 30mm 0 6pt; font-weight: 700; }
.back .lst { margin-top: 16pt; display:grid; gap: 9pt; }
.back .lst a { display:flex; justify-content:space-between; align-items:baseline; border-top: 1px solid #2a2d33; padding-top: 9pt; font-size: 11pt; }
.back .lst a span { color: var(--gold); font-size: 9pt; }
.back .lst a i { font-style: normal; color:#8d9199; font-size: 8.4pt; }
.back .note { margin-top: auto; font-size: 7.6pt; color: #8d9199; line-height:1.6; max-width: 150mm; }

/* contents */
.toc h1, .lesson h1, .endh { font-size: 25pt; letter-spacing: -.03em; line-height: 1.08; font-weight: 700; margin: 0 0 8pt; }
.toc .mod { margin: 15pt 0 4pt; }
.toc ol { list-style: none; padding: 0; margin: 0; }
.toc li { display:flex; align-items: baseline; gap: 6pt; padding: 2.6pt 0; font-size: 9.6pt; break-inside: avoid; }
.toc li .n { width: 16pt; color: var(--mute); font-weight: 600; }
.toc li .t { flex: 0 1 auto; }
.toc li .lead { flex: 1 1 auto; border-bottom: 1px dotted #c9c5bb; transform: translateY(-3pt); min-width: 12pt; }
.toc li .m { color: var(--mute); font-size: 7.6pt; letter-spacing: .08em; white-space: nowrap; }
.toc li .pg { width: 22pt; text-align: right; font-weight: 650; }
.toc h2 { margin-top: 20pt; }
.toc .films li .t a { border-bottom: 1px solid var(--gold); }
.about { break-before: page; }
.about h2:first-of-type { margin-top: 4pt; }
.disc { font-size: 7.3pt; color: var(--mute); line-height: 1.55; margin-top: 16pt; }

/* lessons */
.lesson { break-before: page; }
.lesson .k { margin-top: 2pt; }
.lede { font-size: 11pt; line-height: 1.5; color: var(--ink2); margin: 6pt 0 0; }
.gbar { height: 5pt; background: var(--gold); margin: 14pt 0 16pt; }
.film { display:flex; gap: 11pt; align-items:center; border: 1px solid var(--line); border-radius: 6pt; padding: 8pt 10pt; margin: 0 0 14pt; break-inside: avoid; }
.film img { width: 17mm; height: 17mm; }
.film .ft { font-size: 9pt; line-height: 1.4; }
.film .ft a { color: #1b5fd6; border-bottom: 1px solid #b9cdf3; }
h2 { font-size: 13.2pt; letter-spacing: -.015em; line-height: 1.25; margin: 17pt 0 6pt; font-weight: 700; break-after: avoid; }
h3 { font-size: 10.8pt; margin: 12pt 0 4pt; font-weight: 700; break-after: avoid; }
.keep { break-inside: avoid; }
ul, ol { margin: 0 0 9pt; padding-left: 16pt; }
li { margin: 0 0 3.5pt; break-inside: avoid; }
li::marker { color: var(--gold); }
figure.fig { margin: 10pt 0 13pt; break-inside: avoid; }
figure img, .drill img { width: 100%%; height: auto; display:block; border-radius: 3pt; }
img { max-width: 100%%; height: auto; }
figcaption { font-size: 7.7pt; line-height: 1.5; color: var(--mute); margin-top: 5pt; }
aside.call { break-inside: avoid; background: var(--cream); border-left: 3pt solid var(--gold); border-radius: 3pt; padding: 9pt 12pt 3pt; margin: 11pt 0 13pt; }
aside.call.x { border-left-color: var(--red); }
aside.call > b { display:block; font-size: 6.8pt; letter-spacing: .18em; color: #a57718; margin-bottom: 3pt; }
aside.call.x > b { color: var(--red); }
section.rules, section.checklist { break-inside: avoid; background: #0E1013; color: #ecebe6; border-radius: 5pt; padding: 11pt 14pt 7pt; margin: 12pt 0 14pt; }
section.rules > b, section.checklist > b { display:block; font-size: 6.8pt; letter-spacing: .2em; color: var(--gold); margin-bottom: 5pt; }
section.rules li, section.checklist li { font-size: 9pt; }
section.checklist ul { list-style: none; padding-left: 0; }
section.checklist li::before { content: ''; display:inline-block; width: 7pt; height: 7pt; border: 1.2px solid #9aa0a8; border-radius: 1.5pt; margin-right: 7pt; transform: translateY(0.5pt); }
table { width: 100%%; border-collapse: collapse; margin: 9pt 0 13pt; font-size: 8.6pt; break-inside: avoid; }
th { text-align: left; background: #0E1013; color: #fff; font-weight: 600; padding: 5pt 7pt; }
td { border-bottom: 1px solid var(--line); padding: 5pt 7pt; vertical-align: top; }
.mono { font-size: 6.8pt; letter-spacing: .18em; font-weight: 650; }

/* drills */
.drill { margin: 12pt 0; }
.drill .q { break-inside: avoid; }
.drill .bar { display:flex; justify-content: space-between; background: #0E1013; color: #ecebe6; font-size: 6.8pt; letter-spacing: .18em; font-weight: 650; padding: 6pt 10pt; border-radius: 4pt 4pt 0 0; }
.drill .bar span:last-child { color: var(--gold); }
.drill .q img { border-radius: 0 0 3pt 3pt; }
.drill .rv { break-before: page; break-inside: avoid; }
.drill .rv .bar { background: var(--gold); color: #111; }
.drill .rv .bar span:last-child { color: #111; }
.drill .ansbox { background: #0E1013; color: #ecebe6; padding: 9pt 12pt 4pt; border-radius: 0 0 4pt 4pt; font-size: 9pt; }
.drill .ansbox b { display:block; font-size: 6.8pt; letter-spacing: .2em; color: var(--gold); margin-bottom: 3pt; }

/* quiz */
.quiz { margin-top: 18pt; border-top: 1.5px solid var(--ink); padding-top: 9pt; }
.quiz .k { margin-bottom: 8pt; }
.quiz .qq { break-inside: avoid; margin: 0 0 9pt; }
.quiz .qq p { margin: 0 0 3pt; font-weight: 600; }
.quiz .qq ol { list-style: none; padding-left: 13pt; margin: 0; }
.quiz .qq li { margin: 0 0 2pt; color: var(--ink2); }
.quiz .qq li span { display:inline-block; width: 13pt; font-weight: 650; color: var(--ink); }

/* end matter */
.endsec { break-before: page; }
.tight figure.fig img { width: 84%%; margin: 0 auto; }
.tight figure.fig figcaption { width: 84%%; margin-left: auto; margin-right: auto; }
.tight2 figure.fig img { width: 72%%; }
.tight2 figure.fig figcaption { width: 72%%; }
.tight p { margin-bottom: 6.5pt; } .tight h2 { margin-top: 13pt; }
.tight3 .quiz .qq ol { display: grid; grid-template-columns: 1fr 1fr; column-gap: 12pt; }
.tight3 .quiz .qq { margin-bottom: 6pt; } .tight3 .quiz .qq li { font-size: 8.6pt; }
.tight3 figure.fig img { width: 64%%; } .tight3 figure.fig figcaption { width: 64%%; }
.answers.tight .al { font-size: 8.1pt; margin-bottom: 3pt; }
.pass table td:first-child { width: 22mm; font-weight: 650; }
.answers .al { font-size: 8.7pt; margin: 0 0 4.5pt; break-inside: avoid; }
.answers .al b { font-weight: 650; }
.answers h3 { margin-top: 13pt; }
"""


def esc(s):
    return html.escape(str(s or ""), quote=True)


def qr_svg(url, px=64):
    return segno.make(url, error="m").svg_data_uri(scale=4, border=1, dark="#0E1013")


def split_title(t):
    t = t.strip().rstrip(".")
    words = t.split(" ")
    if len(words) < 2:
        return f'<span class="it">{esc(t)}</span><span class="dot">.</span>'
    head, last = " ".join(words[:-1]), words[-1]
    return f'{esc(head)}<br><span class="it">{esc(last)}.</span>'


IMGCACHE = os.environ.get("PDF_IMG_CACHE", os.path.join(tempfile.gettempdir(), "tf-pdf-img"))


def jpg(src_path):
    """Charts are 1600px webp; Chrome would embed them losslessly (huge PDFs). Use 1300px JPEG q82."""
    from PIL import Image
    os.makedirs(IMGCACHE, exist_ok=True)
    out = os.path.join(IMGCACHE, os.path.relpath(src_path, PUBLIC).replace("/", "__").rsplit(".", 1)[0] + ".jpg")
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(src_path):
        im = Image.open(src_path).convert("RGB")
        if im.width > 1300:
            im = im.resize((1300, round(im.height * 1300 / im.width)), Image.LANCZOS)
        im.save(out, "JPEG", quality=82, optimize=True, progressive=True)
    return "file://" + out


def local_img(src):
    if src.startswith("/"):
        p = os.path.join(PUBLIC, src.lstrip("/"))
        return jpg(p) if os.path.exists(p) else "file://" + p
    return src


def clean_lesson_html(h, n_lesson):
    soup = BeautifulSoup(h, "html.parser")
    for img in soup.find_all("img"):
        img["src"] = local_img(img.get("src", ""))
        img.attrs.pop("loading", None)
    # drills -> question block + reveal on the next page
    for fig in soup.find_all("figure", class_="drill"):
        img = fig.find("img")
        cap = fig.find("figcaption")
        ans = fig.find("div", class_="ans")
        rev = local_img(img.get("data-reveal", ""))
        ans_p = "".join(str(x) for x in ans.find_all("p")) if ans else ""
        new = BeautifulSoup(
            f'<div class="drill"><div class="q"><div class="bar"><span>PRACTICE DRILL · BUY, SELL OR WAIT?</span><span>DECIDE, THEN TURN THE PAGE</span></div>'
            f'<img src="{esc(img["src"])}" alt="{esc(img.get("alt"))}"><figcaption>{cap.decode_contents() if cap else ""}</figcaption></div>'
            f'<div class="rv"><div class="bar"><span>THE REVEAL</span><span>LESSON {n_lesson} DRILL</span></div>'
            f'<img src="{esc(rev)}" alt="Reveal: {esc(img.get("alt"))}"><div class="ansbox"><b>THE ANSWER</b>{ans_p}</div></div></div>',
            "html.parser")
        fig.replace_with(new)
    for f in soup.find_all("figure"):
        if "drill" not in (f.get("class") or []):
            f["class"] = ["fig"]
    for b in soup.find_all("button"):
        b.decompose()
    # keep each heading with the block that follows it
    for hx in soup.find_all(["h2", "h3"]):
        nxt = hx.find_next_sibling()
        if nxt is not None and nxt.name in ("p", "ul", "ol", "table", "aside", "section"):
            wrap = soup.new_tag("div", attrs={"class": "keep"})
            hx.insert_before(wrap)
            wrap.append(hx.extract())
            # only bind short following blocks so we never force huge unbreakable chunks
            if len(nxt.get_text()) < 700:
                wrap.append(nxt.extract())
    for a in soup.find_all("a"):
        href = a.get("href", "")
        if href.startswith("/"):
            a["href"] = SITE + href
    return str(soup)


def build_html(course, lessons, pages=None, tight=None):
    pages = pages or {}
    tight = tight or {}
    fonts = os.path.join(TOOLS, "fonts")
    css = CSS % {"fonts": fonts}
    slug = course["slug"]
    mark = "file://" + os.path.join(PUBLIC, "media", "brand", "mark-192.png")
    cover_img = "file://" + os.path.join(TOOLS, "covers", f"{slug}.jpeg")
    n = len(lessons)
    out = [f'<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><title>{esc(course["title"])} — Trading Foundry Course Playbook</title><style>{css}</style></head><body>']
    # cover
    out.append(f'''<section class="cover"><div class="in">
      <div class="brand"><img src="{mark}" alt="">THE TRADING FOUNDRY</div>
      <div class="kick">Course playbook · {esc(course["level"])} · {n} lessons</div>
      <h1>{split_title(course["title"])}</h1>
      <div class="bar"></div>
      <div class="sub">{esc(course["subtitle"])}</div>
      <img class="chart" src="{cover_img}" alt="">
      <div class="foot"><b>tradingfoundry.co.uk</b> · youtube.com/@TheTradingFoundry<br>Education only — not financial advice. Charts are illustrative, synthetic price data.</div>
    </div></section>''')
    # contents
    toc = ['<section class="toc"><h1>Contents<span class="dot">.</span></h1>']
    for mi, m in enumerate(course["modules"]):
        toc.append(f'<div class="k mod">{esc(m["title"])}</div><ol>')
        for ls in m["lessons"]:
            pg = pages.get(int(ls["n"]), "")
            toc.append(f'<li><span class="n">{ls["n"]}.</span><a class="t" href="#lesson-{ls["n"]}">{esc(ls["title"])}</a><span class="lead"></span><span class="m">{ls["minutes"]} MIN</span><span class="pg">{pg}</span></li>')
        toc.append("</ol>")
    toc.append('<div class="k mod">At the back</div><ol>')
    for key, label in (("passport", "Strategy passport"), ("answers", "Quiz answers")):
        toc.append(f'<li><span class="n"></span><a class="t" href="#{key}">{label}</a><span class="lead"></span><span class="m"></span><span class="pg">{pages.get(key, "")}</span></li>')
    toc.append("</ol>")
    toc.append('<p class="disc">This playbook is educational content only. It is not financial advice and nothing in it is a recommendation to buy or sell any instrument. Every chart is an illustrative training example built from synthetic price data — not a record of real market history or results. Trading foreign exchange on margin carries a high level of risk and may not be suitable for everyone. Past examples do not guarantee future results.</p></section>')
    toc.append('<section class="about"><h1 class="endh">About this course<span class="dot">.</span></h1><p class="lede">' + esc(course["subtitle"]) + '</p><div class="gbar"></div>')
    toc.append('<h2>What you will be able to do</h2><ul>' + "".join(f"<li>{esc(o)}</li>" for o in course.get("outcomes", [])) + "</ul>")
    if course.get("who_for"):
        toc.append('<div class="keep"><h2>Who it is for</h2><ul>' + "".join(f"<li>{esc(o)}</li>" for o in course["who_for"]) + "</ul></div>")
    if course.get("prerequisites"):
        toc.append('<div class="keep"><h2>Before you start</h2><ul>' + "".join(f"<li>{esc(o)}</li>" for o in course["prerequisites"]) + "</ul></div>")
    if course.get("films"):
        toc.append('<div class="keep"><h2>Companion films</h2><ul class="films">' + "".join(
            f'<li><a href="https://www.youtube.com/watch?v={esc(f["id"])}">{esc(f["title"])}</a> <span class="k">· YouTube</span></li>' for f in course["films"]) + "</ul></div>")
    toc.append("</section>")
    out.append("".join(toc))
    # lessons
    for ls in lessons:
        ln = int(ls["n"])
        modt = ls.get("module_title") or ""
        tc = {1: " tight", 2: " tight tight2", 3: " tight tight2 tight3"}.get(tight.get(ln, 0), "")
        out.append(f'<section class="lesson{tc}" id="lesson-{ln}"><h1>{esc(ls["title"])}<span class="dot">.</span></h1>')
        out.append(f'<div class="k">{esc(modt)} · Lesson {ln}</div><p class="lede">{esc(ls.get("summary"))}</p><div class="gbar"></div>')
        if ls.get("film"):
            url = f'https://www.youtube.com/watch?v={ls["film"]}'
            out.append(f'<div class="film"><img src="{qr_svg(url)}" alt="QR code"><div class="ft"><div class="k">Companion film{(" · episode " + str(ls["episode"])) if ls.get("episode") else ""}</div>Watch this lesson on YouTube: scan the code or tap <a href="{url}">youtube.com/watch?v={esc(ls["film"])}</a></div></div>')
        out.append(clean_lesson_html(ls["html"], ln))
        if ls.get("quiz"):
            q = ['<div class="quiz"><div class="k">Check yourself · answers at the back</div>']
            for qi, qq in enumerate(ls["quiz"], 1):
                q.append(f'<div class="qq"><p>{qi}. {esc(qq["q"])}</p><ol>' + "".join(f'<li><span>{LETTERS[oi]}.</span>{esc(o)}</li>' for oi, o in enumerate(qq["options"])) + "</ol></div>")
            q.append("</div>")
            out.append("".join(q))
        out.append("</section>")
    # passport
    pp = course.get("passport") or {}
    checklists = []
    for ls in lessons:
        for m in re.finditer(r'<section class="checklist">.*?</section>', ls["html"], re.S):
            checklists.append(m.group(0))
    out.append('<section class="endsec pass" id="passport"><h1 class="endh">Strategy passport<span class="dot">.</span></h1><p class="lede">The whole setup on one page. Print it and keep it by your screen.</p><div class="gbar"></div><table><tbody>')
    for key, label in PASSPORT:
        if pp.get(key):
            out.append(f"<tr><td>{label}</td><td>{esc(pp[key])}</td></tr>")
    out.append("</tbody></table>")
    if checklists:
        out.append(clean_lesson_html(checklists[-1], 0))
    out.append("</section>")
    # answers
    out.append(f'<section class="endsec answers{" tight" if tight.get("answers") else ""}" id="answers"><h1 class="endh">Quiz answers<span class="dot">.</span></h1><div class="gbar"></div>')
    for ls in lessons:
        if not ls.get("quiz"):
            continue
        out.append(f'<h3>Lesson {ls["n"]} · {esc(ls["title"])}</h3>')
        for qi, qq in enumerate(ls["quiz"], 1):
            a = int(qq["answer"])
            out.append(f'<p class="al"><b>Q{qi}: {LETTERS[a]}.</b> {esc(qq["options"][a])}. <span style="color:var(--ink2)">{esc(qq.get("why", ""))}</span></p>')
    out.append("</section>")
    # back cover
    out.append(f'''<section class="cover back"><div class="in">
      <div class="brand"><img src="{mark}" alt="">THE TRADING FOUNDRY</div>
      <h2>Keep going<span class="dot">.</span></h2>
      <div class="sub">Every Trading Foundry course is built from the free films, with every rule drawn on a chart and every setup shown with the version that loses.</div>
      <div class="lst">
        <a href="{SITE}/courses">All courses <i>tradingfoundry.co.uk/courses</i></a>
        <a href="{SITE}/playbooks">The playbooks <i>tradingfoundry.co.uk/playbooks</i></a>
        <a href="{SITE}/journal">The Foundry Journal <i>tradingfoundry.co.uk/journal · opening soon</i></a>
        <a href="{YT}">Free films on YouTube <i>youtube.com/@TheTradingFoundry</i></a>
      </div>
      <div class="note">Education only — not financial advice. Trading foreign exchange on margin carries a high level of risk. Charts in this playbook are illustrative examples built from synthetic price data. © 2026 The Trading Foundry.</div>
    </div></section>''')
    out.append("</body></html>")
    return "\n".join(out)


def render(page, html_str, out_pdf):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, dir="/tmp") as f:
        f.write(html_str)
        p = f.name
    page.goto("file://" + p, wait_until="networkidle")
    page.evaluate("document.fonts.ready")
    page.pdf(path=out_pdf, format="A4", print_background=True, prefer_css_page_size=True)
    os.unlink(p)


def locate(pdf, lessons):
    d = fitz.open(pdf)
    pages = {}
    for i in range(2, len(d)):
        t = d[i].get_text()
        tc = re.sub(r"\s+", "", t).upper()
        for ls in lessons:
            ln = int(ls["n"])
            if ln in pages:
                continue
            if re.search(rf"·LESSON{ln}(?!\d)", tc) and re.sub(r"\s+", "", ls["title"]).upper()[:12] in tc:
                pages[ln] = i + 1
        if "passport" not in pages and "Strategy passport." in t and "Print it and keep it" in t:
            pages["passport"] = i + 1
        if "Quiz answers." in t:
            pages.setdefault("answers", i + 1)
    return pages


def finish(pdf, course):
    d = fitz.open(pdf)
    n = len(d)
    font = fitz.Font(fontfile=FOOT_FONT)
    for i in range(1, n - 1):
        pg = d[i]
        pg.wrap_contents()
        w, h = pg.rect.width, pg.rect.height
        tw = fitz.TextWriter(pg.rect)
        left = f"THE TRADING FOUNDRY  ·  {course['title'].upper()}"
        tw.append((51, h - 30), left, font=font, fontsize=5.6)
        num = str(i + 1)
        tw.append((w - 51 - font.text_length(num, 7), h - 30), num, font=font, fontsize=7)
        tw.write_text(pg, color=(0.48, 0.5, 0.54))
    d.set_metadata({"title": f"{course['title']} — Trading Foundry Course Playbook", "author": "The Trading Foundry",
                    "subject": course.get("subtitle", ""), "keywords": "forex, trading, course, Trading Foundry",
                    "creator": "The Trading Foundry", "producer": "The Trading Foundry"})
    d.set_toc([[1, "Cover", 1], [1, "Contents", 2]])
    tmp = pdf + ".tmp"
    d.save(tmp, garbage=3, deflate=True)
    d.close()
    os.replace(tmp, pdf)


def toc_bookmarks(pdf, course, lessons, pages):
    d = fitz.open(pdf)
    toc = [[1, "Cover", 1], [1, "Contents", 2]]
    for ls in lessons:
        if int(ls["n"]) in pages:
            toc.append([1, f'{ls["n"]}. {ls["title"]}', pages[int(ls["n"])]])
    for key, label in (("passport", "Strategy passport"), ("answers", "Quiz answers")):
        if key in pages:
            toc.append([1, label, pages[key]])
    d.set_toc(toc)
    d.subset_fonts()
    # clickable contents: link each contents line to its page
    targets = [(ls["title"], pages.get(int(ls["n"]))) for ls in lessons] + [("Strategy passport", pages.get("passport")), ("Quiz answers", pages.get("answers"))]
    for cp in (1, 2):
        if cp >= len(d):
            break
        page = d[cp]
        if "Contents" not in page.get_text():
            continue
        for title, tp in targets:
            if not tp:
                continue
            hits = page.search_for(title[:48])
            for r in hits[:1]:
                row = fitz.Rect(40, r.y0 - 2, page.rect.width - 40, r.y1 + 2)
                page.insert_link({"kind": fitz.LINK_GOTO, "from": row, "page": tp - 1, "to": fitz.Point(0, 0)})
    tmp = pdf + ".tmp"
    d.save(tmp, garbage=3, deflate=True)
    d.close()
    os.replace(tmp, pdf)


def tails(pdf, pages, lessons):
    """Fill fraction of the last page of each lesson (and of the answers)."""
    d = fitz.open(pdf)
    starts = sorted([(v, k) for k, v in pages.items()])
    res = {}
    for i, (pg, key) in enumerate(starts):
        nxt = starts[i + 1][0] if i + 1 < len(starts) else len(d)  # back cover is last page
        last = d[nxt - 2]
        ys = [b[3] for b in last.get_text("blocks") if b[4].strip() and b[1] < last.rect.height - 45]
        ys += [r.y1 for x in last.get_images(full=True) for r in last.get_image_rects(x[0])]
        res[key] = (max(ys) if ys else 0) / last.rect.height if nxt - 2 >= pg - 1 else 1
    return res


def build(slug, page, outdir):
    idx = json.load(open(os.path.join(ROOT, "content", "academy", "index.json")))
    course = next(c for c in idx["courses"] if c["slug"] == slug)
    lessons = json.load(open(os.path.join(ROOT, "content", "academy", f"{slug}.json")))["lessons"]
    lessons = sorted(lessons, key=lambda l: int(l["n"]))
    out = os.path.join(outdir, f"{slug}.pdf")
    tight = {}
    render(page, build_html(course, lessons, tight=tight), out)
    pages = locate(out, lessons)
    for rnd in range(8):
        fill = tails(out, pages, lessons)
        changed = False
        for k, f in fill.items():
            if k == "passport":
                continue
            if f < 0.30 and tight.get(k, 0) < (1 if k == "answers" else 3):
                tight[k] = tight.get(k, 0) + 1
                changed = True
        render(page, build_html(course, lessons, pages, tight), out)
        again = locate(out, lessons)
        if again == pages and not changed:
            break
        pages = again
    missing = [int(l["n"]) for l in lessons if int(l["n"]) not in pages]
    finish(out, course)
    toc_bookmarks(out, course, lessons, pages)
    return out, pages, missing, tight


if __name__ == "__main__":
    outdir = os.environ.get("OUT", os.path.join(ROOT, "content", "course-pdfs"))
    idx = json.load(open(os.path.join(ROOT, "content", "academy", "index.json")))
    slugs = sys.argv[1:] or [c["slug"] for c in idx["courses"]]
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        for s in slugs:
            out, pages, missing, tight = build(s, pg, outdir)
            print(s, len(fitz.open(out)), "pages", "missing:", missing, "tight:", tight)
        b.close()
