"""mineru_plus parse: one PDF in, one output directory out.

  out/profile.json            counts read from the PDF per page (words, images, unusual glyphs)
  out/readers/mineru/         primary reader output, untouched (primary reading)
  out/readers/oxr/            OXR output, untouched (independent visual reading)
  out/full.md                 the parse: primary reading, figure transcriptions moved out, settled disagreements written in
  out/figures.json            the figures and charts the reader found: page, box, image; their text is not read (a
                              picture's text: the reader's transcriptions are taken out of full.md and not kept)
  out/positions.json          where full.md is printed: page and word boxes for each passage (positions.py; look up a
                              quote with python -m mineru_plus.positions OUT_DIR "quote")
  out/checks/                 disagreements of the two readings with their route, verdict and plan; jev requests
  out/issues.json             what the run could not settle, for the calling agent
  out/report.json, report.md  the quality statement of this run
"""
import argparse, collections, difflib, json, re, shutil, subprocess, sys, tempfile, time, threading
import pymupdf
from pathlib import Path
from . import profile as PR, repair as RP, margins as MG, positions as PS, marks as MK
from .readers import mineru as MR, oxr as OX
from .check import colorder as CO
from .check import unread as UR, dropped as DR, reflow as RF, table_layer as TL, omissions as OM, two_readings as TR, resolve as RS, coverage as CV, tables as TB, equations as EQ
from . import layer as LY, sections as SC, backends, config, source as SRC, linenums as LN
from .check import linebreak as LB, respace as RSP, punct as PU, judge_cache as JC, accents as AC, confirm as CF
from .check import grade as GR, roi as RI, mathrender as MRN, spelling as SP

VERSION = "0.5.19"
SOURCE_SHARE_MIN = 0.5
DETAILS = re.compile(r"<details>.*?</details>\n*", re.S)   # how MinerU's markdown wraps a figure transcription
TOKEN = re.compile(r"[A-Za-z0-9]+(?:[.,][0-9]+)*")
WS = re.compile(r"\s+")
MERMAID_LABEL = re.compile(r'"([^"]*)"')
MEASURED_WITH = {   # the setup the CALIBRATION numbers were measured with (10-28 and 10-29), per role
    "primary_reader": {"backend": "gateway", "tool": "mineru", "tier": "advanced"},    # MinerU 4.0.12, V1 API
    "second_reader": {"backend": "gateway", "tool": "oxr"},
    "decision_judge": {"backend": "gateway", "model": "d3-ultra"},                    # jev
    "page_judge": {"backend": "agy", "model": "gemini-3.8-flash-high"},                # through the agy CLI
}
CALIBRATION = {   # tool-level measurements behind the checks; per-document numbers are in "checks"
    "readers independent of the text layer (10-28, planted hidden layer, 73 numbers)":
        "MinerU advanced copies the layer on born-digital pages (48 layer / 0 image in text blocks); OXR reads the image (51 / 0)",
    "character check recall (10-28, 216 planted text-layer errors on 18 pages of 9 papers)":
        "in compared text 191 surfaced as disagreements but 3; jev chose the printed side for 182, 0 wrong; headers, footers, "
        "page numbers, equations not compared (12). Only errors on the layer side were planted, so this does not measure "
        "pages that print a typo",
    "character judge (10-28, 106 items: 34 printed typos with an ordinary layer, 12 real, 60 planted layer errors)":
        "Gemini on numbered sheets of tight crops, both option orders: 0 wrong among decided; undecided 9/34, 4/12, 5/60 "
        "(undecided items are open issues with their crop). jev and deepseek-flash chose the corrected spelling of "
        "printed typos in 25-40% of decided cases and are not used for characters",
    "jev first for characters (10-29, 31 documents, 325 character items)":
        "jev asked per reading whether the crop prints exactly it decided 104; where Gemini (0.3.0) had decided the same "
        "item, 84 of 86 agree; the 2 others are printed spellings jev took for the common one ('Interpetation', "
        "'biomedcentral'), so a letters-only difference jev settles against the text layer goes to Gemini",
    "crops for the character judges (10-30, 396 passages of 37 papers)": "each crop is checked by jev to show the "
        "two words before, the disputed part and the two words after, whole, before any judge sees it; 380 passed "
        "(363 at once, 17 after widening or on the side in the same block); the 16 that did not were inspected: "
        "8 symbols the page does not print or text in figures and logos, 3 with their context in another block, 3 crops "
        "cut or misplaced, 2 crops that do show the passage (jev wrong). Of 26 "
        "crops passed that an earlier, stricter check had refused, 25 show the passage, 1 shows the same words in the "
        "next reference entry",
    "second reader (10-29, 203 planted errors on 9 papers)": "OXR found 187, MiniCPM-OCR 186, both together 188: one "
        "second reader is enough; jev alone on lines (no second reader) rejected 36% of correct lines, so one is needed",
    "dropped content (10-29, 9 papers)": "jev on red-box crops 'prints exactly «layer words»': 101 findings labelled on "
        "the page, 95 decided, 3 wrong; written only where the primary's own characters around place it (49 written, "
        "checked on crops; one wrong, a fraction's denominator written into the next line, led to the same-line rule)",
    "inline formulas (10-29, 31 documents)": "MinerU reads inline $...$ from the image even on born-digital pages: "
        "30 misread formulas ('pm' for 'µm', 'ANN' for 'ANC', 'M×ED' for 'MIXED', 'I56' for '156', 'X^2' for a printed "
        "'χ2') retyped from the layer with raised and lowered glyphs as <sup>/<sub>, only where every difference inside "
        "is a printed finding; doubtful ones checked on the page, all right. Stacked scripts, fractions and roots are "
        "not retyped",
    "reading order (10-29, 9 papers, about 120 pages checked on page images)": "block order wrong at 2 places, both at "
        "figures (a caption split over two columns; body text typed as a figure note); sentences cut by page or column "
        "breaks, with floats between, joined by jev: of 240 joins in 31 documents the 44 with an upper-case "
        "continuation all right, 25 sampled lower-case ones all right; one wrong join (a heading typed as text) led to "
        "the rule that only a paragraph skips blocks",
    "reading order against the page layout (11-27, 63 documents, 571 pages compared)": "3 blocks flagged, each a "
        "fault of full.md on the page image (a link in the wrong paragraph, 2 badges written as text); of 400 "
        "misplacements seeded into those pages 369 flagged (90 of 101 across columns)",
    "OXR (10-28)": "OXR itself corrects about half of printed letter typos and turns middle dots into periods; where both "
                   "readings agree on a corrected form nothing is flagged",
    "line-break spelling (10-28, 110 items labelled by document usage)": "jev decided 109, 108 right",
    "text-layer coverage, equations (10-28, 9 papers)":
        "coverage found the dropped italic journal names in page footers (2 papers); 8 display equations all agree "
        "with OXR after canonical LaTeX. 10-29, 31 documents: 29 display equations (pathology papers have few), 18 "
        "equal OXR, 1 differed by a tag only, 10 figure labels OXR did not read; rendering both readings for a visual "
        "judge was not built for so few",
    "tables (10-29, 87 tables of 31 documents on pages with a text layer)":
        "MinerU's cells aligned to the layer's characters (99.4% in content-stream order); differences were look-alikes "
        "(533: ✘ written ×, ✔ ✓, – -, · .), a cell's lines glued (206), 3 misread words ('tisse'); jev took MinerU's "
        "'tisse' for printed, so OXR's table decides first. Cell swaps planted in 84 tables (168, a cell with its right or lower neighbour) found 161. "
        "The earlier comparison of structure with OXR was mostly noise (OXR splits multi-line cells; 'F 1' vs 'F1')",
    "real-page edits (10-28, 31 documents: 9 papers, 15 supplements, 7 new papers incl. a 6-page scan)":
        "47 character edits checked on the page image: all right after two rules taken from Gemini's errors "
        "(I/l and O/0 are not judged: same glyph in sans-serif; runs of one repeated character, '3200003', are decided "
        "by the text layer: Gemini miscounted in both orders); 200 line-break spellings, one partial ('dual- and')",
    "omissions (10-28, same 31 documents)":
        "10 runs the text layer and OXR both have between the same three neighbours on each side and the primary "
        "dropped ('vs', compound hyphens, a period, an em dash); requiring only the two anchors let one wrong run in "
        "on a page whose layer runs in another order",
    "text-layer coverage (10-28, 9 papers, 180 findings checked by hand)":
        "about two thirds are content the primary dropped (journal names in footers, citation superscripts, a rotated "
        "table caption, 'vs', brackets inside formulas); the rest are pages whose layer is wrong (font maps such as "
        "'0:05' for 0.05, radical glyphs), which coverage cannot tell apart",
}


TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _not_prose(para):
    """a markdown paragraph of a display equation, a table (with its '| --- |' rule: a sentence may open with '|x|'),
    a figure or code"""
    p = para.strip()
    lines = [l for l in p.split("\n") if l.strip()]
    table = len(lines) >= 2 and all(l.lstrip().startswith("|") for l in lines) and bool(TABLE_RULE.match(lines[1]))
    return p.startswith(("$$", "![", "<table", "<html", "```")) or table


def _settled_later(md, subs, issues, md0=""):
    """open disagreements a later step settled: full.md now prints OXR's reading between the same neighbours and no
    longer the primary's. md0: the reader's markdown before any step wrote into it"""
    T, P, S = [], [], {}
    as_read = {p.strip() for p in md0.split("\n\n")}
    for k, para in enumerate(md.split("\n\n")):
        toks = [m.group(0) for m in TR.TOK.finditer(TR.printed_map(para)[0])]
        # the paragraphs the comparison reads: prose only (TR.PRIMARY_PROSE), so that the neighbours of a disagreement
        # are found side by side where a display equation, a table or a figure stands between them (11-18, PTA-716 p9:
        # 'temperature T > 0,' then the equation then 'T is optimized' was not found as settled)
        if _not_prose(para):
            # one as the reader wrote it holds none of the primary's prose tokens a later step moved (PTA-716 p9:
            # the equation between the neighbours ends with its own '.')
            S[k] = [] if para.strip() in as_read else toks
            continue
        T += toks; P += [k] * len(toks)
    pos = collections.defaultdict(list)
    for i, t in enumerate(T):
        pos[t].append(i)
    at = lambda q: [i for i in pos.get(q[0], []) if T[i:i + len(q)] == q] if q else []
    has = lambda q: bool(at(q))
    within = lambda q, seq: bool(q) and any(seq[i:i + len(q)] == q for i in range(len(seq) - len(q) + 1))

    def settled_at(q, prim):
        # a place printing OXR's reading whose skipped paragraphs (between its first and last token) do not hold the
        # primary's: the primary's tokens cannot have gone into an equation or table there (review 11-18)
        return any(not any(within(prim, S[k]) for k in range(P[i], P[i + len(q) - 1] + 1) if k in S)
                   for i in at(q))
    by = {s["id"]: s for s in subs}
    keep, n = [], 0
    for x in issues:
        s = by.get(x.get("id")) if x["kind"] == "disagreement" else None
        if s:
            # three neighbours on one side and one on the other: the step that settled it may have changed the
            # other side's neighbours (10-30: a retyped formula ending '0.012).' before a new paragraph)
            ctx = [(s["left"][-3:], s["right"][:1]), (s["left"][-1:], s["right"][:3])]
            if any(settled_at(L + s["oxr_toks"] + R, s["primary_toks"]) for L, R in ctx) and \
                    not any(has(L + s["primary_toks"] + R) for L, R in ctx):
                s["settled_later"] = True; n += 1
                continue
        keep.append(x)
    return keep, n


def _printed_share(pdf, fig):
    """Tokens of a transcription that are printed in the text layer inside the figure box (bbox is page-normalised)."""
    pg = LY.page(pdf, fig["page"] - 1)
    x0, y0, x1, y1 = fig["bbox"]
    W, H = pg.rect.width, pg.rect.height
    words = LY.words(pg, pymupdf.Rect(x0 * W, y0 * H, x1 * W, y1 * H))
    layer = {}
    for w in words:
        for t in TOKEN.findall(w[4]):
            layer[t] = layer.get(t, 0) + 1
    text = fig["text"]
    if text.lstrip().startswith("```mermaid"):      # only the quoted labels are content; node ids and arrows are syntax
        text = " ".join(MERMAID_LABEL.findall(text))
    toks = TOKEN.findall(text)
    found = 0
    for t in toks:
        if layer.get(t, 0) > 0:
            layer[t] -= 1
            found += 1
    return {"text_layer_words_in_box": len(words), "tokens": len(toks), "tokens_printed": found}


def substitution_groups(subs):
    """Character disagreements grouped by what changes (layer character -> OXR character). A broken font map
    repeats one substitution across the document (mako: ':' for '.'); a printed typo is a single case. Counts only."""
    groups = collections.defaultdict(list)
    for s in subs:
        if s.get("route") != "characters":
            continue
        a, b = " ".join(s["primary_toks"]), " ".join(s["oxr_toks"])
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if op != "equal":
                groups[(a[i1:i2], b[j1:j2])].append({"id": s["id"], "page": s["page"], "primary": a, "oxr": b,
                                                     "verdict": s.get("verdict")})
    return [{"layer": k[0], "oxr": k[1], "count": len(v), "examples": v[:5]}
            for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))]


def _coverage(pdf, mdir, edits):
    r = CV.check(pdf, mdir, edits)
    issues = []
    for f in r["repeated"]:
        issues.append({"kind": "text layer not in the parse", "repeated_on_pages": f["pages"], "missing": f["missing"],
                       "note": "the same characters missing on every listed page (running header or footer)"})
    for pg in r["pages"]:
        for f in pg["findings"]:
            issues.append({"kind": "text layer not in the parse", "page": pg["page"], **f})
    t = r["totals"]
    return ({**t, "summary": f"{t.get('missing_chars', 0)} text-layer characters missing from their block "
                             f"({len(r['repeated'])} repeated on many pages counted per page), "
                             f"{t.get('outside_words', 0)} layer words in no block, of {t.get('layer_words', 0)} layer words; "
                             f"{t.get('written_as_ascii', 0)} dashes or middle dots written as ASCII look-alikes "
                             f"(line-break hyphens, invisible characters, figure-internal text and repaired characters excluded)"},
            issues)


def _tables(pdf, mdir, odir, out, done):
    """tables the text layer did not check (pages without a layer, or no layer words in the box): MinerU against OXR"""
    res = [t for t in TB.check(pdf, mdir, odir) if (t["page"], t["block"]) not in done]
    doc = pymupdf.open(pdf)
    (out / "checks" / "crops").mkdir(parents=True, exist_ok=True)
    issues, chars_ok, struct_ok, alike = [], 0, 0, 0
    for t in res:
        L, O = t["layer"], t["oxr"]
        bad_chars = bool(L and L["chars_mineru_not_on_layer"])
        bad_struct = bool(O and O["diffs"])
        chars_ok += bool(L) and not bad_chars
        struct_ok += bool(O) and not bad_struct
        # a table with no layer words that OXR reads cell for cell alike is settled as prose on such a page is, by
        # the two readings, and counted as such; it was an issue for having no layer (11-03, PTA-12 supplements:
        # 24 such tables, every cell checked against the page by L1-3, none wrong)
        if L is None and O and not bad_struct:
            alike += 1
            continue
        if not (bad_chars or bad_struct or L is None or O is None):
            continue
        pg = LY.page(doc, t["page"] - 1); W, H = pg.rect.width, pg.rect.height; b = t["bbox"]
        crop = out / "checks" / "crops" / f"table_p{t['page']}_b{t['block']}.png"
        pg.get_pixmap(dpi=150, clip=pymupdf.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H)).save(str(crop))   # displayed page
        # what was and was not compared, in words (11-18 arbitration: an issue whose fields held nothing compared was
        # read as '0 cells differ')
        found = []
        if L is None:
            found.append("no text-layer words in the table's box: its characters are not checked against the layer")
        elif bad_chars:
            found.append(f"characters of the table not on the text layer: {L['chars_mineru_not_on_layer']}")
        if O is None:
            found.append("the second reader read no table here: rows and cells not compared")
        elif bad_struct:
            shape = (f"the second reader has {O['rows'][1]} rows and {O['cols'][1]} columns, MinerU {O['rows'][0]} and "
                     f"{O['cols'][0]}; " if (O["rows"][0], O["cols"][0]) != (O["rows"][1], O["cols"][1]) else "")
            found.append(shape + f"{len(O['diffs'])} rows or cells differ from the second reader's")
        if L is None and O is None:
            found.append("nothing in this table was compared: every cell is to be checked on the page")
        issues.append({"kind": "table", "page": t["page"], "block": t["block"], "crop": str(crop),
                       "found": "; ".join(found),
                       "characters_not_on_layer": L["chars_mineru_not_on_layer"] if L else "no text layer in the box",
                       "layer_characters_missing": L["chars_layer_not_in_mineru"] if L else None,
                       "structure_vs_oxr": (O["diffs"][:40] if O else "no OXR table matched"),
                       "shape_mineru_oxr": ({"rows": O["rows"], "cols": O["cols"]} if O else None)})
    (out / "checks" / "tables_oxr.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    return ({"tables": len(res), "structure_equal_oxr": struct_ok, "no_layer_read_alike": alike,
             "summary": f"{len(res)} tables without text-layer words in their box: rows and cells equal OXR in "
                        f"{struct_ok} ({alike} with no layer in the box, settled by the two readings alone); "
                        f"the rest are open issues with a crop"}, issues)


def _equations(pdf, mdir, odir, layer_pages):
    res = EQ.check(mdir, odir, pdf, layer_pages)
    issues = [{"kind": "display equation", **e} for e in res if e["status"] != "same"]
    same = sum(e["status"] == "same" for e in res)
    lay = sum(bool(e.get("layer_letters_and_digits_equal")) for e in issues)
    return ({"equations": len(res), "same_as_oxr": same, "open_with_layer_letters_equal": lay,
             "summary": f"{same}/{len(res)} display equations equal OXR's LaTeX after canonical spelling; "
                        f"{len(issues)} open ({lay} of them with the letters and digits of the text layer in their "
                        f"box, a hint only)"}, issues)


def _move_figures(pdf, rdir, md):
    """Move out of the running text only what the reader declares as a figure body (middle_json); a <details>
    region it does not declare stays in full.md and is reported."""
    figs = MR.figure_bodies(rdir)
    doc = pymupdf.open(pdf)
    for f in figs:
        f.update(_printed_share(doc, f))
        f["in_markdown"] = False
    undeclared = []

    def take(m):
        region = WS.sub(" ", m.group(0))
        for f in figs:
            if f["transcribed"] and not f["in_markdown"] and WS.sub(" ", f["text"]).strip() in region:
                f["in_markdown"] = True
                return ""
        undeclared.append(m.group(0)[:2000])
        return m.group(0)
    return DETAILS.sub(take, md), figs, undeclared


def parse(pdf, out, sources=(), same_version=False):    # same_version: no effect since 0.5.17
    """the PDF is read from a local copy: on a mounted Windows drive every page's text extraction goes back to the
    file (10-29: a mounted Windows drive, 27 pages: 14.7 s to extract all words against 0.2 s from the local disk; 527 of a run's
    820 s were text extraction)"""
    src = Path(pdf).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="mineru_plus_"))
    try:
        shutil.copyfile(src, tmp / src.name)
        return _parse(tmp / src.name, out, src, SRC.load(sources))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _blank_glyph_issues(pdf, mdir, layer_pages):
    doc, pages, issues = pymupdf.open(pdf), MR.pages(mdir), []
    for pg_no in sorted(layer_pages):
        if pg_no not in pages:
            continue
        pg = LY.page(doc, pg_no - 1)
        rects = LY.blank_glyphs(pg)
        if not rects:
            continue
        units = [(uid, t, p) for uid, t, p in MR.units(pages[pg_no]) if p.get("bbox")]
        hit = set()
        for r in rects:
            r = r * pg.rotation_matrix
            c = ((r.x0 + r.x1) / 2 / pg.rect.width, (r.y0 + r.y1) / 2 / pg.rect.height)
            for uid, t, p in units:
                x0, y0, x1, y1 = p["bbox"]
                if x0 <= c[0] <= x1 and y0 <= c[1] <= y1 and uid not in hit:
                    hit.add(uid)
                    issues.append({"kind": "text layer without characters", "page": pg_no, "block": uid,
                                   "block_type": t, "text": (p.get("content") or "")[:300],
                                   "why": "a math font's glyphs are spaces in the layer; the reading copied the gaps: "
                                          "retype from the page"})
    return issues


def _parse(pdf, out, src, source=None):
    pdf, out = Path(pdf), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    timing, mark = {}, [t0]

    def lap(name):                       # wall seconds per stage, in report.json (11-23: a slower batch could not
        now = time.time()                # be traced to a stage, report.json had the total only)
        timing[name] = round(now - mark[0], 1); mark[0] = now
    prof = PR.profile(pdf)
    (out / "profile.json").write_text(json.dumps(prof, indent=1))

    mdir, odir = out / "readers" / "mineru", out / "readers" / "oxr"
    metas, errs = {}, {}

    def go(name, f):
        try:
            metas[name] = f()
        except Exception as e:   # a failed reader is reported, not hidden
            errs[name] = repr(e)[:500]
    th = [threading.Thread(target=go, args=("mineru", lambda: MR.read(pdf, mdir))),
          threading.Thread(target=go, args=("oxr", lambda: OX.read(pdf, odir)))]
    [t.start() for t in th]; [t.join() for t in th]
    if "mineru" in errs:
        raise RuntimeError("primary reader failed: " + errs["mineru"])
    lap("readers")

    # line numbers in a page margin: out of the running text, one side note per page (linenums.py)
    lnst, lni = LN.apply(pdf, mdir)
    md0, figs, undeclared = _move_figures(pdf, mdir, MR.markdown(mdir))
    issues = [{"kind": "undeclared <details> left in text", "text": u} for u in undeclared] + lni
    checks, unchecked = {}, []
    if lnst:
        checks["line numbers"] = {**lnst, "summary": f"{lnst.get('line numbers', 0)} line numbers in the margin of "
                                  f"{lnst.get('pages with line numbers', 0)} pages written as side notes; "
                                  f"{lnst.get('numbers taken out of the text', 0)} taken out of the running text the "
                                  f"reader had put them in, {sum(len(i['numbers']) for i in lni)} left there (open issues)"}
    md, edits = md0, []
    oxr_ok = "oxr" not in errs
    if not oxr_ok:
        unchecked.append("characters: the second reader failed (" + errs["oxr"] + "); the text is the primary reading as is")
        # the checks against the text layer do not need a second reading and still run (11-02, PTA-12: OXR failed
        # on the main paper and dropped content, broken sentences and tables were then not checked at all)
        issues.append({"kind": "second reader failed", "detail": errs["oxr"], "why": "characters not compared with a "
                       "second reading, display equations and tables without a text layer not compared at all; the "
                       "checks against the text layer ran"})
    oxp = OX.pages(odir) if oxr_ok else None
    if oxr_ok:
        dollars = TR.settle_dollars(mdir, odir, out / "checks" / "dollars")
        stats, subs, unread = TR.compare(mdir, odir)
    else:
        stats, subs, unread = dict.fromkeys(("pages", "tokens", "equal", "only_primary", "only_oxr",
                                             "found_elsewhere_in_oxr"), 0), [], []
    lb_subs, unread = UR.linebreak_subs(pdf, mdir, unread)     # split words the alignment left unpaired
    subs += lb_subs
    subs += LB.agreed_splits(pdf, mdir, subs, source)          # split words both readers spell alike
    layer_pages = set(MR.pages(mdir)) - set(prof["pages_without_text_layer"])
    om = OM.find(pdf, mdir, odir) if oxr_ok else []
    subs = [s for s in subs if not any(OM.overlaps(o, s) for o in om)] + om
    subs = RS.settle(pdf, subs, out / "checks", source, LB.reference_boxes(mdir))
    md, edits, open_items = RP.apply(md0, MR.pages(mdir), subs)
    lap("two readings")
    # words the primary broke with spaces, joined where the page's layer has the word and never its pieces in a row
    # (check/respace.py); their pieces are no longer text only the primary read
    md, sedits, sissues, joined, scount = RSP.apply(pdf, mdir, md, layer_pages, oxp,
                                                    {(s["page"], s["primary"]) for s in subs if s.get("route") == "spacing"})
    edits += sedits
    issues += sissues
    unread = [r for r in unread if not RSP.covers(r, joined)]
    checks["respace"] = {**scount, "summary": f"{scount.get('words joined', 0)} words the primary broke with spaces "
                                               f"joined where the text layer and OXR have the word"}
    # text-layer content the primary dropped or changed, judged by jev and written back (check/dropped.py)
    found = DR.judge(DR.find(pdf, mdir, out / "checks" / "dropped", md), out / "checks" / "dropped")
    md, dedits, dissues, dcount = DR.apply(md, MR.pages(mdir), found, oxp, out / "checks" / "dropped")
    edits += dedits
    issues += dissues
    (out / "checks" / "dropped.json").write_text(json.dumps(found, ensure_ascii=False, indent=1))
    checks["dropped"] = {**dcount, "summary": f"{len(found)} places where the text layer has characters the primary lacks: "
                          f"jev reads the layer's form on the page at {dcount.get('printed', 0)} "
                          f"({dcount.get('written', 0)} written, {dcount.get('formulas retyped from the layer', 0)} of them "
                          f"inline formulas the primary misread, retyped from the layer), not at "
                          f"{dcount.get('not printed', 0)} (the layer is wrong there), "
                          f"{dcount.get('undecided', 0)} undecided"}
    lap("text layer")
    # sentences a page or column break cuts, with floats between the halves (check/reflow.py)
    found_r = RF.judge(RF.find(mdir, md), out / "checks" / "reflow")
    md, redits, rissues, rcount = RF.apply(md, found_r)
    edits += redits
    issues += rissues
    (out / "checks" / "reflow.json").write_text(json.dumps(found_r, ensure_ascii=False, indent=1, default=dict))
    checks["reflow"] = {**rcount, "summary": f"{len(found_r)} paragraphs end mid-sentence before the next text block: "
                         f"{rcount.get('joined', 0)} joined with their continuation ({rcount.get('floats moved', 0)} "
                         f"with figures, tables or footnotes moved after the paragraph); {rcount.get('new', 0)} not continued by "
                         f"the next block ({rcount.get('next block starts a new sentence', 0)} of them because it starts a "
                         f"new sentence: a heading or author line typed as text), {rcount.get('undecided', 0)} undecided; "
                         f"{len(rissues)} open issues"}
    lap("reflow")
    # tables against the text layer, cell by cell (check/table_layer.py)
    found_t = TL.judge(pdf, TL.find(pdf, mdir, layer_pages), out / "checks" / "tables", oxp)
    md, tedits, tissues, tcount = TL.apply(md, mdir, found_t)
    edits += tedits
    issues += tissues
    (out / "checks" / "table_layer.json").write_text(json.dumps(found_t, ensure_ascii=False, indent=1, default=str))
    checks["tables"] = {**tcount, "summary": f"{len(found_t)} tables checked against the text layer cell by cell: "
                        f"{tcount.get('look-alike characters', 0)} look-alike characters and "
                        f"{tcount.get('spaces between glued words', 0)} spaces between a cell's glued lines written from the "
                        f"layer, {sum(v for k, v in tcount.items() if k.startswith('cells rewritten'))} cells rewritten "
                        f"(OXR or jev settled the layer's reading); {tcount.get('tables equal the layer (after fixes)', 0)} "
                        f"tables equal the layer, {tcount.get('tables with open cells', 0)} with open cells"}
    # a punctuation mark the parse has twice, the page once (check/punct.py)
    found_p = PU.judge(pdf, PU.find(md))
    md, pedits, pissues, pcount = PU.apply(md, found_p)
    edits += pedits
    issues += pissues
    checks["punctuation"] = {**pcount, "summary": f"{len(found_p)} places where the parse has a punctuation mark twice "
                             f"(around a formula or in prose): {pcount['once']} printed once by the text layer, the "
                             f"copy deleted; {pcount['twice']} printed twice, kept; {pcount['not in the layer']} not "
                             f"found in the layer, open issues"}
    # accents the reading's formulas have that the text layer does not print (check/accents.py): open issues
    aissues, acount = AC.check(pdf, mdir, md, out / "checks" / "accents")
    issues += aissues
    checks["accents"] = {**acount, "summary": f"{acount['blocks with accents in formulas']} blocks with accents in their "
                         f"formulas and text-layer words: {acount['raised']} with more accents than their text layer "
                         f"prints, open issues"}
    # words full.md spells otherwise than the text layer prints them (check/spelling.py): a reader's correction or
    # misread both readers can share; issues with the page's letters and the source's, edits back where both agree
    md, spedits, spissues, spcount = SP.apply(pymupdf.open(pdf), md, source)
    edits += spedits
    issues += spissues
    checks["spelling"] = {**spcount, "summary": f"{spcount.get('differences', 0)} words full.md spells otherwise than "
                          f"the text layer prints them, outside formulas: {spcount.get('written', 0)} written back to the "
                          f"page's spelling (the layer and the source agree), the rest open issues "
                          f"({spcount.get('with a suggested edit', 0)} with the edit back as a suggestion)"}
    # text only the primary read: jev on the layer-placed words (check/unread.py)
    # check-box marks drawn as images (marks.py): the 'x' a reader kept for some of them is that mark, written whole in
    # the closing section, not text only the primary read
    marked = MK.find(pdf)
    mark_pages = {f["page"] for f in marked}
    unread = [r for r in unread if not (r["page"] in mark_pages and r["text"].strip() in ("x", "X", "×", "✘", "✗"))]
    # formulas whose glyphs the layer has as spaces: the reader copied the gaps (layer.blank_glyphs)
    issues += _blank_glyph_issues(pdf, mdir, layer_pages)
    runs_u, uissues, ucount = UR.check(pdf, mdir, unread, layer_pages, out / "checks" / "unread")
    issues += uissues
    (out / "checks" / "unread.json").write_text(json.dumps(runs_u, ensure_ascii=False, indent=1))
    checks["unread"] = {**ucount, "found_elsewhere_in_oxr": stats["found_elsewhere_in_oxr"],
                        "summary": f"{stats['found_elsewhere_in_oxr']} primary tokens OXR read elsewhere on the page "
                                   f"(another order or a table); {ucount.get('tokens', 0)} tokens with letters or "
                                   f"digits in {ucount.get('runs', 0)} runs OXR did not read: jev reads them in the "
                                   f"page at {ucount.get('printed', 0)} runs ({ucount.get('tokens printed', 0)} tokens), "
                                   f"reads something else at {ucount.get('not printed', 0)}, undecided "
                                   f"{ucount.get('undecided', 0)}; {ucount.get('printed in the figure', 0)} "
                                   f"found by jev in the figure they caption (the figure is a picture); not placed by the text "
                                   f"layer {ucount.get('not placed by the text layer', 0)}, on pages without a layer "
                                   f"{ucount.get('page without a text layer', 0)} (those jev does not confirm, the "
                                   f"undecided and the unplaced are open issues with their crops)"}
    acc = RP.accept(md0, md, edits)
    if not acc["passed"]:          # an edit changed more than it declared: keep the unrepaired text
        issues.append({"kind": "repair rejected by acceptance", "detail": acc})
        md, edits = md0, []
    (out / "checks" / "disagreements.json").write_text(json.dumps(subs, ensure_ascii=False, indent=1))
    (out / "edits.json").write_text(json.dumps(edits, ensure_ascii=False, indent=1))
    # the same list where versions before 0.5.18 wrote it: the paper line's comparison scripts (l1_tools, 11-05) read
    # checks/edits.json and would find no edits, without an error (checks/ is not promised; kept so they do not mislead)
    (out / "checks" / "edits.json").write_text(json.dumps(edits, ensure_ascii=False, indent=1))
    lap("tables and later checks")
    groups = substitution_groups(subs)
    (out / "checks" / "substitutions.json").write_text(json.dumps(groups, ensure_ascii=False, indent=1))
    issues += [{"kind": "disagreement", **x} for x in open_items]
    cnt = lambda pred: sum(1 for s in subs if pred(s))
    lb = [s for s in subs if s.get("route") == "line-break hyphen"]
    ch = [s for s in subs if s.get("route") == "characters"]
    verdicts = {}
    for s in ch:
        verdicts[s.get("verdict")] = verdicts.get(s.get("verdict"), 0) + 1
    checks["characters"] = {
        "compared": {"pages": stats["pages"], "primary_tokens": stats["tokens"], "agreeing_tokens": stats["equal"],
                     "only_in_primary": stats["only_primary"], "only_in_oxr": stats["only_oxr"]},
        "disagreements_by_kind": dict(collections.Counter(s["kind"] for s in subs)),
        "disagreements": {"form only (spacing, markup, OXR flattening, reading order)": cnt(lambda s: s["route"] == "form only"),
                          "line-break hyphen": len(lb), "characters": len(ch)},
        "line_break": {"by document usage": cnt(lambda s: s.get("by") == "document usage"),
                       "by jev spelling": cnt(lambda s: s.get("by") == "jev spelling"),
                       "primary was wrong": cnt(lambda s: s in lb and s.get("plan") == "edit")},
        "characters_verdicts": verdicts,
        "edits_written": len(edits), "left_open": len(open_items), "acceptance": acc,
        "substitutions_most_repeated": [f"{g['layer']!r}->{g['oxr']!r} x{g['count']}" for g in groups[:8]],
        "summary": f"{stats['equal']}/{stats['tokens']} primary tokens agree with OXR; {len(edits)} corrections written "
                   f"({cnt(lambda s: s in lb and s.get('plan') == 'edit')} line-break spellings), {len(open_items)} left "
                   f"open; acceptance {'passed' if acc['passed'] else 'FAILED'}; "
                   f"{sum(1 for s in subs if s.get('crop_checked') is False)} of "
                   f"{sum(1 for s in subs if 'crop_checked' in s)} passages for the page judges had no crop jev "
                   f"found to show them whole (not judged, open)"}
    if source:
        lbn = cnt(lambda s: s.get("route") == "line-break hyphen" and s.get("by") == "source document")
        chn = cnt(lambda s: s.get("route") == "characters" and s.get("by", "").startswith("source document"))
        found = cnt(lambda s: s.get("source", "").endswith("the source document the other way"))
        against = cnt(lambda s: s.get("source_says") and not s.get("by", "").startswith("source document"))
        share = source.share(SP.prose_keys(md))
        # below this the source is not this paper's text: 37 papers with their own source held 0.75-0.97 (11-20)
        low = share is not None and share < SOURCE_SHARE_MIN
        checks["source"] = {"files": source.names, "line-break words spelled": lbn,
                            "share of the prose in the source": None if share is None else round(share, 3),
                            "of them both readers spelled alike": found, "letter differences settled": chn,
                            "the text layer holds the other reading": against,
                            "summary": f"source document {', '.join(source.names)}: spelled {lbn} line-break words "
                                       f"({found} of them both readers had spelled alike), settled {chn} differences "
                                       f"of letters or digits; at {against} the text layer holds the other reading "
                                       f"(judged on the page as without a source); it holds "
                                       f"{'?' if share is None else f'{share:.0%}'} of the parse's prose"
                                       + (" — too little to be this paper's text: check that the source is this "
                                          "paper, in the PDF's version" if low else "")}
        if low:
            unchecked.append(f"source document {', '.join(source.names)}: holds only {share:.0%} of the parse's "
                             f"prose; it was used as given, check that it is this paper in the PDF's version")
    if not oxr_ok:
        checks["characters"]["summary"] = "not compared (the second reader failed); " + checks["characters"]["summary"]
    unchecked += ["page headers, footers and page numbers: checked against the text layer only (coverage); a "
                  "broken layer there is not caught (OXR output has no headers or footers)",
                  # MinerUPlus#4 (11-30): on the 26 release-check documents no such letter was found; the two readers
                  # and the dropped check catch the other cases (PTA-000570 p10: OXR read the 'j', the page judge took it)
                  "a letter in a formula with stacked scripts that both readers read as the same other letter: caught "
                  "only where the text layer's letter is printed nowhere else in the block",
                  ]
    if oxr_ok:                            # tables without a layer and equations: against OXR's reading
        checks["tables_without_layer"], ti = _tables(pdf, mdir, odir, out, {(t["page"], t["block"]) for t in found_t})
        checks["equations"], ei = _equations(pdf, mdir, odir, layer_pages)
        issues += ti + ei
    if prof["pages_without_text_layer"]:
        unchecked.append(f"pages without a text layer {prof['pages_without_text_layer']}: coverage and table characters "
                         "not checked there; both readers read the image")
    checks["coverage"], ci = _coverage(pdf, mdir, edits)
    if "dropped" in checks:               # block findings were judged one by one there; keep the rest
        ci = [i for i in ci if i.get("block") is None]
    issues += ci
    md = MK.add(md, marked)
    checks["marks"] = {"marked boxes": len(marked), "summary": f"{len(marked)} check boxes holding a mark drawn as an "
                       f"image, written to the closing section with their column and row"}
    md, mst, mi, logos = MG.add(pdf, mdir, md, set(prof["pages_without_text_layer"]), out / "checks" / "margins")
    # badges the reader typed as body text, asked the same way (margins.body_badges; FIG-1)
    md, bst, bi, blogos, _ = MG.body_badges(pdf, mdir, md, out / "checks" / "margins")
    logos |= blogos
    mi += bi
    mst = {**mst, **bst}
    # a logo is a picture: what the primary read in it is no text OXR missed (11-03, PTA-05: a side note 'CellPress')
    issues = [i for i in issues if not (i["kind"] == "text only the primary read" and
                                        (i["page"], str(i.get("block"))) in logos)]
    checks["margins"] = {**mst, "summary": f"{mst.get('written', 0)} page headers, footers, page numbers and side notes the "
                          f"reader left out of its markdown written to the closing section; {mst.get('equal to the text layer', 0)} "
                          f"equal the text layer, {mst.get('differs from the text layer', 0)} differ (open issues), "
                          f"{mst.get('unverified (no text layer)', 0)} on pages without a text layer; "
                          f"{mst.get('logos and badges (jev), left out', 0)} logos and badges left out (jev; a picture's "
                          f"text is not read), {mst.get('picture or printed text not settled (jev)', 0)} not settled (open issues); "
                          f"of {mst.get('short body blocks asked (jev)', 0)} short body blocks asked, "
                          f"{mst.get('badges typed as body text (jev), left out', 0)} badges left out of the running text"}
    issues += mi
    if "characters" in checks:            # disagreements a later step settled (dropped, retyped formulas, tables)
        issues, later = _settled_later(md, subs, issues, md0)
        checks["characters"]["settled_by_later_steps"] = later
        checks["characters"]["left_open"] = lo = sum(i["kind"] == "disagreement" for i in issues)
        checks["characters"]["summary"] += f"; {later} of the open ones settled by later steps, {lo} remain open"
        (out / "checks" / "disagreements.json").write_text(json.dumps(subs, ensure_ascii=False, indent=1))
    md, nt = TR.tidy_math(md)            # numbers and styled words in formulas spelled as printed (rendering unchanged)
    checks["formula_spacing"] = {"formulas": nt, "summary": f"{nt} formulas respelled without the spaces LaTeX ignores "
                                                            "('0 . 0 1 5' as '0.015', '\\mathrm { A U C }' as '\\mathrm{AUC}')"}
    fr = None
    if MRN.available():                  # formulas KaTeX cannot render: errors for certain (check/mathrender.py)
        try:
            fr = MRN.repair(md, MR.pages(mdir), oxp)
        except MRN.KatexError as e:
            unchecked.append(f"formulas: not rendered (KaTeX failed: {e}); a formula that cannot render is not caught")
    else:
        unchecked.append("formulas: not rendered (node or the bundled KaTeX missing); a formula that cannot render "
                         "is not caught")
    if fr:
        md, fcount, fi, fdone = fr
        issues += fi
        checks["formula_render"] = {**fcount, "repairs": fdone, "summary": (
            f"{fcount['rejected by KaTeX']} of {fcount['formulas']} formulas KaTeX cannot render and "
            f"{fcount['stray dollars']} '$' opening no formula: {fcount['scripts braced']} double scripts braced, "
            f"{fcount['left open']} sentences left open (with the second reader's reading where located)")}
    (out / "full.md").write_text(md)
    checks["sections"] = {"sections": SC.write(pdf, md, mdir, out),
                          "summary": "sections.json and quote_index.json in the pdf_parser schema"}
    pc = PS.write(pdf, mdir, md, out, src)
    n = pc["text characters"] or 1
    checks["positions"] = {**pc, "summary": (
        f"positions.json: of {pc['text characters']} characters of full.md (markup left out), "
        f"{pc.get('characters in layer spans', 0) / n:.1%} have the box of the text-layer word that prints them, "
        f"{pc.get('characters in between spans', 0) / n:.1%} the box of the layer text between their aligned neighbours "
        f"(formulas, misread words), {pc.get('characters in block spans', 0) / n:.1%} only the reader's block box; "
        f"{pc['blocks not found in full.md']} of the reader's blocks were not found in full.md")}
    # a picture's text is not read (11-03 文浩: 「我们不读图，不做图片文本的解析」; asked whether the reader's
    # transcriptions of figures go too: 「删」): figures.json keeps where each figure is, not what the reader read in it
    (out / "figures.json").write_text(json.dumps([{k: f.get(k) for k in ("page", "type", "bbox", "image_path",
                                                                           "text_layer_words_in_box")} for f in figs],
                                                 indent=1, ensure_ascii=False))
    lap("formulas and sections")
    # reading order of the running text against the page layout (check/colorder.py, MinerUPlus#2)
    oi, ost = CO.check(mdir, md)
    issues += oi
    checks["reading_order"] = {**ost, "summary": f"{ost.get('pages compared', 0)} pages' text blocks compared with the "
                               f"order their layout fixes: {ost.get('blocks out of layout order', 0)} blocks on "
                               f"{ost.get('pages out of layout order', 0)} pages stand elsewhere in full.md (open issues); "
                               f"{ost.get('blocks not found once in full.md', 0)} blocks not found once in full.md, "
                               f"not compared"}
    unchecked.append("reading order inside one block (lines of two columns the reader merged into one block) and "
                     "pages laid out right to left: not checked")
    lap("reading order")
    # issues a look at the page settles (check/confirm.py): closed where jev and the page judge both see the parse print
    # what the page prints (11-18: of the paper line's issues 3 in 4 were settled 'no change', each by an agent session)
    issues = GR.apply(issues, MR.pages(mdir))           # what a real error there would cost; reported, not acted on
    issues, closed, cst = CF.confirm(out, pdf, issues, out / "checks" / "confirm")
    if closed:
        (out / "checks" / "confirm" / "closed.json").write_text(json.dumps(closed, indent=1, ensure_ascii=False))
    checks["confirm"] = {**cst, "summary": f"{cst['asked']} open issues of the kinds {', '.join(k for k in CF.KINDS if k != CF.DISPLAY)} "
                         f"shown to jev and the page judge with a crop of the page, {cst['display equations read']} "
                         f"display equations written out by the page judge from a crop: {cst['closed']} closed where "
                         f"they saw the parse print what the page prints ({cst['closed by reading']} by reading; "
                         f"checks/confirm/closed.json), {cst['readings attached']} readings attached to issues left "
                         f"open, {cst['left open']} issues left open"}
    # where each issue handed on is: a crop of its place and the stretch of full.md printed there (check/roi.py)
    rst = RI.attach(out, pdf, issues, out / "checks" / "roi")
    checks["roi"] = {**rst, "summary": "issues placed on the page: " + ", ".join(f"{v} by {k}" for k, v in rst.items()
                                                                          if k != "not placed")
                     + f"; {rst.get('not placed', 0)} not placed (roi_missing gives the reason)"}
    (out / "issues.json").write_text(json.dumps(issues, indent=1, ensure_ascii=False))
    lap("confirm and place issues")

    blocks = MR.blocks(mdir)
    types = {}
    for b in blocks:
        types[b["type"]] = types.get(b["type"], 0) + 1
    report = {
        "tool": "mineru_plus", "version": VERSION, "commit": COMMIT, "input": str(src), "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "wall_s": round(time.time() - t0, 1), "timing_s": timing,
        "scope": {"pages": prof["n_pages"], "pages_without_text_layer": prof["pages_without_text_layer"],
                  "blocks_by_type": types},
        "readers": dict(sorted({**metas, **{k: {"failed": v} for k, v in errs.items()}}.items(), key=lambda kv: kv[0] != "mineru")),
        "figures": {"figures": len(figs), "transcriptions_dropped": sum(f["in_markdown"] for f in figs),
                    "figures_without_text_layer": sum(f["text_layer_words_in_box"] == 0 for f in figs)},
        "checks": checks, "backends": backend_report(),
        # the same in every run of this version: not repeated here, printed by `mineru-plus --calibration`
        "calibration": {"version": VERSION, "print": "mineru-plus --calibration"},
        "open_issues": len(issues),
        "open_issues_by_kind": dict(collections.Counter(i["kind"] for i in issues).most_common()),
        "unchecked": unchecked,
        "judge_cache": JC.counts(),       # answers read from the judge cache and asked anew, per judge (入-17)
    }
    (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    (out / "report.md").write_text(render(report))
    return report


def _commit():
    """the git commit the code runs from, '+dirty' with uncommitted changes; None outside a checkout. A rerun is
    traced to its code by this, not by the package version, which changes only with releases (11-05: 13 of the paper
    line's 26 parses could not be traced to a commit). Read once, when the code is loaded (COMMIT below): a process
    that keeps running while the checkout is updated still runs the old code, and must not report the new commit
    (MinerUPlus#3). Only the checkout whose top level is this package's parent counts: an installed copy outside a
    checkout must not report the commit of a repository it happens to sit in."""
    root = Path(__file__).resolve().parent.parent
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True, timeout=10)
        if top.returncode or Path(top.stdout.strip()).resolve() != root:
            return None
        h = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=10)
        if h.returncode:
            return None
        d = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root, capture_output=True,
                           text=True, timeout=10)
        return h.stdout.strip() + ("+dirty" if d.stdout.strip() else "")
    except (OSError, subprocess.SubprocessError):
        return None


COMMIT = _commit()


def backend_report():
    """The backends of this run, per role: name, model, tier or command name (no secret, no path)."""
    return {role: backends.describe(role) for role in config.ROLES}


def _fmt(b):
    if b.get("backend") is None:
        return b.get("note", "not configured")
    parts = [b["note"]] if "note" in b else []
    parts += [f"{k} {v}" for k, v in b.items() if k not in ("backend", "note")]
    return b["backend"] + (f" ({', '.join(parts)})" if parts else "")


def _backend_lines(r):
    measured = "; ".join(f"{role} {_fmt(m)}" for role, m in MEASURED_WITH.items())
    lines = ["## Backends of this run", *[f"- {role}: {_fmt(b)}" for role, b in r["backends"].items()],
             f"Calibration measured with: {measured}."]
    return [*lines, ""]


def render(r):
    s, fg = r["scope"], r["figures"]
    lines = [f"# mineru_plus {r['version']} ({r.get('commit') or 'no commit'}) — {Path(r['input']).name}", "",
             f"{s['pages']} pages" + (f"; no text layer on pages {s['pages_without_text_layer']}"
                                      if s["pages_without_text_layer"] else "; every page has a text layer") + ".",
             "Readers: " + ", ".join(f"{k}" + (" (FAILED)" if "failed" in v else f" ({v.get('version') or 'version not reported'})")
                                     for k, v in r["readers"].items()) + ".",
             f"Figures: {fg['figures']} (figures.json: page, box, image); a picture's text is not read: "
             f"{fg.get('transcriptions_dropped', 0)} transcriptions the reader wrote of them taken out of full.md and "
             f"not kept.", ""]
    if r["checks"]:
        lines.append("## Measured on this document")
        quiet = [k for k, v in r["checks"].items() if _found_nothing(v)]
        for k, v in r["checks"].items():
            if k not in quiet:
                lines.append(f"- {k}: {v.get('summary', v)}")
        if quiet:
            lines.append(f"- found nothing: {', '.join(quiet)} (each check's counts in report.json)")
    cal = r["calibration"]
    lines += ["", *_backend_lines(r), "## How far the checks can be trusted (tool calibration)",
              *([f"- {k}: {v}" for k, v in cal.items()] if "print" not in cal else
                [f"Measured once on test sets, the same for every run of {cal['version']}: `{cal['print']}` prints it."])]
    if r["unchecked"]:
        lines += ["", "## Not checked", *[f"- {u}" for u in r["unchecked"]]]
    lines += ["", f"## Open issues: {r['open_issues']} (issues.json)",
              *[f"- {k}: {n}" for k, n in r.get("open_issues_by_kind", {}).items()]]
    return "\n".join(lines) + "\n"


def _found_nothing(v):
    """a check whose counts are all zero and that holds no list or table of findings"""
    if not isinstance(v, dict):
        return False
    rest = {k: x for k, x in v.items() if k != "summary"}
    nums = [x for x in rest.values() if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return bool(nums) and all(x == 0 for x in nums) and not any(isinstance(x, (list, dict)) and x for x in rest.values())


def receipt(r, out):
    """what the command prints: what was written where, what is left to the caller, what was not checked; the
    per-check measurements are in report.md and report.json"""
    out = Path(out)
    s = r["scope"]
    failed = [k for k, v in r["readers"].items() if "failed" in v]
    ch = r["checks"].get("characters", {})
    lines = [f"mineru_plus {r['version']} ({r.get('commit') or 'no commit'}) — {r['input']}",
             "readers: " + ", ".join(f"{k} ({v.get('version') or 'version not reported'})" for k, v in r["readers"].items()
                                     if "failed" not in v),
             f"{s['pages']} pages" + (f", no text layer on pages {s['pages_without_text_layer']}"
                                      if s["pages_without_text_layer"] else "")
             + (f"; READER FAILED: {', '.join(failed)}" if failed else ""),
             f"full.md: {out / 'full.md'}" + (f" ({ch['edits_written']} written by mineru_plus, edits.json)"
                                              if "edits_written" in ch else ""),
             f"open issues: {r['open_issues']} in {out / 'issues.json'}"
             + (": " + ", ".join(f"{k} {n}" for k, n in r.get("open_issues_by_kind", {}).items())
                if r["open_issues"] else "")]
    if r["unchecked"]:
        lines += ["not checked:", *[f"- {u}" for u in r["unchecked"]]]
    lines.append(f"what each check measured: {out / 'report.md'} (report.json)")
    return "\n".join(lines) + "\n"


def calibration_text():
    measured = "; ".join(f"{role} {_fmt(m)}" for role, m in MEASURED_WITH.items())
    return "\n".join([f"# mineru_plus {VERSION}: how far the checks can be trusted (tool calibration)",
                      f"Measured with: {measured}.", *[f"- {k}: {v}" for k, v in CALIBRATION.items()]]) + "\n"


REQUIRED_ROLES = ("primary_reader", "decision_judge", "page_judge")


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="mineru-plus",
        description="Parse a paper PDF and check the parse against its text layer and a second reading of the page "
                    "image. The external components are set in the config file (see config.example.json).")
    ap.add_argument("--config", metavar="PATH",
                    help="config file (default: $MINERU_PLUS_CONFIG, else ./mineru_plus.json)")
    ap.add_argument("--source", metavar="PATH", action="append", default=[],
                    help="the paper's source document, if you have it: JATS or other XML, HTML (arXiv, publisher), a .tex "
                         "file, or a LaTeX source directory or .tar(.gz); repeatable. Pass the PDF's own version (the "
                         "publisher's XML for the publisher's PDF, the arXiv source of that arXiv version): it settles "
                         "line-break spellings and letter differences the text layer does not decide, and says which "
                         "spelling the authors wrote where full.md differs from the text layer")
    ap.add_argument("--source-same-version", action="store_true",
                    help="no effect since 0.5.17, kept so existing calls run: a source is always taken as the PDF's "
                         "own version, which the caller makes sure of")
    ap.add_argument("--cache", metavar="DIR",
                    help="keep the judges' answers in DIR across runs, so a rerun asks only what changed (default: "
                         "$MINERU_PLUS_CACHE, else the judge's \"cache\" entry in the config, else nothing is kept)")
    ap.add_argument("--print-report", action="store_true",
                    help="print report.md instead of the short receipt (report.md is written either way)")
    ap.add_argument("--calibration", action="store_true",
                    help="print how far the checks can be trusted (measured once on test sets, the same for every run "
                         "of this version) and exit")
    ap.add_argument("pdf", nargs="?", help="the PDF to parse")
    ap.add_argument("out_dir", nargs="?", help="the output directory")
    a = ap.parse_args(argv)
    if a.calibration:
        print(calibration_text(), end="")
        return
    if not (a.pdf and a.out_dir):
        ap.error("the PDF and the output directory are required")
    JC.use(a.cache)
    try:
        config.load(a.config)
        for role in REQUIRED_ROLES:          # fail before any work, naming the role and the config file
            backends.get(role)
    except config.ConfigError as e:
        sys.exit(f"mineru_plus: {e}")
    try:
        backends.get("second_reader")
    except config.ConfigError as e:          # the run goes on without a second reading, and says so in its report
        print(f"mineru_plus: warning: {e}", file=sys.stderr)
    r = parse(a.pdf, a.out_dir, a.source, a.source_same_version)
    print(render(r) if a.print_report else receipt(r, a.out_dir), end="")


if __name__ == "__main__":
    main()
