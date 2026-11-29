"""Page margins: running headers, footers, page numbers and side notes. MinerU recognises them as blocks but leaves
many out of its markdown (9 papers, 10-29: 186 headers, 153 footers, 83 page numbers, 69 side notes missing). They
are content of the paper (journal, volume, dates, DOIs, author-manuscript notices), so every one missing from the
running text is written to a closing section of full.md, page by page, keeping the running text clean.

Each is checked against the text layer of its box where the page has one (born-digital pages: the layer is the
document's own text). A margin block whose characters differ from the layer is an open issue with its page; pages
without a text layer are written as read and counted.

A logo or badge is a picture, and a picture's text is not read (11-03 文浩: "logo是logo为什么算印的字？本质不和图片一样？
我们不读图，不做图片文本的解析"; the readings were 'Q', 'll', 'CelPress', 'heck k for'). Whether a block is one is
jev's question, not a rule of the layer (文浩: "让jev看下就知道是不是logo了"): a text drawn as outlines has no layer and
is printed text, the CellPress logo holds a layer 'll'. The blocks the layer does not confirm (other characters in
the box, or glyphs drawn as curves beside its words) are shown to jev, one crop per text and place; a logo is left
out (not written, not reported, counted), printed text is written and checked as before, an undecided one is written
and reported."""
import base64, collections, hashlib, re
from pathlib import Path
import pymupdf
from .readers import mineru as MR
from .check.two_readings import toks, printed_map
from .check import dropped as DR, jev, gemini
from .check.tables import layer_tokens
from . import layer as LY

MARGIN = ("header", "footer", "page_number", "aside_text", "page_footnote")
NAMES = {"header": "header", "footer": "footer", "page_number": "page number", "aside_text": "side note",
         "page_footnote": "page footnote"}
WS = re.compile(r"\s+")
LINK = re.compile(r"\[([^\]]*)\]\(\1\)")


def _same_words(lay, text):
    """the same words, the lines in another order: the layer of a side note set vertically runs its lines bottom to
    top (10-29, medRxiv: the copyright notice on every page, 24 pages reported as differing, word for word equal)"""
    norm = lambda ws: collections.Counter("".join(x for c in w for x in DR._norm_char(c)) for w in ws)
    mine = toks(printed_map(text)[0])
    return norm(w for w in lay if w.strip()) == norm(mine)


def _splits_word(lay, shown):
    """True when the printed text splits a word the layer keeps whole: '1 2' against the layer's '12'. The word ends
    of the printed text, counted in the characters the comparison keeps, must all be word ends of the layer, so a layer
    split into letters and printed joined ('J O U R N A L' against 'JOURNAL') is not split. Where the characters of
    the printed tokens do not add up to those of the whole text, nothing is required (False)."""
    lens = [len(DR.plain_map(t)) for t in shown.split()]
    if sum(lens) != len(DR.plain_map(shown)):
        return False

    def ends(ns):
        out, n = set(), 0
        for k in ns:
            n += k
            out.add(n)
        return {e for e in out if 0 < e < n}
    lay_ends = ends(len("".join(x for ch in w for x in DR._norm_char(ch))) for w in lay)
    return not ends(lens) <= lay_ends


def _alnum(text):
    return "".join(c.lower() for c, _ in DR.plain_map(text) if c.isalnum())


def _outlined(pg, r, drawings):
    """glyphs drawn as curves in the box apart from its layer words: part of what the box prints is not in the layer
    (11-03, PTA-05 and PTA-10: the CellPress logo draws 'Ce' and 'Press' as curves around a layer 'll', and the
    block read 'll' matched the layer)"""
    words = [pymupdf.Rect(w[:4]) for w in LY.words(pg, r)]
    for d in drawings:
        q = pymupdf.Rect(d["rect"])
        if q.height >= 0.3 * r.height and (q & r).get_area() > 0.5 * q.get_area() and \
                any(it[0] == "c" for it in d["items"]) and not any(q.intersects(w) for w in words):
            return True
    return False


# the region alone, and no quoted reading: with the margin around it and the reader's 'CO' quoted, jev took the open
# access padlock beside the running head 'Article' for text (11-03, PTA-07; P 0.5 either way); cut to the box it reads
# the padlock, 'Cell', 'Q' and the CellPress logo as pictures and 'Article' as text (P >= 0.7 in both orders)
INSTR = "The image is a region of a printed page. Decide what it shows."
PICTURE = "A picture: a logo, an icon, a badge, an emblem or a drawing (letters may be part of the design)"
TEXT = "Plain text: letters or digits set in an ordinary font"


def _crop(page, box, path):
    # upright through the page's rotation (11-03, PTA-05 pages 6-8: the unrotated box cut a table heading, read as text)
    gemini._image(page, (box + (-4, -4, 4, 4)) & (page.rect * page.derotation_matrix), 200).save(str(path))
    return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode()


def _pictures(asked, work):
    """{(text, place): 'logo' | 'printed' | 'undecided' | ...} from jev, one crop per text and place"""
    qs = []
    for (text, place), (page, box) in asked.items():
        qid = "m" + hashlib.md5(f"{text}|{place}".encode()).hexdigest()[:10]
        img = _crop(page, box, Path(work) / f"{qid}.png")
        qs.append({"id": qid, "key": (text, place), "state": "A region of a page.", "instructions": INSTR,
                   "images": [img], "options": {"logo": PICTURE, "printed": TEXT}})
    v = jev.ask([{k: x for k, x in q.items() if k != "key"} for q in qs], work, "margins") if qs else {}
    return {q["key"]: v.get(q["id"], "not judged") for q in qs}


BODY = ("text", "paragraph_title")
SHORT = 6              # words: a badge's text ('Check for updates'); longer blocks are not asked


def _beside(pg, r, drawings, images):
    """a picture (a raster image, or a drawing with curves) on the line of the box, inside it or right beside it
    (within one line height), apart from the layer words: the icon of a badge whose text the box holds (11-28,
    PTA-123 and PTA-428: the crossmark icon left of the box, its text in the layer, so the layer confirmed the block)"""
    words = [pymupdf.Rect(w[:4]) for w in LY.words(pg, r)]
    h = r.height
    near = pymupdf.Rect(r.x0 - h, r.y0, r.x1 + h, r.y1)
    out = []
    for q in [pymupdf.Rect(d["rect"]) for d in drawings if any(it[0] == "c" for it in d["items"])] + \
             [pymupdf.Rect(i["bbox"]) for i in images]:
        ov = min(q.y1, r.y1) - max(q.y0, r.y0)
        if 0.5 * h <= q.height <= 3 * h and ov >= 0.5 * min(h, q.height) and q.intersects(near) and \
                not any(q.intersects(w) for w in words):
            out.append(q)
    return out


def body_badges(pdf, mdir, md, work=None, apply=True):
    """Logos and badges the reader typed as body text (a 'Check for updates' badge under the title): not written
    (contract common/mineru_plus FIG-1), like the margin ones. Each short body block the layer does not confirm or that has a picture in or
    beside it is asked of jev, the question of the margin blocks, on a crop of its own box. A block jev calls a
    picture there is taken out of full.md where it stands as a paragraph of its own, found once; otherwise it stays
    and is an open issue. Where the box holds printed text but a picture stands beside it, the block is asked again
    with the picture in the crop; a picture there leaves the role unclear: written and an open issue, not taken out
    (11-28: with the picture in the crop jev called pictures the printed heading 'HHS Public Access' beside the HHS
    emblem and a figure's label 'Human' beside a speech bubble; on its own box, badges whose icon is in the box).
    Measured 11-28 before use: on the 63 dev documents, of 173 blocks asked on their own box jev called 11 pictures,
    all 'Check for updates' badges, and the 162 others printed (form headings, labels, short lines). Held out (17
    documents: holdout_1120 and the paper line's r1122 parses), 71 asked: 5 pictures, the 4 badges those documents
    print and a journal's word mark ('Cytometry Part A'), 66 printed; no printed text taken out. Returns (md, stats, issues, left_out {(page, block)}, verdicts)."""
    pdf = pymupdf.open(pdf) if not isinstance(pdf, pymupdf.Document) else pdf
    asked, cands, stats = {}, [], collections.Counter()
    for pg, bl in sorted(MR.pages(mdir).items()):
        page = drawn = imgs = None
        for bi, b in bl:
            text = (b.get("content") or "").strip()
            if b["type"] not in BODY or not b.get("bbox") or not text or len(text.split()) > SHORT:
                continue
            if page is None:
                page = LY.page(pdf, pg - 1)
                drawn, imgs = page.get_cdrawings(), page.get_image_info()
            box = pymupdf.Rect(b["bbox"][0] * page.rect.width, b["bbox"][1] * page.rect.height,
                               b["bbox"][2] * page.rect.width, b["bbox"][3] * page.rect.height) * page.derotation_matrix
            lay = layer_tokens(pdf, pg, b["bbox"])
            shown = LINK.sub(r"\1", text)
            lc = "".join(c for w in lay for ch in w for c in DR._norm_char(ch))
            bc = "".join(c for c, _ in DR.plain_map(shown))
            equal = (lc == bc and not _splits_word(lay, shown)) or _same_words(lay, shown)
            pics = _beside(page, box, drawn, imgs)
            if equal and not pics and not _outlined(page, box, drawn):
                continue
            key = (text, (pg, bi))
            asked[key] = (page, box)
            wide = None
            if pics:
                crop = pymupdf.Rect(box)
                for q in pics:
                    crop |= q
                wide = (text, (pg, bi, "with the picture beside"))
            cands.append({"page": pg, "block": bi, "type": b["type"], "text": text, "key": key, "wide": wide,
                          "crop": crop if pics else None, "pg": page})
    stats["short body blocks asked (jev)"] = len(asked)
    seen = {}
    if asked and work is not None:
        Path(work).mkdir(parents=True, exist_ok=True)
        seen = _pictures(asked, work)
        again = {c["wide"]: (c["pg"], c["crop"]) for c in cands if c["wide"] and seen.get(c["key"]) == "printed"}
        if again:
            seen.update(_pictures(again, work))
    issues, left_out, verdicts = [], set(), []
    for c in cands:
        v = seen.get(c["key"], "not asked")
        vw = seen.get(c["wide"]) if c["wide"] else None
        verdicts.append({k: x for k, x in c.items() if k not in ("key", "wide", "crop", "pg")} |
                        {"verdict": v, "verdict_with_picture": vw})
        if v == "printed" and vw == "logo":
            stats["body blocks: printed, a picture beside (open issues)"] += 1
            issues.append({"kind": "body block: a picture or printed text, not settled", "page": c["page"],
                           "block": c["block"], "type": c["type"], "text": c["text"],
                           "why": "jev: printed text on its own box, a picture with the picture beside it in the crop "
                                  "(a badge's text beside its icon, or a heading beside an emblem); written"})
            continue
        if v == "printed":
            continue
        if v != "logo":
            stats["body blocks: picture or printed text not settled (jev)"] += 1
            issues.append({"kind": "body block: a picture or printed text, not settled", "page": c["page"],
                           "block": c["block"], "type": c["type"], "text": c["text"], "why": f"jev: {v}"})
            continue
        cur = DR.locate(md, c["text"]) if len(c["text"]) >= 3 else None
        s = md.find(cur) if cur else -1
        e = s + len(cur) if cur else -1
        whole = cur and (s == 0 or md[max(0, s - 2):s] == "\n\n" or md[s - 1:s] == "\n") and md[e:e + 1] in ("\n", "")
        if not whole:
            stats["badges not found once as a paragraph, written as read (open issues)"] += 1
            issues.append({"kind": "logo or badge written as text", "page": c["page"], "block": c["block"],
                           "type": c["type"], "text": c["text"],
                           "why": "jev sees a picture here; its text is not found once as a paragraph of its own in "
                                  "full.md, so it was not taken out"})
            continue
        stats["badges typed as body text (jev), left out"] += 1
        left_out.add((c["page"], str(c["block"])))
        if apply:
            md = md[:s] + md[e:].lstrip("\n") if s == 0 else md[:s].rstrip("\n") + "\n\n" + md[e:].lstrip("\n")
    return md, dict(stats), issues, left_out, verdicts


def add(pdf, mdir, md, no_layer_pages=(), work=None):
    pdf = pymupdf.open(pdf) if not isinstance(pdf, pymupdf.Document) else pdf
    pages = MR.pages(mdir)
    md_alnum = _alnum(md)
    paras = collections.Counter(_alnum(p) for p in re.split(r"\n\s*\n", md))
    # the running text's own blocks hold their occurrences: a margin block is 'in the text' only by the ones left over
    # (11-03, PTA-10: the heading 'Article' of page 2 counted for the running head 'Article' of page 1, which was left
    # out)
    body = [_alnum(b.get("content") or "") for pg in pages for _, b in pages[pg] if b["type"] not in MARGIN]
    used = collections.Counter()
    for p in body:
        if p:
            used["p", p] += 1

    def already(text):
        """the reader wrote this block into the running text: a paragraph of its own, or (four words or more) inside
        one in other markup (11-02, PTA-09: the affiliation footnote of page 1 with a link). Each occurrence stands for
        one block: a running head printed on every page is not 'in the text' because a citation names the journal, and
        a logo read 'll' is no word of the text (11-02, PTA-05: the CellPress head of the odd pages was left out)"""
        k = _alnum(text)
        if k and paras[k] > used["p", k]:
            used["p", k] += 1
            return True
        if k and len(text.split()) >= 4 and md_alnum.count(k) > used["s", k] + sum(p.count(k) for p in body):
            used["s", k] += 1
            return True
        return False
    lines, issues, stats, drawn, ask, asked = [], [], collections.Counter(), {}, [], {}
    for pg in sorted(pages):
        for bi, b in pages[pg]:
            if b["type"] not in MARGIN:
                continue
            text = (b.get("content") or "").strip()
            if not text:
                continue
            stats[b["type"]] += 1
            if already(text):
                stats["already in text"] += 1
                continue
            item = {"line": f"- p{pg} {NAMES[b['type']]}: {WS.sub(' ', text)}", "page": pg, "block": bi,
                    "type": b["type"], "text": text}
            if pg in no_layer_pages or not b.get("bbox"):
                stats["unverified (no text layer)"] += 1
                ask.append((item, None))
                continue
            lay = layer_tokens(pdf, pg, b["bbox"])
            item["layer"] = " ".join(lay)[:500]
            # printed characters on both sides: markdown escapes and tags of the block dropped, spacing ignored
            # (letter-spaced running heads split words differently on the layer); a link printed as its address
            # once ('[https://doi.org/…](https://doi.org/…)', 11-03 PTA-05 and PTA-10: taken for a badge)
            shown = LINK.sub(r"\1", text)
            lc = "".join(c for w in lay for ch in w for c in DR._norm_char(ch))
            bc = "".join(c for c, _ in DR.plain_map(shown))
            page = LY.page(pdf, pg - 1)
            box = pymupdf.Rect(b["bbox"][0] * page.rect.width, b["bbox"][1] * page.rect.height,
                               b["bbox"][2] * page.rect.width, b["bbox"][3] * page.rect.height) * page.derotation_matrix
            if pg not in drawn:
                drawn[pg] = page.get_cdrawings()
            # 11-18, PTA-129 MOESM1: page numbers '1 2' and '1 7' were judged equal to the layers '12' and '17' (_splits_word)
            item["equal"] = (lc == bc and not _splits_word(lay, shown)) or _same_words(lay, shown)
            # the layer does not confirm it: other characters in the box (10-29: the CellPress logo holds only 'll'),
            # or glyphs drawn as curves beside the layer words there (11-03: 'Ce' and 'Press' around a layer 'll')
            if not item["equal"] or _outlined(page, box, drawn[pg]):
                place = (b["type"], round(box.x0 / 10), round(box.y0 / 10))
                item["key"] = (text, place)
                asked.setdefault(item["key"], (page, box))
            ask.append((item, item.get("key")))
    seen, left_out = {}, set()
    if asked and work is not None:
        Path(work).mkdir(parents=True, exist_ok=True)
        seen = _pictures(asked, work)
    for item, key in ask:
        v = seen.get(key) if key else None
        if v == "logo":
            stats["logos and badges (jev), left out"] += 1
            left_out.add((item["page"], str(item["block"])))
            continue
        stats["written"] += 1
        lines.append(item["line"])
        if "layer" not in item:
            continue
        if key and v != "printed":
            stats["picture or printed text not settled (jev)"] += 1
            issues.append({"kind": "margin block: a picture or printed text, not settled", "page": item["page"],
                           "block": item["block"], "type": item["type"], "text": item["text"],
                           "layer": item["layer"], "why": f"jev: {v or 'not asked'}"})
        elif item["equal"]:
            stats["equal to the text layer"] += 1
        else:
            stats["differs from the text layer"] += 1
            issues.append({"kind": "margin text differs from the text layer", "page": item["page"],
                           "block": item["block"], "type": item["type"], "text": item["text"], "layer": item["layer"]})
    # the same margin text differing the same way on many pages is one finding (a running head or logo)
    grouped = {}
    for i in issues:
        g = grouped.setdefault((i["kind"], i["type"], i["text"], i["layer"]), {**i, "pages": []})
        g["pages"].append(i["page"])
    issues = [{k: v for k, v in g.items() if k not in ("page", "block")} for g in grouped.values()]
    if lines:
        md = md.rstrip("\n") + "\n\n## Page headers, footers and page numbers\n\n" + "\n".join(lines) + "\n"
    return md, dict(stats), issues, left_out
