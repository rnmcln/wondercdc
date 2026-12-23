"""Derive every quantity reported in the article from WONDER responses.

Reads the responses recorded on 31 July 2026 (data/raw/api, data/raw/form),
the live responses of 10 December 2026 to the documents in queries/replay and
queries/live_checks and queries/client_requests (data/raw/live), and the PubMed counts in
analysis/pubmed_counts.csv, and writes results/evidence.json.  The folder
data/raw can be replaced with the WONDER_RAW environment variable.

No suppressed count, and no difference from which a suppressed count or a sum
of suppressed counts could be obtained, is written: sums are recorded only for
tables that report no hidden suppressed rows.

    python analysis/evidence.py
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path

from wondercdc.checks import check_echo, check_returned_codes, hidden_cells, reconcile
from wondercdc.encoding import code_list, validate_request
from wondercdc.parse import (
    WonderResponseError,
    cell_status,
    is_processing_error,
    parse_count,
    parse_html_table,
    parse_number,
    parse_xml_table,
    request_echo,
    response_messages,
    table_notices,
)
from wondercdc.standardise import age_standardised_rate

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(os.environ.get("WONDER_RAW", ROOT / "data" / "raw"))
LIVE_DATE = "2026-12-10"
OUT = ROOT / "results"
C71 = [f"C71.{i}" for i in range(10)]
YEARS_D77 = [str(y) for y in range(1999, 2021)]


def read(rel: str) -> str:
    return (RAW / rel).read_text(encoding="utf-8", errors="replace")


def total(rel: str) -> int:
    return parse_count(parse_xml_table(read(rel)).total_row.values[0])


def pct(a: float, b: float, nd: int = 1) -> float:
    return round(100 * a / b, nd)


def behaviour_1() -> dict:
    correct = "api/c71_resp_a1.xml"
    multi = "api/c71_resp_t3.xml"
    single = "api/c71_resp_t1.xml"
    by_code = parse_xml_table(read("api/c71_resp_t4.xml"))
    code_totals = {}
    for r in by_code.data_rows:
        code_totals[r.labels[1].code] = code_totals.get(r.labels[1].code, 0) + parse_count(r.values[0])
    t_correct, t_multi, t_single = total(correct), total(multi), total(single)
    echo_multi = request_echo(read(multi))
    echo_single = request_echo(read(single))
    multi_table = parse_xml_table(read(multi))
    return {
        "deaths_correct_encoding": t_correct,
        "deaths_multiple_value_elements": t_multi,
        "deaths_single_code_response": t_single,
        "undercount_pct_multiple_value_elements": pct(t_correct - t_multi, t_correct),
        "undercount_pct_single_code_response": pct(t_correct - t_single, t_correct),
        "multi_echo_value_elements": len(echo_multi["V_D77.V2"]),
        "multi_echo_first_value": echo_multi["V_D77.V2"][0],
        "multi_echo_finder_mode": echo_multi["O_V2_fmode"][0],
        "multi_codes_returned": sorted({r.labels[1].code for r in multi_table.data_rows}),
        "multi_codes_missing": check_returned_codes(multi_table, C71, 1),
        "multi_echo_problems": [p.message for p in check_echo(
            {"V_D77.V2": C71, "O_V2_fmode": "fadv"}, read(multi))],
        "single_echo_selection": echo_single["V_D77.V2"],
        "code_total_C71.0": code_totals["C71.0"],
        "code_total_C71.9": code_totals["C71.9"],
        "share_unspecified_C71.9_pct": pct(code_totals["C71.9"], sum(code_totals.values())),
        "correct_echo_problems": [p.message for p in check_echo(
            {"V_D77.V2": code_list(C71), "O_V2_fmode": "fadv"}, read("api/c71_resp_t4.xml"))],
    }


def behaviour_3() -> dict:
    text = read("api/c71_resp_q8.xml")
    return {"processing_error": is_processing_error(text), "messages": response_messages(text)}


def behaviour_4() -> dict:
    pages = sorted((RAW / "form").glob("*.html"))
    pattern = r'action="/controller/datarequest/D\d+;jsessionid='
    with_session = [p.name for p in pages if re.search(pattern, p.read_text(errors="replace"))]
    return {"form_pages": len(pages), "form_pages_with_session_in_action_path": len(with_session)}


def behaviour_5() -> dict:
    text = read("api/c71_resp_test.xml")
    return {"bytes": len(text.encode()), "processing_error": is_processing_error(text),
            "messages": response_messages(text)}


def behaviour_6() -> dict:
    t = parse_xml_table(read("api/c71_resp_t4.xml"))
    missing = hidden_cells(t, [(y, c) for y in YEARS_D77 for c in C71])
    rec = reconcile(t, total("api/c71_resp_a1.xml"), hidden=len(missing))
    out = {
        "cells_expected": len(YEARS_D77) * len(C71),
        "cells_returned": len(t.data_rows),
        "cells_hidden": len(missing),
        "notices": t.notices.messages,
        "reference_total": total("api/c71_resp_a1.xml"),
        "reconcile_status": rec.status,
        "hidden_deaths_upper_bound": rec.max_hidden_deaths,
        "shortfall_upper_bound_pct": round(100 * rec.max_hidden_deaths / total("api/c71_resp_a1.xml"), 3),
    }
    # all recorded API tables: how often rows were hidden and what happened to the totals
    tables = hidden = in_totals = withheld = disabled = none = 0
    for p in sorted((RAW / "api").glob("*.xml")):
        text = p.read_text(errors="replace")
        if "<data-table" not in text:
            continue
        tables += 1
        n = table_notices(text)
        if not n.suppressed_rows_hidden:
            none += 1
            continue
        hidden += 1
        if n.hidden_values_in_totals:
            in_totals += 1
        elif n.totals_unavailable:
            withheld += 1
        elif any(m.startswith("Totals and Percent of Total are disabled") for m in n.messages):
            disabled += 1
    out.update({"api_tables": tables, "api_tables_with_suppressed_rows_hidden": hidden,
                "hidden_totals_include_hidden_rows": in_totals,
                "hidden_totals_withheld_for_suppression": withheld,
                "hidden_totals_disabled_cause_list": disabled,
                "api_tables_without_hidden_rows": none})
    # year-by-age tables: age groups absent per year
    by_age = {}
    for rel in ("api/c71_resp_s1.xml", "api/c71_resp_s4.xml"):
        tb = parse_xml_table(read(rel))
        counts: dict = {}
        for r in tb.data_rows:
            counts[r.labels[0].text] = counts.get(r.labels[0].text, 0) + 1
        by_age[rel] = {"years": len(counts), "years_missing_a_stratum": sorted(
            y for y, k in counts.items() if k < 11), "cells_hidden": sum(11 - k for k in counts.values()),
            "cells_expected": 11 * len(counts)}
    out["year_by_age"] = by_age
    # interactive form tables requested with suppressed rows shown
    shown = {}
    for name in ("mets_w_det_bone.html", "mets_w_det_cns.html", "mets_w_det_den.html",
                 "mets_w_det_liv.html"):
        text = read(f"form/{name}")
        tbl = parse_html_table(text, 5)
        status = [cell_status(r.values[0]) for r in tbl.data_rows if r.values]
        shown[name] = {"rows": len(status), "suppressed": status.count("suppressed")}
    rows = sum(v["rows"] for v in shown.values())
    supp = sum(v["suppressed"] for v in shown.values())
    out.update({"five_way_form_tables": shown, "five_way_rows": rows,
                "five_way_suppressed_rows": supp, "five_way_suppressed_pct": pct(supp, rows)})
    return out


def validation() -> dict:
    # 1. transports agree: state sums from the form against the API national total
    form = parse_html_table(read("form/c71_w_st3.html"), 2)
    state_sum = {}
    state_rows = {}
    for r in form.data_rows:
        code = r.labels[1].code
        state_sum[code] = state_sum.get(code, 0) + parse_count(r.values[0])
        state_rows[code] = state_rows.get(code, 0) + 1
    api = parse_xml_table(read("api/c71_resp_t4.xml"))
    api_code = {}
    for r in api.data_rows:
        api_code[r.labels[1].code] = api_code.get(r.labels[1].code, 0) + parse_count(r.values[0])
    jurisdictions = len({r.labels[0].code for r in form.data_rows})
    # 2. D77 and D157 agree for 2018 to 2020
    def by_year_code(rel):
        tbl = parse_xml_table(read(rel))
        return {r.key(): parse_count(r.values[0]) for r in tbl.data_rows
                if r.labels[0].text in ("2018", "2019", "2020")}
    d77, d157 = by_year_code("api/c71_resp_t4.xml"), by_year_code("api/c71_resp_q9.xml")
    year77 = {r.labels[0].text: parse_count(r.values[0])
              for r in parse_xml_table(read("api/c71_resp_a1.xml")).data_rows}
    year157 = {r.labels[0].text: parse_count(r.values[0])
               for r in parse_xml_table(read("api/c71_resp_a3.xml")).data_rows}
    overlap_years = {y: (year77[y], year157[y]) for y in ("2018", "2019", "2020")}
    # 3. age-adjusted rates recomputed from age-specific counts
    def aamr_check(by_age_rel, year_rel):
        strata = {}
        for r in parse_xml_table(read(by_age_rel)).data_rows:
            strata.setdefault(r.labels[0].text, {})[r.labels[1].text] = (
                parse_count(r.values[0]), parse_number(r.values[1]))
        rows = []
        for r in parse_xml_table(read(year_rel)).data_rows:
            year = r.labels[0].text
            sr = age_standardised_rate(strata[year])
            rows.append({"year": year, "printed": parse_number(r.values[3]),
                         "recomputed": round(sr.rate, 3),
                         "agrees_at_printed_precision": round(sr.rate, 1) == parse_number(r.values[3]),
                         "strata_used": 11 - len(sr.skipped), "absent_strata": list(sr.skipped)})
        return rows, strata
    aamr77, strata77 = aamr_check("api/c71_resp_s1.xml", "api/c71_resp_a1.xml")
    aamr157, strata157 = aamr_check("api/c71_resp_s4.xml", "api/c71_resp_a3.xml")
    allrows = aamr77 + aamr157
    complete = [r for r in allrows if not r["absent_strata"]]
    others = [r for r in complete if r["agrees_at_printed_precision"]]
    distinct = {r["year"]: r for r in allrows}          # 2018-2020 appear in both files
    return {
        "transport_C71.9_form_state_sum": state_sum["C71.9"],
        "transport_C71.9_api_total": api_code["C71.9"],
        "transport_C71.9_jurisdictions": state_rows["C71.9"],
        "transport_jurisdictions": jurisdictions,
        "overlap_cells_compared": len(d77),
        "overlap_cells_identical": sum(d77[k] == d157.get(k) for k in d77),
        "overlap_year_totals": overlap_years,
        "overlap_years_aamr_identical": all(
            next(a["printed"] for a in aamr77 if a["year"] == y)
            == next(b["printed"] for b in aamr157 if b["year"] == y) for y in ("2018", "2019", "2020")),
        "aamr_d77": aamr77, "aamr_d157": aamr157,
        "aamr_d77_checked": len(aamr77),
        "aamr_d77_agreeing": sum(r["agrees_at_printed_precision"] for r in aamr77),
        "aamr_d157_checked": len(aamr157),
        "aamr_d157_agreeing": sum(r["agrees_at_printed_precision"] for r in aamr157),
        "aamr_calendar_years": len(distinct),
        "aamr_calendar_years_agreeing": sum(r["agrees_at_printed_precision"] for r in distinct.values()),
        "aamr_disagreements": [r for r in allrows if not r["agrees_at_printed_precision"]],
        "aamr_year_rates_with_absent_stratum": [f"D77 {r['year']}" for r in aamr77 if r["absent_strata"]]
        + [f"D157 {r['year']}" for r in aamr157 if r["absent_strata"]],
        "aamr_max_abs_diff_complete_agreeing": round(max(
            abs(r["recomputed"] - r["printed"]) for r in others), 3),
        "_strata": {"D77": strata77, "D157": strata157},
    }


def publications() -> dict:
    with open(ROOT / "analysis" / "pubmed_counts.csv") as fh:
        rows = list(csv.DictReader(fh))
    series = {int(r["year"]): int(r["cdc_wonder_or_fullname_tiab"]) for r in rows}
    narrow = {int(r["year"]): int(r["cdc_wonder_tiab"]) for r in rows}
    full = {y: v for y, v in series.items() if y <= 2025}
    return {"search_date": "2026-12-10", "series": series, "series_cdc_wonder_only": narrow,
            "total_2000_2026": sum(series.values()),
            "share_since_2023_pct": pct(sum(v for y, v in series.items() if y >= 2023), sum(series.values())),
            "total_2000_2025": sum(full.values()),
            "share_2023_2025_of_2000_2025_pct": pct(sum(v for y, v in full.items() if y >= 2023),
                                                    sum(full.values()))}


def inventory() -> dict:
    api = sorted((RAW / "api").glob("*.xml"))
    form = sorted((RAW / "form").glob("*.html"))
    refused = 0
    for p in api:
        try:
            parse_xml_table(p.read_text(errors="replace"))
        except WonderResponseError:
            refused += 1
    sha = {p.relative_to(RAW).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
           for p in api + form}
    return {"api_responses": len(api), "api_without_table": refused, "form_responses": len(form),
            "sha256": sha}


# --------------------------------------------------------------------------- live
REPLAY_SOURCES = {
    "q01_c71_by_year_d77": "c71_resp_a1.xml", "q02_c71_year_by_code_d77": "c71_resp_t4.xml",
    "q03_c71_value_elements_d77": "c71_resp_t3.xml", "q04_c719_year_by_code_d77": "c71_resp_t1.xml",
    "q05_state_grouping_refused_d77": "c71_resp_q8.xml", "q06_c71_year_by_age_d77": "c71_resp_s1.xml",
    "q07_c71_by_year_d157": "c71_resp_a3.xml", "q08_c71_year_by_code_d157": "c71_resp_q9.xml",
    "q09_c71_year_by_age_d157": "c71_resp_s4.xml",
    "q10_benign_uncertain_year_by_code_d77": "c71_resp_q12.xml",
}


def read_request(path: Path) -> tuple:
    """Parameters of a request document; a name given several times or with several
    <value> elements maps to a list.  Also returns the names that were repeated."""
    text = path.read_text(encoding="utf-8")
    params: dict = {}
    repeated = set()
    for name, body in re.findall(r"<parameter>\s*<name>(.*?)</name>(.*?)</parameter>", text, re.S):
        vals = [html.unescape(v) for v in re.findall(r"<value>(.*?)</value>", body, re.S)]
        if name in params:
            repeated.add(name)
            prev = params[name] if isinstance(params[name], list) else [params[name]]
            params[name] = prev + vals
        else:
            params[name] = vals[0] if len(vals) == 1 else (vals if vals else "")
    return params, repeated


def table_digest(text: str) -> str:
    i, j = text.find("<data-table"), text.find("</data-table>")
    return hashlib.sha256(re.sub(r"\s+", "", text[i:j]).encode()).hexdigest()


def two_digits(x: float) -> float:
    """Rounded to two significant digits."""
    return float(f"{x:.2g}")


def summarise(text: str, sent: dict) -> dict:
    """What a live response returned, without any figure from which a suppressed
    count could be derived."""
    found = validate_request(sent)
    out: dict = {"validate_request_errors": [p.message for p in found if p.severity == "error"],
                 "validate_request_warnings": [p.message for p in found if p.severity == "warning"]}
    try:
        t = parse_xml_table(text)
    except WonderResponseError as err:
        out.update({"table": False, "messages": err.messages,
                    "echo_problems": []})
        return out
    n = t.notices
    out.update({
        "table": True, "messages": n.messages, "rows": len(t.data_rows),
        "suppressed_rows_hidden": n.suppressed_rows_hidden,
        "columns": list(t.columns),
        "first_column_labels": sorted({r.labels[0].key for r in t.data_rows if r.labels}),
        "echo_problems": [p.message for p in check_echo(sent, text)],
        "selection_messages": [m for m in n.messages if not m.startswith(("Rows with", "Totals"))],
    })
    if len(t.columns) > 1:
        out["second_column_codes"] = sorted({r.labels[1].key for r in t.data_rows})
    shown = sum(cell_status(r.values[0]) == "suppressed" for r in t.data_rows)
    out["suppressed_cells_shown"] = shown
    if not n.suppressed_rows_hidden and not shown:
        out["deaths"] = t.column_sum()
        if t.total_row is not None:
            out["printed_total"] = parse_count(t.total_row.values[0])
    return out


def live(strata: dict) -> dict:
    folder = RAW / "live"
    if not folder.is_dir():
        return {}
    out: dict = {"date": LIVE_DATE, "replays": {}, "checks": {}}
    for name, src in REPLAY_SOURCES.items():
        path = folder / f"{name}.xml"
        if not path.exists():
            continue
        sent, _ = read_request(ROOT / "queries" / "replay" / f"{name}.xml")
        new, old = path.read_text(errors="replace"), read(f"api/{src}")
        entry = summarise(new, sent)
        if "<data-table" in old:
            entry["identical_to_recorded"] = table_digest(new) == table_digest(old)
        else:
            entry["identical_to_recorded"] = (not entry["table"]
                                              and entry["messages"][:1] == response_messages(old)[:1])
        out["replays"][name] = entry
    for path in sorted((ROOT / "queries" / "live_checks").glob("*.xml")):
        resp = folder / path.name
        if not resp.exists():
            continue
        sent, repeated = read_request(path)
        entry = summarise(resp.read_text(errors="replace"), sent)
        entry["repeated_parameters"] = sorted(repeated)
        out["checks"][path.stem] = entry
    # the document the R package wonderapi builds for a C71 underlying-cause
    # restriction in D76 (analysis/wonderapi_request.R), and the same intent
    # completed by wondercdc over wonderapi's own form defaults
    out["client_requests"] = {}
    completed_deaths = None
    for path in sorted((ROOT / "queries" / "client_requests").glob("*.xml")):
        resp = folder / path.name
        if not resp.exists():
            continue
        sent, _ = read_request(path)
        entry = summarise(resp.read_text(errors="replace"), sent)
        entry["sent_O_V2_fmode"] = sent.get("O_V2_fmode")
        if path.stem.startswith("wondercdc_"):      # recorded below as a rounded ratio only
            completed_deaths = entry.pop("deaths", None)
        out["client_requests"][path.stem] = entry
    out["sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in sorted(folder.glob("*.xml"))}
    reps = out["replays"]
    out["replays_identical"] = sum(r["identical_to_recorded"] for r in reps.values())
    out["replays_sent"] = len(reps)
    chk = out["checks"]
    ref = reps.get("q01_c71_by_year_d77", {}).get("deaths")

    def share(key: str) -> float | None:
        d = chk.get(key, {}).get("deaths")
        return None if d is None or not ref else round(100 * d / ref, 1)
    derived = {"reference_deaths_q01": ref}
    if "q03_c71_value_elements_d77" in reps:
        derived["q03_deaths"] = reps["q03_c71_value_elements_d77"].get("deaths")
        derived["q03_codes"] = reps["q03_c71_value_elements_d77"].get("second_column_codes")
        derived["q03_pct"] = (round(100 * derived["q03_deaths"] / ref, 1)
                              if derived.get("q03_deaths") and ref else None)
    for key in ("L1_repeated_parameter", "L8_value_elements_reversed", "L5_echo_over_defaults"):
        if key in chk:
            derived[f"{key}_pct_of_q01"] = share(key)
    q01_live = folder / "q01_c71_by_year_d77.xml"
    if q01_live.exists() and "L2_year_value_elements" in chk:
        by_year = {r.labels[0].text: parse_count(r.values[0])
                   for r in parse_xml_table(q01_live.read_text(errors="replace")).data_rows}
        ref_years = by_year["2019"] + by_year["2020"]
        derived["years_2019_2020_reference"] = ref_years
        for key in ("L2_year_value_elements", "L2r_year_value_elements_reversed"):
            d = chk.get(key, {}).get("deaths")
            derived[f"{key}_pct"] = None if d is None else round(100 * d / ref_years, 1)
    if "L9_mcd_opioid_newline" in chk and "L9b_mcd_opioid_value_elements" in chk:
        a, b = chk["L9_mcd_opioid_newline"].get("deaths"), chk["L9b_mcd_opioid_value_elements"].get("deaths")
        derived["opioid_newline_deaths"], derived["opioid_elements_deaths"] = a, b
        derived["opioid_elements_pct"] = round(100 * b / a, 1) if a and b else None
        if "L9c_mcd_t401_only" in chk:
            c = chk["L9c_mcd_t401_only"].get("deaths")
            derived["opioid_first_code_only_deaths"] = c
            derived["opioid_elements_equal_first_code_only"] = c is not None and c == b
    cr = out["client_requests"]
    if "wonderapi_D76_ucd_c71" in cr and "wondercdc_D76_ucd_c71" in cr:
        a, b = cr["wonderapi_D76_ucd_c71"].get("deaths"), completed_deaths
        derived["d76_wonderapi_deaths"] = a
        derived["d76_multiple_of_completed"] = two_digits(a / b) if a and b else None
    l5 = chk.get("L5_echo_over_defaults", {}).get("deaths")
    derived["L5_multiple_of_q01"] = two_digits(l5 / ref) if l5 and ref else None
    # reconciliation of the table with suppressed cells shown (L10) against the
    # q01 total: only the classification and the bound are recorded
    l10 = folder / "L10_show_suppressed.xml"
    if l10.exists() and ref:
        rec = reconcile(parse_xml_table(l10.read_text(errors="replace")), ref)
        derived["L10_reconcile_status"] = rec.status
        derived["L10_suppressed_cells_shown"] = rec.suppressed_cells_shown
        derived["L10_max_suppressed_deaths"] = rec.max_suppressed_deaths
    out["derived"] = derived
    # first attempt of 10 December 2026: documents built from the echo alone
    # (selections from <request-parameters> plus <other-parameters>), version 0.1 of
    # the live checks; every one was refused
    first = sorted((RAW / "live_echo_only").glob("*.xml"))
    if first:
        msgs = {}
        for path in first:
            m = response_messages(path.read_text(errors="replace"))
            msgs[path.stem] = [x.split(".")[0] for x in m]
        out["echo_only_documents"] = {
            "sent": len(first),
            "refused": sum("<data-table" not in p.read_text(errors="replace") for p in first),
            "first_messages": msgs}
    # age-adjusted rates printed to three decimals (L6, L6b) against the recomputation,
    # exact and with WONDER's rounding of age-specific rates to one decimal place
    for key, ds in (("L6_precision_three_d77", "D77"), ("L6b_precision_three_d157", "D157")):
        resp = folder / f"{key}.xml"
        if not resp.exists():
            continue
        rows = []
        for r in parse_xml_table(resp.read_text(errors="replace")).data_rows:
            year = r.labels[0].text
            exact = age_standardised_rate(strata[ds][year])
            if not exact.complete:
                # years with a hidden stratum are not compared at this precision: the
                # difference would bound the suppressed count too closely
                rows.append({"year": year, "complete_strata": False})
                continue
            wonder = age_standardised_rate(strata[ds][year], rate_decimals=1)
            printed = parse_number(r.values[3])
            rows.append({"year": year, "complete_strata": True, "printed_3dp": printed,
                         "exact_3dp": round(exact.rate, 3), "wonder_method_3dp": round(wonder.rate, 3),
                         "abs_diff_exact": round(abs(exact.rate - printed), 4),
                         "wonder_method_matches": round(wonder.rate, 3) == printed,
                         "exact_1dp": round(exact.rate, 1), "printed_1dp": round(printed + 1e-9, 1)})
        comp = [r for r in rows if r["complete_strata"]]
        out[key] = {"rows": rows, "complete_years": len(comp),
                    "years_with_absent_stratum": [r["year"] for r in rows if not r["complete_strata"]],
                    "max_abs_diff_exact": max(r["abs_diff_exact"] for r in comp) if comp else None,
                    "wonder_method_matches": sum(r["wonder_method_matches"] for r in comp),
                    "exact_and_printed_differ_at_1dp": [r["year"] for r in comp
                                                        if r["exact_1dp"] != r["printed_1dp"]]}
    return out


def main() -> None:
    if not (RAW / "api").is_dir():
        sys.exit(f"cached responses not found in {RAW}; see README")
    val = validation()
    strata = val.pop("_strata")
    result = {
        "behaviour_1_multivalue": behaviour_1(),
        "behaviour_3_location": behaviour_3(),
        "behaviour_4_session": behaviour_4(),
        "behaviour_5_empty_value": behaviour_5(),
        "behaviour_6_suppression": behaviour_6(),
        "validation": val,
        "live": live(strata),
        "publications": publications(),
        "inventory": inventory(),
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "evidence.json").write_text(json.dumps(result, indent=1, sort_keys=False))
    print(json.dumps({k: v for k, v in result.items() if k != "inventory"}, indent=1)[:6000])


if __name__ == "__main__":
    main()
