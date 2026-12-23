"""Send the request documents in queries/ to the live WONDER web service.

Responses are written to data/raw/live/ (not tracked).  Requests are sent one
at a time, 60 seconds apart by default; intervals below 30 seconds are refused.
CDC's API page asks automated clients to send queries in series and suggests
about two minutes between queries for bulk use.  Sending requests means
accepting the CDC WONDER data use restrictions
(https://wonder.cdc.gov/datause.html).

After each request the response is parsed: a processing error is reported
with WONDER's messages, so that a refused request is visible at once.

    python scripts/rerun_queries.py                   # queries/replay (q01 to q10)
    python scripts/rerun_queries.py --live-checks     # queries/live_checks
    python scripts/rerun_queries.py --client-requests # queries/client_requests (D76)
    python scripts/rerun_queries.py --interval 120 q01_c71_by_year_d77
"""
from __future__ import annotations

import argparse
import re
import sys
import urllib.request
from pathlib import Path

from wondercdc.encoding import encode_post_body
from wondercdc.pacing import MinimumInterval
from wondercdc.parse import WonderResponseError, parse_xml_table

ROOT = Path(__file__).resolve().parents[1]
URL = "https://wonder.cdc.gov/controller/datarequest/{dataset}"
DEFAULT_INTERVAL = 60.0
MIN_INTERVAL = 30.0


def dataset_of(doc: str) -> str:
    m = re.search(r"<value>(D\d+)\.M1</value>", doc)
    if not m:
        raise ValueError("cannot tell the dataset from the request document")
    return m.group(1)


def send(doc: str, timeout: float = 900) -> str:
    # The document already carries accept_datause_restrictions; the separate
    # POST field is sent as well, as on CDC's API page.
    req = urllib.request.Request(
        URL.format(dataset=dataset_of(doc)), data=encode_post_body(doc, True),
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def describe(text: str) -> str:
    try:
        t = parse_xml_table(text)
    except WonderResponseError as err:
        return "NO TABLE: " + " | ".join(err.messages[:4])
    notes = [m for m in t.notices.messages if m.startswith("Rows with suppressed")]
    return f"table with {len(t.data_rows)} data rows" + ("; suppressed rows hidden" if notes else "")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("names", nargs="*", help="query names (default: all in the folder)")
    ap.add_argument("--live-checks", action="store_true", help="send queries/live_checks/")
    ap.add_argument("--client-requests", action="store_true",
                    help="send queries/client_requests/ (wonderapi and wondercdc documents, D76)")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                    help="seconds between requests (default %(default)s, minimum 30)")
    args = ap.parse_args(argv)
    if args.interval < MIN_INTERVAL:
        ap.error(f"--interval must be at least {MIN_INTERVAL:.0f} seconds")
    folder = ROOT / "queries" / ("live_checks" if args.live_checks else
                                 "client_requests" if args.client_requests else "replay")
    files = sorted(folder.glob("*.xml"))
    if args.names:
        files = [f for f in files if f.stem in args.names]
    out = ROOT / "data" / "raw" / "live"
    out.mkdir(parents=True, exist_ok=True)
    pace = MinimumInterval(args.interval)
    for f in files:
        pace.wait()
        try:
            text = send(f.read_text())
        except OSError as err:
            print(f"{f.stem}: request failed ({err})", file=sys.stderr)
            continue
        (out / f"{f.stem}.xml").write_text(text)
        print(f"{f.stem}: {describe(text)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
