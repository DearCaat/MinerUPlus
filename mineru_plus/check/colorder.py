"""Reading order of the running text against the page layout (multi-column pages; MinerUPlus#2).

The order the layout fixes, for two blocks of running text on one page:
- side by side (no other running block crosses the vertical strip between them near their height: within WIN above
  and below), the left is read first, unless a block spanning both (a heading, a figure, a table, a full-width paragraph) lies
  between them vertically: then the upper is read first (a new band);
- otherwise, in one column, the upper is read first (a short line and a formula beside it in one column are not side
  by side: 11-27, PTA-716 p7, 'The gate is' and its formula, whose strip the paragraph right above crosses; a sidebar
  of dates beside the authors and abstract is, though the title and the full-width text far below cross: PTA-482 p1);
blocks that overlap horizontally by less than half the narrower one, or overlap vertically, fix nothing.
Figures, tables, charts and their captions and notes may sit anywhere in the text (contract FAITH-1), so they are not
ordered, only used as band separators. So is text the reader typed as body that continues a float: a block starting
right under a float, within its width (PTA-478 p7: a caption's second part, 'b, c UMAP clustering…'), and a margin
column of short notes ('See Online for appendix', PTA-465 p3). Headers, footers, page numbers and side notes are not
running text.

The order full.md gives is where each block's text stands in full.md. A block whose text is not found once there is
left out of the comparison and counted. The layout's order of a page is the topological order of the pairwise
constraints, and, as a second reading, the recursive XY-cut (rows first). The blocks that break a reading are the
fewest that, taken out, leave the rest in its order (the complement of a longest increasing subsequence). A block is
an open issue only where both readings put it elsewhere, with the text it follows on the page; where they differ, or
the constraints form a cycle, the layout does not fix the order and nothing is reported (counted).
Measured 11-27 on the 63 documents of the dev parse set (runs/ctl_dev4; scripts/colorder/eval_dev.py, mutate_eval.py):
3 blocks flagged on 571 pages compared, each a fault of full.md on the page image: a link written into the wrong
paragraph (PTA-100 p15) and a 'Check for updates' badge written as text (PTA-555, PTA-561). The first version, which
flagged a block where either reading alone did, flagged 26, 1 of them a misplacement (side by side taken for one
column, two-column pages read across aligned gaps, caption continuations). Of 400 misplacements seeded into those
pages (one block moved past at least one other of its page), 369 were flagged (90 of 101 across columns), 293 with
the moved block itself. Of 15 of the 31 missed, 6 were captions or legends typed as text, which may move, and most
others moves that a reading row by row allows as well.
Pages are compared one by one: a sentence that runs over a page break is joined across it (check/reflow.py), and the
floats of the first page move after it, so the order between pages is not the layout's to fix.

Only issues are added; nothing in full.md is changed (an automatic reorder would be the dangerous direction of 解-9).
Not covered: the order of lines inside one block (two columns merged into one block by the reader), and a layout
read right to left."""
import collections, re
from ..readers import mineru as MR
from .dropped import locate

RUNNING = {"text", "paragraph_title", "doc_title", "list", "equation", "ref_text", "code"}
MARGIN = {"header", "footer", "page_number", "aside_text", "page_footnote"}
TOL = 0.005            # page fraction: boxes that touch are not taken as overlapping
UNDER = 0.015          # page fraction: a block this close under a float continues it
CROSS = 0.15           # share of a page's running blocks that may cross a gutter (full-width headings, abstracts)
WIN = 0.02             # page fraction: how far above and below two blocks a block crossing their strip joins them
# a caption the reader typed as body text: it may stand anywhere, like the float it belongs to (FAITH-1)
CAPTION = re.compile(r"^(Extended Data |Supplementary |Supplemental )?(Fig\.?|Figure|Table|Box|Chart|Scheme)\s*[S\d]", re.I)


def _xov(a, b):
    return min(a[2], b[2]) - max(a[0], b[0])


def _between(s, a, b):
    """s spans both a and b horizontally and lies between them vertically"""
    if _xov(s, a) <= TOL or _xov(s, b) <= TOL:
        return False
    up, lo = (a, b) if a[1] <= b[1] else (b, a)
    return s[1] >= up[3] - TOL and s[3] <= lo[1] + TOL


def gutters(boxes):
    """x intervals (lo, hi) of the page that at most CROSS of the boxes cross, with a box wholly on each side: the
    gaps between columns (one block of running text beside floats is a column too: PTA-716 p5)"""
    n = len(boxes)
    allow = max(1, int(CROSS * n))
    out, cur = [], None
    for i in range(1001):
        x = i / 1000
        cross = sum(1 for b in boxes if b[0] + TOL < x < b[2] - TOL)
        ok = (cross <= allow and any(b[2] <= x + TOL for b in boxes) and any(b[0] >= x - TOL for b in boxes))
        if ok and cur is None:
            cur = [x, x]
        elif ok:
            cur[1] = x
        elif cur is not None:
            out.append(tuple(cur)); cur = None
    if cur is not None:
        out.append(tuple(cur))
    return out


def side_by_side(a, b, others):
    """no box of others crosses the vertical strip between a and b within WIN of their height"""
    l, r = (a, b) if a[0] <= b[0] else (b, a)
    y0, y1 = min(a[1], b[1]) - WIN, max(a[3], b[3]) + WIN
    return not any(c is not a and c is not b and c[0] < l[2] - TOL and c[2] > r[0] + TOL and c[1] < y1 and c[3] > y0
                   for c in others)


def _upper(a, b):
    if a[3] <= b[1] + TOL:
        return True
    if b[3] <= a[1] + TOL:
        return False
    return None


def before(a, b, seps, others):
    """True if the layout puts a before b, False if b before a, None if it does not decide"""
    ov = _xov(a, b)
    narrow = min(a[2] - a[0], b[2] - b[0])
    if ov >= 0.5 * narrow:                                    # one column: upper first
        return _upper(a, b)
    if ov > TOL:                                              # partly overlapping columns: not decided
        return None
    if not side_by_side(a, b, others):                        # their strip crossed near them: one column
        return _upper(a, b)
    if any(_between(s, a, b) for s in seps):                  # a band between them: upper first
        return _upper(a, b)
    return a[0] < b[0]                                        # side by side in one band: left first


def _topo(n, edges):
    """a topological order of range(n) under edges (i before j), ties by index; None on a cycle"""
    indeg, out = [0] * n, collections.defaultdict(list)
    for i, j in edges:
        out[i].append(j); indeg[j] += 1
    ready = sorted(i for i in range(n) if not indeg[i])
    order = []
    while ready:
        i = ready.pop(0)
        order.append(i)
        for j in out[i]:
            indeg[j] -= 1
            if not indeg[j]:
                ready.append(j); ready.sort()
    return order if len(order) == n else None


def _lis(seq):
    """indices of one longest strictly increasing subsequence of seq"""
    import bisect
    tails, tail_i, prev = [], [], [-1] * len(seq)
    for i, v in enumerate(seq):
        k = bisect.bisect_left(tails, v)
        if k == len(tails):
            tails.append(v); tail_i.append(i)
        else:
            tails[k] = v; tail_i[k] = i
        prev[i] = tail_i[k - 1] if k else -1
    out, i = [], tail_i[-1] if tail_i else -1
    while i != -1:
        out.append(i); i = prev[i]
    return set(out)


def _plain(s):
    return re.sub(r"[*_<>]|</?[a-z]+>", "", s).strip()


def _short(s, n=100):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n] + "…"


def xycut(boxes, idx=None):
    """reading order of boxes by recursive XY-cut: split at horizontal gaps that no box crosses (rows, top to
    bottom), else at vertical gaps (columns, left to right); a region with no gap is read by top edge"""
    idx = list(range(len(boxes))) if idx is None else idx
    if len(idx) <= 1:
        return idx
    for axis in (1, 0):                               # 1: rows (cut along y), 0: columns (cut along x)
        iv = sorted((boxes[i][axis], boxes[i][axis + 2], i) for i in idx)
        groups, cur, end = [], [iv[0][2]], iv[0][1]
        for a, b, i in iv[1:]:
            if a > end + TOL:
                groups.append(cur); cur = []
            cur.append(i); end = max(end, b)
        groups.append(cur)
        if len(groups) > 1:
            return [k for g in groups for k in xycut(boxes, g)]
    return sorted(idx, key=lambda i: (boxes[i][1], boxes[i][0]))


def _out_of_order(run, order):
    """indices of run that break the given layout order: the complement of a longest increasing subsequence"""
    rank = {k: r for r, k in enumerate(order)}
    by_pos = sorted(range(len(run)), key=lambda k: run[k]["pos"])
    keep = {by_pos[i] for i in _lis([rank[k] for k in by_pos])}
    return [k for k in by_pos if k not in keep]


def check(mdir, md):
    """returns (issues, stats)"""
    stats = collections.Counter()
    issues = []
    for pg, bl in sorted(MR.pages(mdir).items()):
        units = MR.units(bl)
        run, floats = [], []
        for uid, t, p in units:
            if t in MARGIN or not p.get("bbox"):
                continue
            raw = p.get("content") or ""
            if t not in RUNNING or CAPTION.match(_plain(raw)):
                floats.append(p["bbox"]); continue
            if len(raw.strip()) < 3:
                continue
            cur = locate(md, raw)
            if cur is None:
                stats["blocks not found once in full.md"] += 1
                continue
            run.append({"uid": uid, "type": t, "bbox": p["bbox"], "pos": md.find(cur), "text": cur})
        # text that continues a float: starts right under it, within its width (a caption's next part)
        moved = True
        while moved:
            moved = False
            for u in sorted(run, key=lambda u: u["bbox"][1]):
                b = u["bbox"]
                if any(-TOL <= b[1] - f[3] <= UNDER and _xov(b, f) >= 0.5 * (b[2] - b[0]) for f in floats):
                    floats.append(b); run.remove(u); moved = True
                    stats["blocks continuing a float"] += 1
                    break
        # a margin column of short notes: a narrow column between gutters (blocks by their centre, a block crossing a
        # gutter in none) holding only short blocks and a small share of the text (11-27, PTA-279 p6: columns taken
        # by whole boxes left a column's long paragraphs out of it, and its heading and short lines looked like notes)
        gut = gutters([u["bbox"] for u in run])
        mids = [(lo + hi) / 2 for lo, hi in gut]
        cols = collections.defaultdict(list)
        for u in run:
            b = u["bbox"]
            if not any(b[0] + TOL < m < b[2] - TOL for m in mids):
                cols[sum(m < (b[0] + b[2]) / 2 for m in mids)].append(u)
        total = sum(len(u["text"]) for u in run) or 1
        for col in cols.values():
            if len(col) < len(run) and max(u["bbox"][2] for u in col) - min(u["bbox"][0] for u in col) <= 0.25 \
                    and max(len(u["text"]) for u in col) < 150 and sum(len(u["text"]) for u in col) < 0.1 * total:
                for u in col:
                    floats.append(u["bbox"]); run.remove(u)
                    stats["blocks in a margin column"] += 1
        stats["blocks compared"] += len(run)
        if len(run) < 2:
            continue
        stats["pages compared"] += 1
        edges = []
        for i in range(len(run)):
            for j in range(i + 1, len(run)):
                r = before(run[i]["bbox"], run[j]["bbox"], floats + [u["bbox"] for u in run], [u["bbox"] for u in run])
                if r is True:
                    edges.append((i, j))
                elif r is False:
                    edges.append((j, i))
        pair = _topo(len(run), edges)
        boxes = [u["bbox"] for u in run] + floats
        xy = [k for k in xycut(boxes) if k < len(run)]
        bad_xy = _out_of_order(run, xy)
        bad_pair = _out_of_order(run, pair) if pair is not None else None
        if not bad_xy or bad_pair == []:
            continue                    # full.md follows at least one reading of the layout
        both = [k for k in bad_xy if bad_pair is not None and k in bad_pair]
        if not both:                    # the two readings disagree, or the constraints form a cycle
            stats["pages whose layout does not fix the order"] += 1
            continue
        stats["pages out of layout order"] += 1
        prev = {xy[r]: (xy[r - 1] if r else None) for r in range(len(xy))}
        for k in both:
            stats["blocks out of layout order"] += 1
            p = run[prev[k]] if prev[k] is not None else None
            issues.append({"kind": "reading order", "why": "this block stands elsewhere in full.md than the page "
                           "layout puts it" + (f"; on the page it follows the block ending «{_short(p['text'][-100:])}»"
                                               if p else "; on the page it is the first text block"),
                           "page": pg, "block": run[k]["uid"], "block_type": run[k]["type"],
                           "parse": run[k]["text"], "bbox": run[k]["bbox"],
                           "md_span": [run[k]["pos"], run[k]["pos"] + len(run[k]["text"])]})
    return issues, dict(stats)
