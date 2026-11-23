"""What the command prints and how report.md lists the checks: short, nothing a caller acts on left out."""
from mineru_plus import run

REPORT = {"version": "0.5.17", "commit": "abc", "input": "/x/paper.pdf",
          "scope": {"pages": 3, "pages_without_text_layer": [], "blocks_by_type": {}}, "readers": {"mineru": {}, "oxr": {}},
          "figures": {"figures": 0, "transcriptions_dropped": 0, "figures_without_text_layer": 0},
          "checks": {"punctuation": {"once": 0, "twice": 0, "summary": "0 places"},
                     "tables": {"tables": 2, "summary": "2 tables checked"},
                     "roi": {"placed": 0, "missing": [{"id": 1}], "summary": "1 not placed"},
                     "characters": {"edits_written": 7, "summary": "7 corrections"}},
          "backends": {}, "calibration": {"version": "0.5.17", "print": "mineru-plus --calibration"},
          "open_issues": 3, "open_issues_by_kind": {"table": 2, "disagreement": 1},
          "unchecked": ["page headers: checked against the text layer only"]}


def test_receipt_names_paths_counts_and_what_was_not_checked():
    t = run.receipt(REPORT, "/o")
    assert "/o/full.md (7 written by mineru_plus" in t and "open issues: 3 in /o/issues.json: table 2, disagreement 1" in t
    assert "page headers: checked against the text layer only" in t and "/o/report.md" in t
    assert "2 tables checked" not in t and len(t) < 600


def test_report_lists_checks_that_found_nothing_in_one_line_and_not_the_calibration():
    t = run.render(REPORT)
    assert "- found nothing: punctuation (" in t and "0 places" not in t
    assert "- tables: 2 tables checked" in t and "- roi: 1 not placed" in t      # a finding listed: not 'nothing'
    assert "`mineru-plus --calibration` prints it" in t and "character check recall" not in t


def test_calibration_is_printed_on_request(capsys):
    run.main(["--calibration"])
    out = capsys.readouterr().out
    assert out.startswith("# mineru_plus ") and "character check recall" in out
