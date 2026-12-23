from wondercdc.checks import (
    check_echo,
    check_returned_codes,
    hidden_cells,
    max_suppressed_deaths,
    reconcile,
    suppressed_cells,
)
from wondercdc.encoding import code_list, validate_request
from wondercdc.parse import parse_count, parse_xml_table

C71 = [f"C71.{i}" for i in range(10)]
YEARS = [str(y) for y in range(1999, 2021)]


def test_multi_value_elements_detected_from_echo(fixture_text):
    """Ten codes sent as ten <value> elements: WONDER applies only C71.0."""
    text = fixture_text("api_multi_value_elements.xml")
    problems = check_echo({"V_D77.V2": C71, "O_V2_fmode": "fadv"}, text)
    assert any("only the first ('C71.0')" in p.message for p in problems)
    t = parse_xml_table(text)
    assert check_returned_codes(t, C71, column=1) == C71[1:]
    assert t.column_sum() == 3889


def test_correct_encoding_returns_all_codes(fixture_text):
    text = fixture_text("api_year_by_code.xml")
    assert check_echo({"V_D77.V2": code_list(C71), "O_V2_fmode": "fadv"}, text) == []
    t = parse_xml_table(text)
    assert check_returned_codes(t, C71, column=1) == []


def test_echo_mismatch_reported(fixture_text):
    text = fixture_text("api_single_code.xml")     # echo holds C71.9 only
    problems = check_echo({"V_D77.V2": code_list(C71)}, text)
    assert problems and "missing" in problems[0].message


def test_three_encodings_give_three_totals(fixture_text):
    correct = parse_xml_table(fixture_text("api_year_totals.xml"))
    single = parse_xml_table(fixture_text("api_single_code.xml"))
    multi = parse_xml_table(fixture_text("api_multi_value_elements.xml"))
    totals = [parse_count(t.total_row.values[0]) for t in (correct, single, multi)]
    assert totals == [315538, 293565, 3889]


def _with_hidden_row(table, drop):
    """A copy of a table with one data row removed, as if WONDER had hidden it."""
    from wondercdc.parse import Table, TableNotices
    rows = [r for r in table.rows if r.key() != drop]
    return Table(table.columns, rows, TableNotices(suppressed_rows_hidden=True))


def test_hidden_cells_listed(fixture_text):
    t = parse_xml_table(fixture_text("api_year_by_code.xml"))
    years = sorted({r.labels[0].text for r in t.data_rows})
    assert hidden_cells(t, [(y, c) for y in years for c in C71]) == []
    t2 = _with_hidden_row(t, ("2019", "C71.5"))
    assert hidden_cells(t2, [(y, c) for y in years for c in C71]) == [("2019", "C71.5")]


def test_reconciliation_classifies_without_exposing_the_gap(fixture_text):
    """The gap equals the sum of the hidden cells and must not be returned."""
    t = parse_xml_table(fixture_text("api_year_by_code.xml"))
    years = {r.labels[0].text for r in t.data_rows}
    totals = parse_xml_table(fixture_text("api_year_totals.xml"))
    reference = sum(parse_count(r.values[0]) for r in totals.data_rows if r.labels[0].text in years)
    assert reconcile(t, reference).status == "agrees"
    # a hidden row holding more than nine deaths is outside the suppression bound
    t2 = _with_hidden_row(t, ("2019", "C71.9"))
    rec = reconcile(t2, reference, hidden=1)
    assert rec.status == "unexplained" and rec.max_hidden_deaths == max_suppressed_deaths(1) == 9
    assert reconcile(t2, reference).status == "declared_shortfall"
    public = [a for a in dir(rec) if not a.startswith("_")]
    assert not {"difference", "fraction_missing", "table_sum", "reference_total"} & set(public)


def test_within_bound_when_shortfall_fits_hidden_cells():
    from wondercdc.parse import Label, Row, Table, TableNotices
    rows = [Row((Label(None, "2019"),), ("120",)), Row((Label(None, "2020"),), ("130",))]
    t = Table(("year",), rows, TableNotices(suppressed_rows_hidden=True))
    assert reconcile(t, 255, hidden=1).status == "within_bound"
    assert reconcile(t, 265, hidden=1).status == "unexplained"
    assert reconcile(t, 245, hidden=1).status == "unexplained"       # table above reference
    t.notices.suppressed_rows_hidden = False
    assert reconcile(t, 255, hidden=1).status == "unexplained"       # no hidden-row notice


def test_shown_suppressed_cells_count_toward_the_bound(fixture_text):
    """With O_show_suppressed=true (live L10) suppressed cells are printed as
    Suppressed, no hidden-row notice is given, and the table sum falls short of
    the reference by the suppressed deaths.  The fixture keeps the five
    Suppressed cells and no visible cell of their years; the reference totals
    here are constructed around the visible sum, so no count is derived."""
    t = parse_xml_table(fixture_text("live_show_suppressed.xml"))
    assert not t.notices.suppressed_rows_hidden
    assert suppressed_cells(t) == 5 and len(t.data_rows) == 175
    visible = t.column_sum()
    for gap in (5, 30, 45):                          # one to nine deaths per cell
        rec = reconcile(t, visible + gap)
        assert rec.status == "within_bound" and rec.explained
        assert rec.suppressed_cells_shown == 5 and rec.max_suppressed_deaths == 45
    assert reconcile(t, visible + 46).status == "unexplained"     # above nine per cell
    assert reconcile(t, visible + 4).status == "unexplained"      # below one per cell
    assert reconcile(t, visible).status == "unexplained"
    public = [a for a in dir(reconcile(t, visible + 5)) if not a.startswith("_")]
    assert not {"difference", "fraction_missing", "table_sum", "reference_total"} & set(public)


def test_shown_and_hidden_suppressed_cells_share_one_bound():
    from wondercdc.parse import Label, Row, Table, TableNotices
    rows = [Row((Label(None, "2019"),), ("120",)), Row((Label(None, "2020"),), ("Suppressed",))]
    t = Table(("year",), rows, TableNotices(suppressed_rows_hidden=True))
    assert reconcile(t, 138, hidden=1).status == "within_bound"      # 18 <= 9 x (1 + 1)
    assert reconcile(t, 139, hidden=1).status == "unexplained"
    assert reconcile(t, 139).status == "declared_shortfall"          # hidden cells not counted


def test_hidden_cells_set_the_lower_limit_of_the_shortfall():
    """Each hidden suppressed cell holds at least one death."""
    from wondercdc.parse import Label, Row, Table, TableNotices
    rows = [Row((Label(None, "2019"),), ("120",)), Row((Label(None, "2020"),), ("130",))]
    t = Table(("year",), rows, TableNotices(suppressed_rows_hidden=True))
    assert reconcile(t, 252, hidden=3).status == "unexplained"       # 2 < 1 x 3
    assert reconcile(t, 253, hidden=3).status == "within_bound"
    t.notices.zero_rows_hidden = True                                # a hidden cell may be zero
    assert reconcile(t, 252, hidden=3).status == "within_bound"


def test_wonderapi_d76_request_flagged_before_and_after_sending(fixture_text):
    """wonderapi's document for a C71 restriction in D76 keeps O_V2_fmode=freg
    with F_D76.V2=*All*; the live response (all causes, no message) echoes the
    codes and the regular mode."""
    text = fixture_text("live_d76_wonderapi_request.xml")
    sent = {"B_1": "D76.V1-level1", "V_D76.V2": code_list(C71), "O_V2_fmode": "freg",
            "F_D76.V2": "*All*"}
    assert any(p.severity == "error" and "ignores this selection" in p.message
               for p in validate_request(sent))
    assert any("ignores V_" in p.message for p in check_echo(sent, text))
    t = parse_xml_table(text)
    assert len(t.data_rows) == 22 and not t.notices.messages


def test_regular_mode_f_selection_is_not_a_false_positive(fixture_text):
    """F_ is never echoed; a regular-mode selection is reported under V_."""
    text = fixture_text("api_year_by_code.xml")
    sent = {"O_V2_fmode": "freg", "F_D77.V2": C71}
    assert check_echo(sent, text) == []


def test_v_selection_under_regular_mode_flagged(fixture_text):
    text = fixture_text("api_year_by_code.xml")
    problems = check_echo({"O_V2_fmode": "freg", "F_D77.V2": "*All*",
                           "V_D77.V2": code_list(C71)}, text)
    assert problems and "ignores V_" in problems[0].message


def test_d77_and_d157_agree_in_overlap_years(fixture_text):
    """The two final files give identical counts by year and code for 2018 to 2020."""
    def counts(name):
        t = parse_xml_table(fixture_text(name))
        return {r.key(): parse_count(r.values[0]) for r in t.data_rows
                if r.labels[0].text in ("2018", "2019", "2020")}
    a = counts("api_year_by_code.xml")
    b = counts("api_d157_year_by_code.xml")
    assert a and a == b


def test_echo_over_defaults_is_flagged(fixture_text):
    """Live response of 10 December 2026: the q01 echo merged over the form defaults.

    O_V2_fmode stayed 'freg' and F_D77.V2 '*All*'; the service ignored the ten
    codes in V_D77.V2 and returned all causes of death, with no message, while
    the echo still listed the codes.
    """
    text = fixture_text("live_echo_over_defaults.xml")
    t = parse_xml_table(text)
    assert t.notices.messages == [] and parse_count(t.total_row.values[0]) > 50_000_000
    from wondercdc.parse import request_echo
    assert request_echo(text)["V_D77.V2"] == ["\n".join(C71)]
    problems = check_echo({"V_D77.V2": code_list(C71)}, text)      # mode read from the echo
    assert problems and "ignores V_" in problems[0].message


def test_refusal_messages_are_surfaced(fixture_text):
    """A regular-mode Finder without its F_ parameter is refused with a message."""
    import pytest

    from wondercdc.parse import WonderResponseError
    with pytest.raises(WonderResponseError) as err:
        parse_xml_table(fixture_text("live_regular_mode_without_f.xml"))
    assert err.value.messages[0].startswith("No values were selected for UCD")


def test_value_elements_in_reverse_order_apply_the_first_code(fixture_text):
    """Live response of 10 December 2026 (L8): the ten codes as ten <value>
    elements in reverse order.  Only C71.9, now first, was applied, which gives
    a plausible national series; the echo check reports it."""
    text = fixture_text("live_value_elements_reversed.xml")
    t = parse_xml_table(text)
    assert {r.labels[1].code for r in t.data_rows} == {"C71.9"}
    assert t.notices.messages == []
    problems = check_echo({"V_D77.V2": C71[::-1], "O_V2_fmode": "fadv"}, text)
    assert any("only the first ('C71.9')" in p.message for p in problems)
    assert check_returned_codes(t, C71, column=1) == C71[:9]


def test_bare_hierarchical_group_is_refused_and_caught_before_sending(fixture_text):
    """Live response of 10 December 2026 (L3): grouping by D77.V2 without a level
    code is refused with a message; validate_request reports it beforehand."""
    import pytest

    from wondercdc import validate_request
    from wondercdc.parse import WonderResponseError
    with pytest.raises(WonderResponseError) as err:
        parse_xml_table(fixture_text("live_bare_hierarchical_group.xml"))
    assert err.value.messages[0].startswith("Any by-variables picked from")
    problems = validate_request({"B_1": "D77.V1-level1", "B_2": "D77.V2"})
    assert any(p.severity == "error" and "level suffix" in p.message for p in problems)
