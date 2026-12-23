"""Compare re-run responses with the tables recorded on 31 July 2026.

    python analysis/check_totals.py

Reads data/raw/live/q*.xml (written by scripts/rerun_queries.py) and
analysis/expected_totals.json, and reports for each query whether the data
table is identical cell for cell, and otherwise whether the number of rows and
the visible deaths agree.  For tables with hidden suppressed rows only the
number of rows is tracked; analysis/evidence.py compares their cells with the
recorded responses.  Differences are expected after WONDER revises a
data file; the report says which figure moved.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from wondercdc.parse import WonderResponseError, parse_xml_table

ROOT = Path(__file__).resolve().parents[1]


def table_digest(text: str) -> str:
    i, j = text.find("<data-table"), text.find("</data-table>")
    return hashlib.sha256(re.sub(r"\s+", "", text[i:j]).encode()).hexdigest()


def main() -> int:
    expected = json.loads((ROOT / "analysis" / "expected_totals.json").read_text())
    folder = ROOT / "data" / "raw" / "live"
    failures = 0
    for name, exp in expected.items():
        path = folder / f"{name}.xml"
        if not path.exists():
            print(f"{name}: not re-run")
            continue
        text = path.read_text(errors="replace")
        try:
            t = parse_xml_table(text)
        except WonderResponseError as err:
            ok = "refused_with" in exp and err.messages[:1] == exp["refused_with"][:1]
            print(f"{name}: refused ({'as recorded' if ok else 'UNEXPECTED: ' + '; '.join(err.messages)})")
            failures += not ok
            continue
        if "table_sha256" in exp and table_digest(text) == exp["table_sha256"]:
            print(f"{name}: identical to the recorded table")
            continue
        got = {"data_rows": len(t.data_rows)}
        if not t.notices.suppressed_rows_hidden:
            got["visible_deaths"] = t.column_sum()
        diffs = [k for k, v in got.items() if k in exp and exp[k] != v]
        if "table_sha256" not in exp and not diffs:
            print(f"{name}: number of rows as recorded (suppressed rows hidden; cells not compared)")
            continue
        print(f"{name}: table differs; " + (f"{', '.join(diffs)} changed" if diffs
                                            else "row count and visible deaths unchanged"))
        failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
