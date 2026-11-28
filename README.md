# MinerUPlus

English | [中文](README_zh.md)

**A paper-PDF parser for AI agents that checks its own output.**
It compares every word with the PDF's text layer and with a second, independent reading of the page image.
It writes back the corrections it can settle, records each one with its source, and returns everything it
could not settle as a list of issues, each with the page, both readings and a crop of the page.

An agent that quotes a paper, extracts a sample size or a p-value, or builds a dataset from figures needs to know
which parts of the markdown it can trust. Current parsers return one reading and no statement of where it may be
wrong. MinerUPlus returns the reading together with that statement.

---

## A real run

Paper: Xu et al., *Predicting Axillary Lymph Node Metastasis in Early Breast Cancer Using Deep Learning on Primary
Tumor Biopsy Slides*, Frontiers in Oncology 2021 ([doi:10.3389/fonc.2021.759007](https://doi.org/10.3389/fonc.2021.759007),
CC BY 4.0), 11 pages. Every file of this run is in [`examples/frontiers_bcnb/`](examples/frontiers_bcnb/), with the
reader's untouched markdown next to the result, so you can compare them line by line.

**Sample sizes.** Here the reader got the numbers wrong:

![page crop](examples/frontiers_bcnb/crops/d0032.png)

| | text |
|---|---|
| MinerU (advanced) | `V, validation cohort $( n = 2 7 0 ) ; 1 - T ,$ independent test cohort $( n = 2 7 8 ) ; A L N ,$` |
| MinerUPlus | `V, validation cohort $( n = 210 ) ; I - T ,$ independent test cohort $( n = 218 ) ; A L N ,$` |

- `270 → 210` and `278 → 218`: the second reader (OXR) disagreed, and the decision judge confirmed that the crop
  prints exactly `210` and `218`.
- `1 → I`: settled by the text layer.
- The spacing inside the numbers was removed, so a search for `n = 210` now finds it.

**p-values read as ρ.**

![page crop](examples/frontiers_bcnb/crops/d0001.png)

| | text |
|---|---|
| MinerU (advanced) | `density $\langle \rho   =   0 . 0 1 5 \rangle$ , circumference $\left( \rho   =   0.009 \right)$ , circularity $\langle p   =   0 . 0 1 0 \rangle$ , and orientation $\langle \rho = 0 . 0 1 2 \rangle$` |
| MinerUPlus | `density (p = 0.015) , circumference $\left( p = 0.009 \right)$ , circularity (p = 0.010) , and orientation (p = 0.012).` |

Several checks fixed this. `ρ → p` came from the page judge reading the crop and from the text layer. The text layer
also had the brackets and the final period the reader dropped; the decision judge confirmed they are printed, and three
of the formulas were retyped from the layer.

**An item it leaves open.**

![page crop](examples/frontiers_bcnb/crops/d0043.png)

MinerU read `Estained` and OXR read `E - stained`; the page prints `H&E-stained` across a line break. The crop shows
both lines. In this run the page judge gave different answers in the two option orders, so the item was not written.
It goes back to the caller as an open issue, with the crop
([`issues.json`](examples/frontiers_bcnb/issues.json)). In 7 of 9 runs of this paper the judge chose OXR's reading and
`H&E-stained` was written.

**The report** ([`report.md`](examples/frontiers_bcnb/report.md)) starts like this:

```
# mineru_plus 0.5.6 — frontiers_bcnb.pdf

11 pages; every page has a text layer.
Readers: oxr, mineru.
Figures: 4 (figures.json: page, box, image); a picture's text is not read: 4 transcriptions the reader ...

## Measured on this document
- dropped: 7 places where the text layer has characters the primary lacks: jev reads the layer's form on the page ...
- reflow: 11 paragraphs end mid-sentence before the next text block: 8 joined with their continuation (1 with figu ...
- tables: 2 tables checked against the text layer cell by cell: 3 look-alike characters and 0 spaces between a cel ...
- characters: 8806/8903 primary tokens agree with OXR; 29 corrections written (3 line-break spellings), 2 left ope ...
- formula_spacing: 25 formulas respelled without the spaces LaTeX ignores ('0 . 0 1 5' as '0.015', '\mathrm { A U ...
...
## Not checked
- page headers, footers and page numbers: checked against the text layer only (coverage); a broken layer there is ...

## Open issues: 1 (issues.json)
```

The report goes on to list the backends of the run and the calibration of each check.

---

## Why

Modern document parsers read the page image with a vision model. On born-digital papers this produces failures
that look like correct text:

| Failure (seen in real runs) | Example | Why an agent cares |
|---|---|---|
| Characters misread inside inline math | `$\mu m$` read as `pm`, `ANC` as `ANN`, `156` as `I56`, `χ2` as `X^2` | wrong units and values in extraction |
| Numbers spelled with LaTeX spaces | `$( n = 2 1 0 )$` | a search for `n = 210` finds nothing |
| Text the reader dropped | journal names in italic footers, affiliation lines | quotes cannot be verified against the source |
| Printed typos "corrected" by the model | `microevironment` printed, `microenvironment` returned | verbatim quotes do not match the paper |
| Reading order broken at floats | a sentence cut by a figure and continued two blocks later | broken sentences, merged captions |
| Figure transcriptions mixed into body text | chart labels and model guesses inside the prose | unverified content presented as text |

None of these failures raises an error. The parser's output looks complete.

## What MinerUPlus does

```
            PDF
             │
   ┌─────────┼──────────────┐
   ▼         ▼              ▼
primary   second reader   PDF text layer
reader    (page image     (born-digital
(MinerU)   only)           pages)
   │         │              │
   └──── token-level comparison, per page ────┐
                                              ▼
           disagreements, dropped text, unread text, tables, formulas, reflow
                                              │
                       settled by evidence first (text layer: exact context → page words → document usage),
                       then by judges on page crops (both option orders must agree)
                                              │
                  ┌───────────────────────────┴───────────────────────────┐
                  ▼                                                       ▼
   settled: written into full.md, each edit                 not settled: issues.json, with page,
   recorded in edits.json with its source                    both readings and a crop of the page
                  │
   acceptance: the token multiset of the repaired markdown must differ from the
   original by exactly the tokens the edits declare
```

Design rules:

- **Evidence before judges.** If the text layer decides a disagreement, no model is asked.
- **Judges answer closed questions on the page image.** Every question is asked in both option orders, and an
  item counts as decided only when both orders agree.
- **A judge only sees a crop that was checked.** Crops are placed from the text layer, and then the decision judge is
  asked whether the crop shows the passage whole: the two words before it, the disputed part, and the two words
  after it. A crop that fails is widened and asked again. If no crop passes, the item is not judged and goes back
  as an open issue. On 396 passages of 37 papers, 380 crops passed; most of the 16 that did not had nothing to show
  (a symbol the page does not print, text inside a figure).
- **"Undecided" is a valid answer.** It goes back to the calling agent with a crop instead of being guessed.
- **Report what was not checked.** Pages with no text layer are listed in the report as unchecked.
- **Reading order is checked against the page layout.** On each page the order of the text blocks in full.md is
  compared with two readings of the layout: columns split at their gutters (read left to right within a band,
  top to bottom within a column) and a recursive XY-cut. A block that both readings put elsewhere is an open issue
  of kind `reading order`, with its crop and the text it follows on the page; full.md is not reordered. Figures,
  tables, captions and margin notes may stand anywhere. Not checked: the order of lines inside one block, and pages
  laid out right to left (report.md lists both).
- **A picture's text is not read.** The reader's transcriptions of figures are taken out of full.md and not kept,
  and logos and badges, in the margins or typed as body text (jev tells them from printed text on the block's own crop), are left out; where only a crop with a picture beside it reads as a picture, the text is kept and reported.

## Output

One PDF in, one directory out:

| File | Content |
|---|---|
| `full.md` | the parse: primary reading with settled corrections written in and figure transcriptions moved out |
| `issues.json` | what the run could not settle, for the calling agent: kind, page, both readings, crop path |
| `edits.json` | every change mineru_plus made to the primary reading: page, place, before and after, and its basis (an empty list when it made none) |
| `report.md`, `report.json` | the quality statement of the run: what was compared, what was corrected, what was not checked, tool calibration |
| `sections.json` | sections with title, level (from the heading's numbering) and page range |
| `quote_index.json` | per-section text and whitespace-normalised text, for verbatim quote checks |
| `positions.json` | where each stretch of `full.md` is printed in the PDF: character offsets → page and one box per printed line, word by word where the text layer has the words |
| `figures.json` | every figure and chart the reader found: page, box and image; not the reader's transcription of it |
| `checks/` | every disagreement with its route, verdict and source; judge requests and crops |
| `readers/` | the untouched output of both readers |

In the outputs, `jev` names the decision judge and `Gemini` the page judge (the components we
run).

Example of an issue:

```json
{"kind": "text layer not in the parse", "why": "printed (jev); not placed, edit by hand",
 "page": 7, "layer": "(⇠20,000", "parse": "(~20,000", "crop": "/abs/path/out/checks/dropped/crops/r7.4.1.png"}
```

Example of an edit:

```json
{"id": "d0009", "page": 1, "route": "characters", "by": "jev (exactly printed)",
 "old": "Lu<sup>5</sup>,⇤,", "new": "Lu<sup>5</sup>,\\*,"}
```

## How it compares (as of 2026-10-30)

MinerUPlus is not a reading model. It runs a reader (MinerU) and checks that reader's output. So the comparison below
is about **what each tool tells the caller about its own output**. Reading accuracy is a different question: on
[OmniDocBench](https://github.com/opendatalab/OmniDocBench), MinerU, PaddleOCR-VL and other VLM readers are close to
each other near the top.

**The failure mode is known upstream.** MinerU's maintainers write that the VLM "may occasionally generate
hallucinations" ([#4147](https://github.com/opendatalab/MinerU/issues/4147): printed "prefill" returned as
"prefetch"). Formula characters are replaced while the text layer is right
([#5646](https://github.com/opendatalab/MinerU/issues/5646): `LiTMO2` → `LiTiO2`). Neither issue gives the caller a
way to tell such places apart from the rest of the output.

What current tools return besides the text:

| Tool (version, date) | Uses the PDF text layer | Confidence | Self-check of the output | Unresolved places returned | Corrections recorded |
|---|---|---|---|---|---|
| **Open source** | | | | | |
| [MinerU](https://github.com/opendatalab/MinerU) 4.1.2 (2026-10-29) | as the text source in the `flash` tier ([tiers](https://opendatalab.github.io/MinerU/usage/tiers/)); other tiers not documented | – | – | – | – |
| [Docling](https://github.com/docling-project/docling) 2.145 (2026-10-29) | yes, for programmatic PDFs | per page: parse, layout, table and OCR scores from its own models ([docs](https://github.com/docling-project/docling/blob/main/docs/concepts/confidence_scores.md)) | – | – | – |
| [Marker](https://github.com/datalab-to/marker) 2.1.0 (2026-10-29) | yes: text extracted with pdftext; tables rebuilt from the layer, low-confidence rebuilds fall back to the VLM | internal only (table fallback) | – | – | – |
| [olmOCR](https://github.com/allenai/olmocr) 0.4.27 (2026-03-12) | v1 put layer text into the prompt ("anchor text"); "not used for new models" | – | – | – | – |
| [PaddleOCR-VL](https://github.com/PaddlePaddle/PaddleOCR), [DeepSeek-OCR 2](https://github.com/deepseek-ai/DeepSeek-OCR), [MonkeyOCR v2](https://github.com/Yuliang-Liu/MonkeyOCR), [dots.mocr](https://github.com/rednote-hilab/dots.ocr), [OXR](https://github.com/SoMarkAI/OXR) | not documented | not documented | – | – | – |
| **Closed** | | | | | |
| [LlamaParse](https://developers.llamaindex.ai/llamaparse/changelog/2026-07/) | – | page-level | **yes, since 2026-07-15**: "an additional review pass" grades its own output; what it is compared against is not documented | – | – |
| [Mistral OCR](https://docs.mistral.ai/capabilities/document_ai/basic_ocr) | – | page, block or word (`confidence_scores_granularity`) | – | – | – |
| [Azure Document Intelligence](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/concept/accuracy-confidence), [Google Document AI](https://docs.cloud.google.com/document-ai/docs/handle-response), [AWS Textract](https://docs.aws.amazon.com/textract/latest/APIReference/API_Block.html) | – | per word or block (0–1; Textract 0–100) | – | – | – |
| [Reducto](https://docs.reducto.ai/parse/overview) | – | per block (e.g. `"high"`) | – | – | – |
| **MinerUPlus** | every word checked against the layer | – (instead: what was checked, corrected, not checked) | text layer + a second, independent reader + judges on page crops | `issues.json`, each with a page crop | `edits.json`, each with its source |

"–" means the tool's current docs do not describe the feature; "not documented" means we could not find a statement
either way.

In short:

- **Confidence scores are common**, especially in closed services. They are a model's estimate of its own reading:
  a misread with high confidence looks the same as a correct one.
- **Self-review has arrived** (LlamaParse, July 2026). But the documentation does not say against what the output is
  reviewed, and the result is a score, not a list of places.
- **We found no tool that**:
  - checks the output against independent evidence (the PDF's own text layer and a second reader);
  - keeps printed typos as printed instead of letting a model correct them;
  - returns the unresolved places with page crops, so that an agent can act on them.

Benchmarks are moving in the same direction. [ParseBench](https://arxiv.org/abs/2604.08538) (April 2026) scores
parsers for AI agents on content faithfulness and visual grounding, not text similarity, and finds that "no method
is consistently strong across all five dimensions".

## Measured so far

These numbers come from our own test sets: biomedical and computer-science papers in English, born-digital.
They are not a benchmark.

- **Recall of character errors** (216 errors planted in the text layer of 18 pages from 9 papers): 191 surfaced as
  disagreements; the judge chose the printed side for 182 of them, with 0 wrong.
- **Page-reading judge** (106 items: 34 printed typos, 12 real disagreements, 60 planted errors): 0 wrong among
  the items it decided. Undecided items (18) became issues.
- **Second reader**: of 203 planted errors on 9 papers, OXR found 187, MiniCPM-OCR 186, and both together 188. One
  second reader is enough, but one is needed: a judge alone, with no second reader, rejected 36% of correct lines.
- **Held-out papers** (6, not used during development): acceptance passed on 6/6. Of 87,624 compared tokens, 83,338
  agreed with the second reader.
- **Time**: about 4 minutes for a 27-page paper. About 2:40 of this is spent in the two readers; the checks take
  about 1 minute.

The full calibration is printed by `mineru-plus --calibration` (the same for every run of a version; each `report.json` records the version and commit).

## Limitations

- **Born-digital PDFs are where it is strongest.** On scanned pages there is no text layer, so the checks rely only
  on the second reader and the judges. The report lists these pages.
- **Figure contents are not verified** beyond the labels printed in the text layer.
- **Display equations** are compared after canonical LaTeX; complex layouts (stacked scripts, fractions) are not
  retyped.
- **It is slower than a single reader**, because the PDF is read twice and judges are called.

## Requirements

- Python ≥ 3.10, `pymupdf`, `pillow` (`pip install .`)
- Four external components, one per role. Each role is chosen in a config file. Any implementation that meets
  the role's requirement can be plugged in:

| Role | Requirement | Backends |
|---|---|---|
| `primary_reader` | structured block output per page with bounding boxes and block types (MinerU 4.x `structured_content.json`) | `mineru_kit` (the `mineru-kit` CLI), `command` (any program that writes the documented files), `gateway` |
| `second_reader` | reads the page **image** and not the text layer. We test this by planting a falsified hidden text layer: a valid second reader must print what the page shows. | `openai_vlm` (any OpenAI-compatible vision model), `command`, `gateway` |
| `decision_judge` | multimodal; answers closed choices with option probabilities | `openai` (any OpenAI-compatible endpoint), `gateway` |
| `page_judge` | multimodal; reads characters literally (does not autocorrect printed typos) | `openai`, `agy` (a CLI agent that reads image files) |

The file formats each backend must produce are documented in `mineru_plus/backends/__init__.py`. How you deploy
a backend is up to you.

### What we run

All results in this README come from this setup:

| Role | Component | Public source |
|---|---|---|
| `primary_reader` | MinerU 4.0.12, tier advanced | [opendatalab/MinerU](https://github.com/opendatalab/MinerU) |
| `second_reader` | OXR 1.0 | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) |
| `decision_judge` | d3-ultra (System One protocol) | [vllm-sr/d3-ultra](https://huggingface.co/vllm-sr/d3-ultra) |
| `page_judge` | Gemini 3.8 Flash, thinking high | Gemini API |

We reach the first three through our own tool gateway (`gateway` backend; `config.gateway.example.json`), and
Gemini through a CLI agent (`agy` backend).

## Configuration

Copy `config.example.json` to `mineru_plus.json` and fill in your services:

```json
{
  "primary_reader": {"backend": "mineru_kit", "command": "mineru-kit", "tier": "standard"},
  "second_reader":  {"backend": "openai_vlm", "base_url": "http://localhost:8000/v1", "model": "your-vision-model",
                     "api_key_env": "SECOND_READER_KEY"},
  "decision_judge": {"backend": "openai", "base_url": "https://api.example.com/v1", "model": "your-model",
                     "api_key_env": "JUDGE_KEY"},
  "page_judge":     {"backend": "openai", "base_url": "https://api.example.com/v1", "model": "your-vision-model",
                     "api_key_env": "JUDGE_KEY"}
}
```

Credentials never go into the file: `api_key_env` names the environment variable that holds the key. The file is
found via `--config PATH`, else `$MINERU_PLUS_CONFIG`, else `./mineru_plus.json`, else
`~/.config/mineru_plus/config.json`. A run without a second reader
still completes, and its report says the characters were not checked.

The judges may keep their answers across runs: pass `--cache DIR`, or set `$MINERU_PLUS_CACHE`, or add `"cache": DIR`
to a judge's entry (in that order of precedence; with none of them nothing is kept). A question asked again with the
same text, images and model is then answered as the first time, so rerunning a document changes only what a new
version of the checks asks differently, and asks the judges only that. The directory belongs to the caller: answers
never go out of date (the model, the question and the images are all in the key), so keep it as long as you like and
delete it whenever you like; a rerun after deleting it asks again, and a borderline question may then be answered
differently.

## Usage

```bash
pip install .
mineru-plus paper.pdf out/ --config mineru_plus.json
```

The command writes the output directory and prints a short receipt: where full.md and issues.json are, the open issues by kind, and what was not checked (`--print-report` prints `report.md` instead). Readers' outputs are cached in `out/readers/`, and
decision-judge answers are cached by question hash, so a rerun only asks what changed.

### Updates, and which code ran

Each `mineru-plus` call is a new process that loads the code installed or checked out at that moment. After a
`git pull` or `pip install`, the next call runs the new code; a call already running finishes on the code it started
with. An agent session that calls the command does not need restarting, but a Python process that imported
`mineru_plus` keeps the code it imported until it restarts. Every output says what ran: the first line of `report.md`
and of the receipt give the version and the git commit (`+dirty` when the checkout has uncommitted changes, `no
commit` for an installed copy outside a checkout), and `report.json` has them as `version` and `commit`. The commit is
read when the process starts, so updating the checkout during a run does not relabel that run. To see what the next
call will run:

```bash
python -c "from mineru_plus import run; print(run.VERSION, run.COMMIT)"
```

To point a quote back to the PDF (for a reader, or an agent citing the paper):

```bash
python -m mineru_plus.positions out/ "a quote copied from full.md" --crop quote.png
```

It prints the quote's offsets in `full.md`, its pages and boxes, and how each box was found: `layer` (the words'
own boxes in the text layer), `between` (text the layer does not hold, such as a formula, boxed by what is printed
between its neighbours), or `block` (the box of the reader's block, for text with no layer, such as a raster
table). `--crop` draws the boxes on the page. From Python, `positions.find(out_dir, quote)` returns the same.
On the 24 documents of our regression set, 95.7% of the text characters of `full.md` get `layer` boxes, 0.2%
`between` and 1.9% `block`; the rest (panel letters, short labels that occur elsewhere too) get none.

If you have the paper's source, pass it: the JATS XML of a journal article, the arXiv or publisher HTML, or the
LaTeX source (a `.tex` file, a directory or a `.tar.gz`); `--source` can be given more than once.

```bash
mineru-plus paper.pdf out/ --source paper.html
```

The source is the authors' text, not the page: it can be another version, and it renders formulas, symbols, list
markers and citations its own way. So it answers two questions, and only where the parse's words around the place
are its words too: how a word split at a line end is spelled (`well-documented` or `welldocumented`; the page prints
a hyphen at the line end either way, so neither the text layer nor a judge can tell), and which of two readings
that differ in Latin letters or digits the authors wrote, taken only where the text layer does not print the other
reading. It also finds split words both readers spelled alike against the source, which no disagreement brings up.
Nothing is downloaded; without `--source` the run is as before. `report.md` says what the source settled.
The source need not be the same version as the PDF, but a line-break spelling follows the source only where the
PDF's own mid-line usage of the word does not say otherwise; where the two disagree (an author manuscript against
the publisher's PDF) neither is taken and the place is an open issue. With `--source-same-version` (the
publisher's XML or HTML of the publisher's PDF) the source's spelling stands. Usage leaves the reference list out:
a cited title is spelled as its own authors spell it.
On 15 documents with a source (7 arXiv HTML, 8 JATS), compared with runs without it: 19 line-break spellings
changed to the source's (`under-represented`, `down-regulation`, `pretrained`), 1 formula letter corrected that the
judge had confirmed wrongly, 9 open disagreements settled where the page prints a typo or the judges were undecided;
the edits that the JATS and arXiv HTML versions contradict went from 11 (before the 11-02 fixes) to the 3 list
markers the page prints and the HTML has as markup.

## Roadmap

- [ ] Unwrap prose that the reader typed as math (`$( n = 210 ) ; I - T ,$`)
- [ ] Front-matter boxes (journal banners, "Edited by") kept out of `sections.json`

## License

Apache-2.0 (see `LICENSE`). `mineru_plus/check/confusables.txt` is derived from Unicode TR39 data under the
[Unicode License](https://www.unicode.org/license.txt).
