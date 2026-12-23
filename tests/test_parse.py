import pytest

from wondercdc.parse import (
    WonderResponseError,
    cell_status,
    is_processing_error,
    parse_count,
    parse_html_table,
    parse_interval,
    parse_number,
    parse_xml_table,
    request_echo,
    response_messages,
    table_notices,
    to_int,
)

C71 = [f"C71.{i}" for i in range(10)]


def test_rowspan_labels_are_carried(fixture_text):
    t = parse_xml_table(fixture_text("api_year_by_code.xml"))
    assert t.columns == ("D77.V1-level1", "D77.V2-level3")
    keys = [r.key() for r in t.data_rows]
    assert keys[0] == ("1999", "C71.0")
    assert keys[1] == ("1999", "C71.1")            # year carried down, not dropped
    assert len({k[1] for k in keys}) == 10
    assert len({k[0] for k in keys}) == 17          # 1999 to 2020 less five trimmed years
    assert all(len(r.values) == 3 for r in t.data_rows)


def test_subtotal_and_total_rows_are_classified(fixture_text):
    t = parse_xml_table(fixture_text("api_single_code.xml"))
    kinds = [r.kind for r in t.rows]
    assert kinds.count("data") == 22 and kinds.count("subtotal") == 22 and kinds.count("total") == 1
    assert t.total_row.values[0] == "293,565"
    assert t.column_sum() == 293565                 # subtotals not double counted


def test_show_all_labels_layout(fixture_text):
    t = parse_xml_table(fixture_text("api_show_all_labels.xml"))
    assert t.data_rows[0].key() == ("1999", "D32.0")
    sub = [r for r in t.rows if r.kind == "subtotal"]
    assert sub[0].labels[0].text == "1999" and sub[0].labels[1].text is None
    # totals include the hidden suppressed rows; the fixture omits their figures
    assert t.notices.hidden_values_in_totals
    assert t.total_row is not None and parse_count(t.total_row.values[0]) is None
    assert len(sub) == 22 and all(parse_count(r.values[0]) is None for r in sub)


def test_ncols_inferred_or_given(fixture_text):
    text = fixture_text("api_year_totals.xml")
    assert parse_xml_table(text).columns == ("D77.V1-level1",)
    assert parse_xml_table(text, ncols=1).total_row.values[0] == "315,538"


def test_missing_table_raises_with_messages(fixture_text):
    text = fixture_text("api_location_refused.xml")
    with pytest.raises(WonderResponseError) as err:
        parse_xml_table(text)
    assert "Only national data are available" in str(err.value)
    assert is_processing_error(text)
    empty = fixture_text("api_processing_error.xml")
    with pytest.raises(WonderResponseError) as err:
        parse_xml_table(empty)
    assert err.value.messages == []


def test_request_echo_preserves_value_elements(fixture_text):
    echo = request_echo(fixture_text("api_multi_value_elements.xml"))
    assert echo["V_D77.V2"] == C71
    assert echo["O_V2_fmode"] == ["fadv"]
    echo = request_echo(fixture_text("api_year_by_code.xml"))
    assert echo["V_D77.V2"] == ["\n".join(C71)]


def test_notices_report_hidden_rows(fixture_text):
    n = table_notices(fixture_text("api_year_by_code.xml"))
    assert n.suppressed_rows_hidden and n.totals_unavailable and not n.zero_rows_hidden
    n = table_notices(fixture_text("api_year_totals.xml"))
    assert not n.suppressed_rows_hidden
    assert response_messages("<page><message><![CDATA[a <b>b</b>]]></message></page>") == ["a b"]


def test_form_table_labels_split_and_notices(fixture_text):
    t = parse_html_table(fixture_text("form_state_by_code.html"), 2)
    first = t.data_rows[0]
    assert first.labels[0].code == "01" and first.labels[0].text == "Alabama"
    assert first.labels[1].code == "C71.0"
    assert len({r.labels[0].code for r in t.data_rows}) == 51
    # Alabama has eight of ten codes: two were suppressed and hidden
    alabama = [r for r in t.data_rows if r.labels[0].code == "01"]
    assert len(alabama) == 8 and alabama[1].labels[0].text == "Alabama"   # row span carried
    assert {r.labels[1].code for r in t.data_rows if r.labels[0].code != "01"} == {"C71.9"}
    assert t.notices.suppressed_rows_hidden and t.notices.zero_rows_hidden


@pytest.mark.parametrize("text,code,label", [
    ("Alabama (01)", "01", "Alabama"),
    ("Autauga County, AL (01001)", "01001", "Autauga County, AL"),
    ("C71.9 (Brain, unspecified - Malignant neoplasms)", "C71.9",
     "Brain, unspecified - Malignant neoplasms"),
    ("Micropolitan (Nonmetro)", None, "Micropolitan (Nonmetro)"),
    ("Medical Facility - Inpatient", None, "Medical Facility - Inpatient"),
])
def test_form_label_splitting(text, code, label):
    from wondercdc.parse import _split_label
    lab = _split_label(text)
    assert (lab.code, lab.text) == (code, label)


def test_form_table_without_results_raises():
    with pytest.raises(WonderResponseError):
        parse_html_table("<html><body>Data Use Restrictions</body></html>", 2)


@pytest.mark.parametrize("value,status", [
    ("1,234", "value"), ("4.5", "value"), ("4.0%", "value"), ("(4.3 - 4.7)", "value"),
    ("Suppressed", "suppressed"), ("Unreliable", "unreliable"), ("12.1 (Unreliable)", "unreliable"),
    ("Not Applicable", "not_applicable"), ("Missing", "missing"), ("", "empty"), (None, "empty"),
    ("n/a", "other"),
])
def test_cell_status(value, status):
    assert cell_status(value) == status


def test_markers_never_become_zero():
    for marker in ("Suppressed", "Unreliable", "Not Applicable", "Missing", "", None):
        assert parse_count(marker) is None
        assert parse_number(marker) is None
    assert to_int("315,538") == 315538
    assert parse_number("12.1 (Unreliable)") == 12.1
    assert parse_number("4.0%") == 4.0
    assert parse_number("6,746,356,647") == 6746356647.0
    assert parse_interval("(4.3 - 4.7)") == (4.3, 4.7)
    assert parse_interval("Unreliable") is None
