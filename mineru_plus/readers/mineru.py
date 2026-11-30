"""Primary reader. The reader is a backend (mineru_plus/backends), chosen in the config file under "primary_reader";
this module holds the accessors the checks use on its output: pages, units, blocks, markdown and figure bodies.

On born-digital pages the primary reader copies the PDF text layer into its text blocks (planted test 10-28: 47 of 47
shifted numbers in text blocks came from a hidden layer); figure and chart regions are read from the image."""
import json
from pathlib import Path
from .. import backends


def read(pdf, out_dir):
    out_dir = Path(out_dir)
    if (out_dir / "structured_content.json").exists():
        meta = json.loads((out_dir / "reader_meta.json").read_text())
    else:
        meta = backends.get("primary_reader").read(Path(pdf), out_dir)
    v = version(out_dir)
    return {**meta, "version": v} if v else meta


def version(out_dir):
    """the reader's version as its own output gives it (middle_json.json metadata.producer, MinerU 4.1 and later), or
    None. Read from the output, not the service, so a cached reading reports the version that made it (11-30: the
    gateway moved from MinerU 4.1.2 to 4.2.3 and no report showed which one a parse came from)"""
    f = Path(out_dir) / "middle_json.json"
    try:
        prod = json.loads(f.read_text()).get("metadata", {}).get("producer") or {}
    except (OSError, ValueError):
        return None
    if prod.get("version"):
        return f"{prod.get('name') or 'mineru'} {prod['version']}"
    return None


def markdown(out_dir):
    d = Path(out_dir)
    for name in ("full.md", "markdown.md"):
        if (d / name).exists():
            return (d / name).read_text(errors="ignore")
    return next(d.glob("*.md")).read_text(errors="ignore")


def pages(out_dir):
    """structured_content pages: {page: [(block index, block), ...]}"""
    s = json.loads((Path(out_dir) / "structured_content.json").read_text())
    return {p["page_idx"] + 1: list(enumerate(p.get("blocks") or [])) for p in s["pages"]}


def units(page_blocks):
    """a page's texts with nested captions and footnotes as units of their own: [(uid, type, part)]. uid is the block
    index, or 'i.captions.k' / 'i.footnotes.k' for a part nested in block i; type of a nested part is the block type
    with _caption / _footnote; part is the dict holding content and bbox"""
    out = []
    for i, b in page_blocks:
        out.append((i, b["type"], b))
        for k in ("captions", "footnotes"):
            for j, c in enumerate(b.get(k) or []):
                out.append((f"{i}.{k}.{j}", b["type"] + "_" + k[:-1], c))
    return out


def unit(page_blocks, uid):
    """(type, part) of one unit of a page"""
    for u, t, b in units(page_blocks):
        if u == uid:
            return t, b
    raise KeyError(uid)


def blocks(out_dir):
    """Blocks of structured_content.json as (page, type, bbox, text); bbox normalised to the page (0-1)."""
    return [{"page": pg, "order": i, "type": b["type"], "sub_type": b.get("sub_type"), "bbox": b.get("bbox"),
             "text": b.get("content") or ""} for pg, bl in pages(out_dir).items() for i, b in bl]


def figure_bodies(out_dir):
    """What the reader declares as the body of a figure or chart (middle_json image_body / chart_body), each with the
    text it generated for it, if any: a transcription of the graphic (mermaid, chart values), not running text
    ('transcribed' False where there is none; 11-02: figures without one were left out, and figures.json missed
    images full.md shows). A reader that writes no middle_json.json declares none."""
    path = Path(out_dir) / "middle_json.json"
    if not path.exists():
        return []
    m = json.loads(path.read_text())
    res = []

    def walk(o, page):
        if isinstance(o, dict):
            text = o.get("content") if isinstance(o.get("content"), str) else ""
            if o.get("type") in ("image_body", "chart_body") and (text.strip() or o.get("image_path")):
                res.append({"page": page, "type": o["type"], "bbox": o.get("bbox"),
                            "image_path": o.get("image_path"), "text": text, "transcribed": bool(text.strip())})
            for v in o.values():
                walk(v, page)
        elif isinstance(o, list):
            for v in o:
                walk(v, page)
    for pg in m["pages"]:
        # a page can come with its index only (11-17, PTA-462 supplement, page 2 of the middle_json): nothing declared
        walk(pg.get("blocks") or [], pg["page_idx"] + 1)
    return res
