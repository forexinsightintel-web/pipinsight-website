"""QA for built PDFs: near-empty pages, banned old-brand text, metadata title, link count, QR targets."""
import sys, re, pymupdf as fitz
from PIL import Image
import io
BANNED = re.compile(r"pip[\s-]?insight|pippa|trading foundry university", re.I)
def content_bottom(p):
    ys = [b[3] for b in p.get_text("blocks") if b[4].strip() and b[1] < p.rect.height - 45]
    ys += [r.y1 for r in (p.get_image_rects(x[0])[0] for x in p.get_images(full=True) if p.get_image_rects(x[0]))]
    ys += [dr["rect"].y1 for dr in p.get_drawings() if dr["rect"].height > 2 and dr["rect"].y1 < p.rect.height - 45]
    return max(ys) if ys else 0
def qr(p):
    try:
        from pyzbar import pyzbar
    except Exception:
        return []
    pix = p.get_pixmap(dpi=150)
    im = Image.open(io.BytesIO(pix.tobytes("png")))
    return [c.data.decode() for c in pyzbar.decode(im)]
for f in sys.argv[1:]:
    d = fitz.open(f)
    txt = "".join(p.get_text() for p in d)
    bad = BANNED.findall(txt)
    links = sum(len([l for l in p.get_links() if l.get("uri")]) for p in d)
    empty = []
    for i, p in enumerate(d):
        cb = content_bottom(p)
        nchar = len(p.get_text().strip())
        if 0 < i < len(d) - 1 and cb < p.rect.height * 0.33:
            empty.append(f"p{i+1}({int(cb/p.rect.height*100)}%,{nchar}ch)")
    qrs = []
    for i, p in enumerate(d):
        for c in qr(p) if (i in (0, 1, len(d) - 1, len(d) - 2) or "--qr" in sys.argv) else []:
            qrs.append(f"p{i+1}:{c}")
    print(f"{f.split('/')[-1]}: {len(d)}pp title={d.metadata.get('title')!r} links={links} banned={len(bad)} near-empty={empty} qr={qrs}")
