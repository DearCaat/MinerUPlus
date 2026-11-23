"""jev request files keep each image once, by sha256 and file, after the run."""
import base64, hashlib, json
from mineru_plus.check import jev


def test_images_written_once_and_named_by_sha(tmp_path):
    png = b"\x89PNG\r\n\x1a\nfake"
    uri = "data:image/png;base64," + base64.b64encode(png).decode()
    fin = tmp_path / "t_in.jsonl"
    fin.write_text("\n".join(json.dumps({"id": f"q|{o}", "state": "s", "images": [uri]}) for o in ("a", "b")) + "\n")
    jev._keep_images_once(fin, tmp_path / "images")
    h = hashlib.sha256(png).hexdigest()
    rows = [json.loads(l) for l in fin.read_text().splitlines()]
    assert [r["images"] for r in rows] == [[{"sha256": h, "file": f"images/{h}.png"}]] * 2
    assert (tmp_path / "images" / f"{h}.png").read_bytes() == png
    assert [p.name for p in (tmp_path / "images").iterdir()] == [f"{h}.png"]
