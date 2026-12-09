"""Independently check the example's public output after rendering."""
import csv
import json
import math
from pathlib import Path
import re
import sys

inputs, output = map(Path, sys.argv[1:])
metrics = json.loads((output / "图表指标.json").read_text(encoding="utf8"))
contract = json.loads((output / "输入核验.json").read_text(encoding="utf8"))
html = (output / "主报告.html").read_text(encoding="utf8")
bundle = json.loads(re.search(r'id="report-bundle">(.*?)</script>', html, re.S)[1])
assert len(bundle["charts"]) == 8
assert len(bundle["library"]) == 19
assert len(list((output / "单图HTML").glob("*.html"))) == 8
for name, view in bundle["library"].items():
    path = output / "图表" / name
    assert path.read_text(encoding="utf8") == view
    assert path.with_suffix(".svg").stat().st_size > 100
    assert path.with_suffix(".png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

with (inputs / "global_nav.csv").open(encoding="utf8") as stream:
    nav_rows = list(csv.DictReader(stream))
assert contract["global_rows"] == len(nav_rows) == 1200
previous = 1.0
for index, sample in enumerate(("sample1", "sample2", "sample3", "oos")):
    last = float(nav_rows[(index + 1) * 300 - 1]["eq_Q5"])
    expected = (last / previous) ** (252 / 300) - 1
    actual = metrics["performance"][sample]["eq_Q5"]
    assert actual["n_return_days"] == 300
    assert math.isclose(actual["cagr"], expected, abs_tol=1e-12)
    assert metrics["samples"][sample]["ic"]["20"]["rank"]["n"] == 280
    assert metrics["samples"][sample]["ic"]["250"]["rank"]["t"] is None
    previous = last
print("Verified 8 report cards, 19 views and exports, 4 independently calculated CAGRs, and IC coverage.")
