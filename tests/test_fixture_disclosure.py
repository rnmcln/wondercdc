"""The tracked fixtures and totals must not show or give a suppressed count."""
import json
from pathlib import Path

import pytest

from wondercdc.parse import WonderResponseError, parse_count, parse_html_table, parse_xml_table

FIXTURES = Path(__file__).parent / "fixtures"
C71 = {f"C71.{i}" for i in range(10)}


def tables():
    for path in sorted(FIXTURES.iterdir()):
        text = path.read_text(encoding="utf-8")
        try:
            yield path.name, parse_html_table(text, 2) if path.suffix == ".html" else parse_xml_table(text)
        except WonderResponseError:
            continue


def by_year(table):
    out: dict = {}
    for r in table.data_rows:
        out.setdefault(r.labels[0].text.strip(), []).append(r)
    return out


def test_no_fixture_shows_a_count_of_one_to_nine():
    names = []
    for name, t in tables():
        names.append(name)
        for r in t.rows:
            n = parse_count(r.values[0])
            assert n is None or n == 0 or n >= 10, name
    assert len(names) == 12


def test_totals_that_include_hidden_rows_are_blank():
    checked = 0
    for name, t in tables():
        if t.notices.hidden_values_in_totals:
            checked += 1
            assert all(parse_count(r.values[0]) is None for r in t.rows if r.kind != "data"), name
    assert checked == 1


@pytest.mark.parametrize("name", ["api_year_by_code.xml", "api_d157_year_by_code.xml",
                                  "live_show_suppressed.xml"])
def test_a_year_shows_all_ten_codes_or_no_count(fixture_text, name):
    for rows in by_year(parse_xml_table(fixture_text(name))).values():
        codes = {r.labels[1].code for r in rows}
        assert codes == C71 or all(parse_count(r.values[0]) is None for r in rows)


def test_age_groups_add_up_to_the_year_total(fixture_text):
    total = {r.labels[0].text: parse_count(r.values[0])
             for r in parse_xml_table(fixture_text("api_year_totals.xml")).data_rows}
    years = by_year(parse_xml_table(fixture_text("api_year_by_age.xml")))
    assert years
    complete = [sum(parse_count(r.values[0]) for r in rows) == total[y] for y, rows in years.items()]
    assert all(complete)


def test_expected_totals_hold_no_sum_or_digest_of_a_table_with_hidden_rows():
    path = Path(__file__).resolve().parents[1] / "analysis" / "expected_totals.json"
    for name, entry in json.loads(path.read_text(encoding="utf-8")).items():
        if entry.get("suppressed_rows_hidden"):
            assert not {"table_sha256", "visible_deaths"} & set(entry), name
