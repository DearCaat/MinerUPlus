"""check/colorder.py on synthetic pages (MinerUPlus#2): what the layout fixes is flagged where full.md breaks it, and
nothing where full.md follows the page."""
from mineru_plus.check import colorder as CO


def _words(tag, n=30):
    return " ".join(f"{tag}{k}" for k in range(n)) + "."


def run(monkeypatch, blocks, order):
    """blocks: [(type, bbox, text)] of page 1; order: indices of blocks in full.md's order"""
    page = [(i, {"type": t, "bbox": b, "content": c}) for i, (t, b, c) in enumerate(blocks)]
    monkeypatch.setattr(CO.MR, "pages", lambda mdir: {1: page})
    md = "\n\n".join(blocks[i][2] for i in order) + "\n"
    return CO.check("unused", md)


L, R = (0.08, 0.488), (0.51, 0.918)


def two_columns(n=4, aligned=False):
    """n blocks per column; aligned: the gaps between paragraphs line up across the columns"""
    out = []
    for c, (x0, x1) in enumerate((L, R)):
        for k in range(n):
            y0 = 0.1 + k * 0.2 + (0 if aligned or c == 0 else 0.07)
            out.append(("text", [x0, y0, x1, y0 + 0.15], _words("LR"[c] + str(k))))
    return out


def test_columns_in_order(monkeypatch):
    b = two_columns()
    issues, st = run(monkeypatch, b, range(len(b)))
    assert issues == [] and st["pages compared"] == 1


def test_aligned_gaps_not_read_across(monkeypatch):
    # XY-cut alone cuts rows at gaps that line up and reads across the columns; the gutter keeps them apart
    b = two_columns(aligned=True)
    issues, _ = run(monkeypatch, b, range(len(b)))
    assert issues == []


def test_right_column_first_flagged(monkeypatch):
    b = two_columns()
    issues, st = run(monkeypatch, b, [4, 5, 6, 7, 0, 1, 2, 3])
    assert issues and all(i["kind"] == "reading order" and i["page"] == 1 for i in issues)
    assert st["pages out of layout order"] == 1
    assert all(isinstance(i["parse"], str) and i["block"] in range(8) for i in issues)


def test_short_line_and_formula_one_column(monkeypatch):
    # 11-27, PTA-716 p7: aligned gaps mislead XY-cut, a short line beside its formula misled the pairwise reading;
    # each on its own flagged blocks the other did not, and neither is a misplacement
    b = two_columns(aligned=True)
    b += [("text", [0.51, 0.86, 0.918, 0.925], _words("R4", 12)),     # the paragraph right above, crossing the strip
          ("equation", [0.64, 0.93, 0.918, 0.945], "z = [z1; z2]"), ("text", [0.51, 0.95, 0.587, 0.965], "The gate is")]
    issues, _ = run(monkeypatch, b, range(len(b)))
    assert issues == []


def test_caption_continuation_is_a_float(monkeypatch):
    b = [("image", [0.08, 0.05, 0.918, 0.4], ""), ("text", [0.08, 0.405, 0.488, 0.45], "b, c clustering of all islets."),
         ("text", [0.08, 0.5, 0.488, 0.9], _words("L")), ("text", [0.51, 0.5, 0.918, 0.9], _words("R")),
         ("text", [0.08, 0.92, 0.488, 0.95], _words("L2", 8)), ("text", [0.51, 0.92, 0.918, 0.95], _words("R2", 8))]
    issues, st = run(monkeypatch, b, [2, 4, 3, 5, 1])          # the caption's second part written last
    assert issues == [] and st["blocks continuing a float"] == 1


def test_margin_notes_are_floats(monkeypatch):
    b = [("text", [0.05, 0.1 + 0.2 * k, 0.4, 0.28 + 0.2 * k], _words(f"L{k}")) for k in range(4)]
    b += [("text", [0.42, 0.1 + 0.2 * k, 0.77, 0.28 + 0.2 * k], _words(f"R{k}")) for k in range(4)]
    b += [("text", [0.8, 0.15, 0.95, 0.17], "See Online for appendix 1"),
          ("text", [0.8, 0.55, 0.95, 0.57], "See Online for appendix 2")]
    issues, st = run(monkeypatch, b, [0, 1, 2, 3, 9, 4, 5, 8, 6, 7])
    assert issues == [] and st["blocks in a margin column"] == 2


def test_sidebar_beside_main_column(monkeypatch):
    # PTA-482 p1: dates in a narrow sidebar beside the authors and abstract, the title above, full-width text below
    b = [("doc_title", [0.06, 0.14, 0.86, 0.25], "A title of the paper"),
         ("text", [0.06, 0.288, 0.25, 0.304], "Received: 19 February 2025"),
         ("text", [0.06, 0.314, 0.27, 0.328], "Accepted: 19 November 2025"),
         ("text", [0.06, 0.34, 0.28, 0.354], "Published online: 31 December 2025"),
         ("text", [0.36, 0.287, 0.89, 0.321], "Author One, Author Two and Author Three"),
         ("text", [0.36, 0.35, 0.95, 0.685], _words("A", 60)),
         ("text", [0.06, 0.722, 0.5, 0.846], _words("L")), ("text", [0.51, 0.722, 0.95, 0.846], _words("R"))]
    issues, _ = run(monkeypatch, b, range(len(b)))
    assert issues == []


def test_xycut_two_bands():
    boxes = [[0, 0, 1, 0.1], [0, 0.2, 0.45, 0.5], [0.55, 0.2, 1, 0.5], [0, 0.6, 1, 0.7]]
    assert CO.xycut(boxes) == [0, 1, 2, 3]
