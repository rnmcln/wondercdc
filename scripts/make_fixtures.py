"""Build the trimmed test fixtures in tests/fixtures from cached responses.

The full responses carry about 150 kB of form metadata each.  The fixtures
keep what the tests read: the title, messages, request echo, the finder-mode
and display options, the dataset element (for one fixture) and the results
table.

The fixtures are minimal extracts of aggregate public tables, trimmed so that
no suppressed count is shown or can be derived from them.  The years to remove
are worked out from the responses.  Values that are kept are not altered.
``tests/test_fixture_disclosure.py`` and ``tests/test_printed_totals.py`` check
the result.

Usage:  python scripts/make_fixtures.py [RAW_DIR]
RAW_DIR defaults to data/raw (see README, "Cached responses").
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from wondercdc import parse_xml_table
from wondercdc.parse import parse_count

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures"

API = {
    "api_year_by_code.xml": ("c71_resp_t4.xml", True),
    "api_multi_value_elements.xml": ("c71_resp_t3.xml", False),
    "api_single_code.xml": ("c71_resp_t1.xml", False),
    "api_year_totals.xml": ("c71_resp_a1.xml", False),
    "api_year_by_age.xml": ("c71_resp_s1.xml", False),
    "api_show_all_labels.xml": ("c71_resp_q12.xml", False),
    "api_d157_year_by_code.xml": ("c71_resp_q9.xml", False),
    "api_location_refused.xml": ("c71_resp_q8.xml", False),
    "api_processing_error.xml": ("c71_resp_test.xml", False),
}
FORM = {"form_state_by_code.html": "c71_w_st3.html"}

# trimmed copies of live responses of 10 December 2026 (data/raw/live)
LIVE = {
    "live_echo_over_defaults.xml": "L5_echo_over_defaults.xml",
    "live_value_elements_reversed.xml": "L8_value_elements_reversed.xml",
    "live_bare_hierarchical_group.xml": "L3_bare_hierarchical_group.xml",
    "live_regular_mode_without_f.xml": "L5b_regular_mode_without_f.xml",
    "live_show_suppressed.xml": "L10_show_suppressed.xml",
    "live_d76_wonderapi_request.xml": "wonderapi_D76_ucd_c71.xml",
}

# Fixture: response with the year totals for the same selection.  Only years whose
# rows add up to the total are kept.
COMPLETE_YEARS_ONLY = {
    "api_year_by_code.xml": "c71_resp_a1.xml",
    "api_year_by_age.xml": "c71_resp_a1.xml",
    "api_d157_year_by_code.xml": "c71_resp_a3.xml",
}
# In the other years this fixture keeps only the cells marked Suppressed.
SUPPRESSED_ONLY = {"live_show_suppressed.xml": "c71_resp_a1.xml"}
# The layout test needs only part of this table.
KEEP_CODES = {"api_show_all_labels.xml": ("D32", "D42", "D43")}
# Form rows kept: all C71.9 rows (no state hidden) and all rows of one state.
FORM_KEEP_CODE, FORM_KEEP_STATE = "C71.9", "Alabama (01)"

KEEP_OPTIONS = re.compile(r"O_V\d+_fmode|O_show_\w+|O_precision|O_aar\w*")


def trim_api(text: str, keep_dataset: bool) -> str:
    def grab(pattern: str) -> str:
        m = re.search(pattern, text, re.S)
        return m.group(0) if m else ""

    parts = ['<?xml version="1.0"?>', "<page>", grab(r"<title>.*?</title>")]
    parts += re.findall(r"<message>.*?</message>", text, re.S)
    if keep_dataset:
        parts.append(grab(r"<dataset\b.*?</dataset>"))
    req = grab(r"<request-parameters>.*?</request-parameters>")
    if req:
        parts.append("<request>" + req + "</request>")
    other = re.search(r"<other-parameters>(.*?)</other-parameters>", text, re.S)
    if other:
        kept = [m.group(0) for m in re.finditer(
            r'<parameter code="([^"]+)"[^>]*>.*?</parameter>', other.group(1), re.S)
            if KEEP_OPTIONS.fullmatch(m.group(1))]
        parts.append("<other-parameters>" + "".join(kept) + "</other-parameters>")
    table = grab(r"<data-table\b.*?</data-table>")
    if "included in the totals" in " ".join(re.findall(r"<message>.*?</message>", text, re.S)):
        table = blank_totals(table)
    parts.append(table)
    parts.append("</page>")
    return "\n".join(p for p in parts if p) + "\n"


def year_of(label: str) -> str:
    """The year in a WONDER year label, such as ``2024 `` or ``2024 (provisional)``."""
    m = re.match(r"\s*(\d{4})(?!\d)", label)
    return m.group(1) if m else ""


def incomplete_years(text: str, totals: str) -> set:
    """Years whose displayed deaths do not add up to the total of the year."""
    shown: dict = {}
    for r in parse_xml_table(text).data_rows:
        year = year_of(r.labels[0].text)
        if not year:
            raise ValueError(f"year label not recognised: {r.labels[0].text!r}")
        shown[year] = shown.get(year, 0) + (parse_count(r.values[0]) or 0)
    want = {year_of(r.labels[0].text): parse_count(r.values[0])
            for r in parse_xml_table(totals).data_rows}
    return {year for year, n in shown.items() if want.get(year) != n}


def split_rows(table: str) -> tuple:
    """(text before the rows, [(year of the row, row)]); the year carries over a row span."""
    rows, year = [], ""
    for row in re.findall(r"<r>.*?</r>", table, re.S):
        m = re.match(r'<r><c l="([^"]*)"', row)
        if m and year_of(m.group(1)):
            year = year_of(m.group(1))
        elif re.match(r'<r><c c="1"/>', row) is None and re.match(r'<r><c c="', row):
            year = ""                                    # grand total
        rows.append((year, row))
    return table.split("<r>", 1)[0], rows


def drop_years(table: str, years: set) -> str:
    """Remove the rows (and the subtotal) of the given years."""
    head, rows = split_rows(table)
    return head + "\n".join(row for year, row in rows if year not in years) + "\n</data-table>"


def keep_suppressed_only(table: str, years: set) -> str:
    """In the given years keep only the data rows whose count is ``Suppressed``,
    each with its own year label; other years are left as they are."""
    head, rows = split_rows(table)
    out = []
    for year, row in rows:
        if year not in years:
            out.append(row)
            continue
        count = re.search(r'<c v="([^"]*)"', row)       # first measure: deaths
        if re.match(r'<r><c c="\d+"', row) or not count or count.group(1) != "Suppressed":
            continue
        body = re.sub(r'^<r><c l="[^"]*" r="\d+"/>', "<r>", row)
        out.append(body.replace("<r>", f'<r><c l="{year}" r="1"/>', 1))
    return head + "\n".join(out) + "\n</data-table>"


def keep_codes(table: str, prefixes: tuple) -> str:
    """Remove the data rows of ICD-10 codes with other prefixes (tables that repeat every label)."""
    head, rows = split_rows(table)
    kept = [row for _, row in rows
            if all(c.startswith(prefixes) for c in re.findall(r'cd="([^"]+)"', row))]
    return head + "\n".join(kept) + "\n</data-table>"


def check_years(name: str, text: str, years: set) -> None:
    """Stop if the library's own parser still finds a count in one of the years."""
    for r in parse_xml_table(text).rows:
        labels = " ".join(lab.text or "" for lab in r.labels)
        if any(y in labels for y in years) and parse_count(r.values[0]) is not None:
            raise ValueError(f"{name}: a removed year is still shown")


def blank_totals(table: str) -> str:
    """Remove the figures of subtotal and total rows (they include hidden rows).
    With ``show-all-labels`` a subtotal row starts with the labels it closes."""
    return re.sub(r'(<r>(?:<c l="[^"]*"[^>]*/>)*<c c="\d+"/>)(.*?)(</r>)',
                  lambda m: m.group(1) + re.sub(r'dt="[^"]*"', 'dt=""', m.group(2)) + m.group(3),
                  table, flags=re.S)


def trim_form(text: str) -> str:
    action = re.search(r'action="(/controller/datarequest/D\d+;jsessionid=)[^"]*"', text)
    messages = re.findall(r'<div class="error-message">.*?</div>', text, re.S)
    criteria = "\n".join(messages)
    start = text.find("Deaths")
    tbody = re.search(r"<tbody>.*?</tbody>", text[start:], re.S)
    if tbody:
        body = tbody.group(0)
        kept, state = [], ""
        for tr in re.findall(r"<tr\b.*?</tr>", body, re.S):
            cells = re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", tr, re.S)
            labels = [re.sub(r"<[^>]+>|\s+", " ", c).strip() for c in cells]
            spans = re.search(r'rowspan="(\d+)"', tr)
            if spans or (labels and re.search(r"\(\d{2}\)$", labels[0])):
                state = labels[0]
            code_cell = next((lab for lab in labels if re.match(r"C71\.\d", lab)), "")
            if state == FORM_KEEP_STATE:
                kept.append(tr)                       # the block keeps its row span
            elif code_cell.startswith(FORM_KEEP_CODE):
                # a C71.9 row taken out of its block carries its own state label
                if not (labels and labels[0] == state):
                    tr = re.sub(r"(<tr\b[^>]*>)", r'\1<th class="v">%s</th>' % state, tr, count=1)
                kept.append(re.sub(r' rowspan="\d+"', "", tr))
        body = "<tbody>" + "\n".join(kept) + "</tbody>"
    else:
        body = ""
    head = '<form method="post" action="%sREDACTED">' % action.group(1) if action else "<form>"
    return ("<html><body>\n" + head + "</form>\n<div>" + criteria + "</div>\n"
            "<table><thead><tr><th>State</th><th>Underlying Cause of death</th>"
            "<th>Deaths</th><th>Population</th><th>Crude Rate</th></tr></thead>\n"
            + body + "\n</table></body></html>\n")


def main(raw: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    def api(src: str) -> str:
        return (raw / "api" / src).read_text(encoding="utf-8")

    sources = [(name, raw / "api" / src, keep) for name, (src, keep) in API.items()]
    sources += [(name, raw / "live" / src, False) for name, src in LIVE.items()]
    for name, path, keep in sources:
        if not path.exists() and name in LIVE:
            continue
        text = path.read_text(encoding="utf-8")
        trimmed = trim_api(text, keep)
        table = re.search(r"<data-table\b.*?</data-table>", trimmed, re.S)
        if table:
            new, years = table.group(0), set()
            if name in COMPLETE_YEARS_ONLY:
                years = incomplete_years(text, api(COMPLETE_YEARS_ONLY[name]))
                new = drop_years(new, years)
            if name in SUPPRESSED_ONLY:
                years = incomplete_years(text, api(SUPPRESSED_ONLY[name]))
                new = keep_suppressed_only(new, years)
            if name in KEEP_CODES:
                new = keep_codes(new, KEEP_CODES[name])
            trimmed = trimmed.replace(table.group(0), new)
            check_years(name, trimmed, years)
        (OUT / name).write_text(trimmed, encoding="utf-8")
    for name, src in FORM.items():
        text = (raw / "form" / src).read_text(encoding="utf-8", errors="replace")
        (OUT / name).write_text(trim_form(text), encoding="utf-8")
    print(f"wrote {len(list(OUT.glob('*.*')))} fixtures to {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "raw")
