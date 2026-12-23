"""Write the request documents for the article's queries and live checks.

A cached response repeats its request, but the echo is not a sendable
request (see the README).  Each document here is built in two steps:
``request_from_echo`` recovers the intended parameters from the cached
response (selections from ``<request-parameters>``, changed options from
``<other-parameters>``), and ``complete_request`` lays them over the
request-form defaults of the dataset and switches every restricted Finder to
advanced mode.  Live-check documents then change one thing in such a
complete request.

Writes queries/replay/*.xml, queries/live_checks/*.xml and
analysis/expected_totals.json (from the cached responses in data/raw/api).

    python scripts/make_requests.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Dict

from wondercdc.encoding import Value, build_request_xml, bundled_defaults, complete_request, request_from_echo
from wondercdc.parse import WonderResponseError, parse_xml_table

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(os.environ.get("WONDER_RAW", ROOT / "data" / "raw"))
C71 = [f"C71.{i}" for i in range(10)]

QUERIES = {
    # name: (cached response, what it is used for)
    "q01_c71_by_year_d77": ("c71_resp_a1.xml", "reference total and age-adjusted rates, 1999-2020"),
    "q02_c71_year_by_code_d77": ("c71_resp_t4.xml", "correct encoding; suppressed rows hidden"),
    "q03_c71_value_elements_d77": ("c71_resp_t3.xml", "ten <value> elements under an advanced-mode Finder"),
    "q04_c719_year_by_code_d77": ("c71_resp_t1.xml", "response whose echo holds C71.9 only"),
    "q05_state_grouping_refused_d77": (None, "location grouping refused by the web service"),
    "q06_c71_year_by_age_d77": ("c71_resp_s1.xml", "age-specific counts for standardisation"),
    "q07_c71_by_year_d157": ("c71_resp_a3.xml", "reference total and age-adjusted rates, 2018-2024"),
    "q08_c71_year_by_code_d157": ("c71_resp_q9.xml", "overlap 2018-2020 with D77"),
    "q09_c71_year_by_age_d157": ("c71_resp_s4.xml", "age-specific counts for standardisation"),
    "q10_benign_uncertain_year_by_code_d77": ("c71_resp_q12.xml", "totals that include hidden rows"),
}


def cached(name: str) -> str:
    return (RAW / "api" / QUERIES[name][0]).read_text(encoding="utf-8", errors="replace")


def intended(name: str) -> Dict[str, Value]:
    return request_from_echo(cached(name))


def table_digest(text: str) -> str:
    """SHA-256 of every cell of the data table, whitespace removed."""
    i, j = text.find("<data-table"), text.find("</data-table>")
    return hashlib.sha256(re.sub(r"\s+", "", text[i:j]).encode()).hexdigest()


def write(folder: Path, name: str, params: Dict[str, Value], as_given: bool = False,
          extra: str = "") -> None:
    doc = build_request_xml(params, accept_datause_restrictions=True, as_given=as_given)
    doc = doc.replace("<parameter>", "\n<parameter>").replace("</request-parameters>",
                                                              extra + "\n</request-parameters>")
    (folder / f"{name}.xml").write_text(doc + "\n", encoding="utf-8")


def param(name: str, value: str) -> str:
    return f"\n<parameter><name>{name}</name><value>{value}</value></parameter>"


def replays() -> None:
    out = ROOT / "queries" / "replay"
    out.mkdir(parents=True, exist_ok=True)
    expected = {}
    for name, (src, purpose) in QUERIES.items():
        if src is None:
            # A refused request is not echoed.  The response names the refused
            # grouping (D77.V9-level1, states); the document is q01 grouped by it.
            p = dict(intended("q01_c71_by_year_d77"))
            p["B_1"] = "D77.V9-level1"
            write(out, name, complete_request(p))
            text = (RAW / "api" / "c71_resp_q8.xml").read_text(errors="replace")
        else:
            keep = name.startswith("q03")
            write(out, name, complete_request(intended(name), keep_value_lists=keep), as_given=keep)
            text = cached(name)
        entry: Dict[str, object] = {"dataset": "D157" if "d157" in name else "D77",
                                    "purpose": purpose}
        try:
            t = parse_xml_table(text)
            entry["data_rows"] = len(t.data_rows)
            # Sums and digests are stored only for tables without hidden rows.
            if not t.notices.suppressed_rows_hidden:
                entry["table_sha256"] = table_digest(text)
            entry["suppressed_rows_hidden"] = t.notices.suppressed_rows_hidden
            if not t.notices.suppressed_rows_hidden:
                entry["visible_deaths"] = t.column_sum()
        except WonderResponseError as err:
            entry["refused_with"] = err.messages[:1]
        expected[name] = entry
    (ROOT / "analysis" / "expected_totals.json").write_text(json.dumps(expected, indent=1) + "\n")


def live_checks() -> None:
    out = ROOT / "queries" / "live_checks"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.xml"):
        old.unlink()
    q01, q02, q07 = (intended(n) for n in ("q01_c71_by_year_d77", "q02_c71_year_by_code_d77",
                                           "q07_c71_by_year_d157"))
    full_q01, full_q02 = complete_request(q01), complete_request(q02)

    # L1: q02 with the ten codes as ten repeated V_D77.V2 parameters
    p = {k: v for k, v in full_q02.items() if k != "V_D77.V2"}
    write(out, "L1_repeated_parameter", p, extra="".join(param("V_D77.V2", c) for c in C71))
    # L2: years 2019 and 2020 as two <value> elements under an advanced-mode Finder;
    # L2r the same in reverse order
    for tag, ys in (("L2_year_value_elements", ["2019", "2020"]),
                    ("L2r_year_value_elements_reversed", ["2020", "2019"])):
        write(out, tag, complete_request({**q01, "V_D77.V1": ys}, keep_value_lists=True),
              as_given=True)
    # L3: grouping by the ICD-10 variable without a level code
    write(out, "L3_bare_hierarchical_group", {**full_q02, "B_2": "D77.V2"})
    # L4: q01 plus one parameter with an empty <value>
    write(out, "L4_empty_value", full_q01, extra=param("O_title", ""))
    # L5: the q01 echo merged over the form defaults without switching the Finder:
    # O_V2_fmode stays freg, F_D77.V2 stays *All*, the codes sit in V_D77.V2
    naive = dict(bundled_defaults("D77"))
    naive.update(q01)
    naive = {k: v for k, v in naive.items() if v not in ("", None)}
    write(out, "L5_echo_over_defaults", naive)
    # L5b: as L5 without the F_D77.V2 parameter
    write(out, "L5b_regular_mode_without_f", {k: v for k, v in naive.items() if k != "F_D77.V2"})
    # L6: age-adjusted rates printed to three decimal places (D77 and D157)
    write(out, "L6_precision_three_d77", {**full_q01, "O_precision": "3"})
    write(out, "L6b_precision_three_d157", {**complete_request(q07), "O_precision": "3"})
    # L8: q03 with the ten <value> elements in reverse order (C71.9 first)
    write(out, "L8_value_elements_reversed",
          complete_request({**q02, "V_D77.V2": C71[::-1]}, keep_value_lists=True), as_given=True)
    # L9: a multiple-cause selection (opioid codes T40.1, T40.2, T40.4 anywhere on the
    # certificate, all underlying causes), by year: one newline-delimited value (L9) and
    # three <value> elements (L9b)
    opioid = {"B_1": "D77.V1-level1", "M_1": "D77.M1", "M_2": "D77.M2", "M_3": "D77.M3",
              "V_D77.V13": ["T40.1", "T40.2", "T40.4"]}
    write(out, "L9_mcd_opioid_newline", complete_request(opioid))
    write(out, "L9b_mcd_opioid_value_elements", complete_request(opioid, keep_value_lists=True),
          as_given=True)
    # L9c: the first of the three codes alone, to identify what L9b applied
    write(out, "L9c_mcd_t401_only", complete_request({**opioid, "V_D77.V13": "T40.1"}))
    # L10: q02 with suppressed rows shown
    write(out, "L10_show_suppressed", {**full_q02, "O_show_suppressed": "true"})


if __name__ == "__main__":
    replays()
    live_checks()
    print("request documents written to queries/replay and queries/live_checks")
