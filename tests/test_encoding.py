import html
import re

import pytest

from wondercdc.encoding import (
    RequestError,
    build_request_xml,
    check_group_by,
    code_list,
    complete_request,
    encode_post_body,
    form_defaults,
    request_from_echo,
    split_selection,
    validate_request,
    years,
)
from wondercdc.specs import load_spec

C71 = [f"C71.{i}" for i in range(10)]


def values_of(xml: str, name: str):
    m = re.search(r"<parameter><name>%s</name>(.*?)</parameter>" % re.escape(name), xml, re.S)
    return [html.unescape(v) for v in re.findall(r"<value>(.*?)</value>", m.group(1), re.S)] if m else None


def test_advanced_finder_list_becomes_one_newline_value():
    xml = build_request_xml({"V_D77.V2": C71, "O_V2_fmode": "fadv"})
    assert values_of(xml, "V_D77.V2") == ["\n".join(C71)]
    assert xml.count("<name>V_D77.V2</name>") == 1


def test_finder_variable_without_mode_uses_bundled_spec():
    # D77.V2 uses a Finder, so a list is treated as an advanced-mode selection
    xml = build_request_xml({"V_D77.V2": ["C71.0", "C71.9"], "B_1": "D77.V1-level1"})
    assert values_of(xml, "V_D77.V2") == ["C71.0\nC71.9"]


def test_regular_finder_and_select_lists_keep_separate_values():
    xml = build_request_xml({"F_D77.V1": ["2019", "2020"], "O_V1_fmode": "freg",
                             "V_D77.V7": ["F", "M"]})
    assert values_of(xml, "F_D77.V1") == ["2019", "2020"]
    assert values_of(xml, "V_D77.V7") == ["F", "M"]


def test_empty_parameters_are_dropped():
    xml = build_request_xml({"O_title": "", "V_D77.V5": [], "M_1": "D77.M1", "X": None})
    assert "O_title" not in xml and "V_D77.V5" not in xml and "<name>X<" not in xml
    assert values_of(xml, "M_1") == ["D77.M1"]


def test_values_are_xml_escaped():
    xml = build_request_xml({"O_title": "A & B <test>"})
    assert "A &amp; B &lt;test&gt;" in xml


def test_accept_parameter_and_post_body():
    xml = build_request_xml({"M_1": "D77.M1"}, accept_datause_restrictions=True)
    assert values_of(xml, "accept_datause_restrictions") == ["true"]
    body = encode_post_body(xml).decode()
    assert body.startswith("request_xml=%3Crequest-parameters%3E")
    assert body.endswith("&accept_datause_restrictions=true")


def test_years_and_code_list():
    assert years(2003, 2005) == "2003\n2004\n2005"
    assert code_list([" C71.0 ", "", "C71.9"]) == "C71.0\nC71.9"
    with pytest.raises(ValueError):
        code_list([])
    with pytest.raises(ValueError):
        code_list(["C71.0\nC71.1"])
    with pytest.raises(ValueError):
        years(2020, 2019)


def test_split_selection_reads_every_form():
    assert split_selection("C71.0\nC71.9") == ["C71.0", "C71.9"]
    assert split_selection(["C71.0", "C71.9"]) == ["C71.0", "C71.9"]
    assert split_selection(None) == []


def test_group_by_requires_level_suffix():
    with pytest.raises(ValueError):
        check_group_by(["D77.V2"], hierarchical=["D77.V2"])
    check_group_by(["D77.V2-level3"], hierarchical=["D77.V2"])
    with pytest.raises(ValueError):
        check_group_by(["D157.V1"], spec=load_spec("D157"))


def severities(problems):
    return {(p.parameter, p.severity) for p in problems}


def test_validate_flags_bare_hierarchical_group_and_bad_level():
    probs = validate_request({"B_1": "D77.V2", "B_2": "D77.V1-level9"})
    assert ("B_1", "error") in severities(probs)
    assert ("B_2", "error") in severities(probs)


def test_validate_flags_location_for_api_only():
    params = {"B_1": "D77.V9-level1", "V_D77.V19": ["1", "2"], "V_D77.V9": "*All*"}
    api = validate_request(params)
    assert ("B_1", "error") in severities(api)
    assert ("V_D77.V19", "error") in severities(api)
    assert ("V_D77.V9", "error") not in severities(api)
    assert not [p for p in validate_request(params, transport="form") if p.severity == "error"]


def test_validate_flags_selection_in_parameter_the_finder_ignores():
    probs = validate_request({"V_D77.V2": "C71.0\nC71.9", "O_V2_fmode": "freg"})
    assert ("V_D77.V2", "error") in severities(probs)
    probs = validate_request({"F_D77.V2": ["C71.0"], "O_V2_fmode": "fadv"})
    assert ("F_D77.V2", "error") in severities(probs)


def test_validate_warns_on_comma_separated_selection_and_empty_values():
    probs = validate_request({"V_D77.V2": "C71.0, C71.9", "O_V2_fmode": "fadv", "O_title": ""})
    assert ("V_D77.V2", "warning") in severities(probs)
    assert ("O_title", "warning") in severities(probs)


def test_validate_flags_duplicate_grouping_and_can_raise():
    with pytest.raises(RequestError) as err:
        validate_request({"B_1": "D77.V7", "B_2": "D77.V7"}, raise_on_error=True)
    assert "already used" in str(err.value)


def test_correct_request_passes_validation():
    params = complete_request({"B_1": "D77.V1-level1", "B_2": "D77.V2-level3",
                               "V_D77.V2": C71, "V_D77.V1": years(1999, 2020),
                               "O_show_suppressed": "true"})
    assert validate_request(params) == []


def test_minimal_request_is_incomplete():
    """A request without the form defaults is refused by the service ("No values were
    selected"), although each parameter in it is well formed."""
    params = {"B_1": "D77.V1-level1", "B_2": "D77.V2-level3", "V_D77.V2": code_list(C71),
              "O_V2_fmode": "fadv", "V_D77.V1": years(1999, 2020), "O_V1_fmode": "fadv"}
    problems = validate_request(params)
    assert any(p.severity == "error" and "complete_request" in p.message for p in problems)


def test_regular_mode_without_f_is_an_error():
    params = complete_request({"B_1": "D77.V1-level1"})
    del params["F_D77.V1"]
    problems = validate_request(params)
    assert any(p.parameter == "F_D77.V1" and p.severity == "error" for p in problems)


def test_complete_request_switches_restricted_finders():
    p = complete_request({"B_1": "D77.V1-level1", "V_D77.V2": C71, "V_D77.V1": ["2019", "2020"]})
    assert p["O_V2_fmode"] == p["O_V1_fmode"] == "fadv"
    assert p["F_D77.V2"] == p["F_D77.V1"] == "*All*"
    assert p["V_D77.V1"] == "2019\n2020"
    assert p["O_V9_fmode"] == "freg" and p["F_D77.V9"] == "*All*"   # unrestricted: left as is
    kept = complete_request({"V_D77.V2": C71, "B_1": "D77.V1-level1"}, keep_value_lists=True)
    assert kept["V_D77.V2"] == C71


def test_request_from_echo_recovers_selection_and_changed_options(fixture_text):
    p = request_from_echo(fixture_text("api_year_totals.xml"))
    assert p["V_D77.V2"] == code_list(C71) and p["B_1"] == "D77.V1-level1"
    assert p["O_aar"] == "aar_std" and "O_V2_fmode" not in p and "F_D77.V2" not in p
    full = complete_request(p)
    assert [x for x in validate_request(full) if x.severity == "error"] == []


def test_hidden_suppressed_rows_reported_as_info():
    problems = validate_request(complete_request({"B_1": "D77.V1-level1"}))
    assert [(p.parameter, p.severity) for p in problems] == [("O_show_suppressed", "info")]


def test_unknown_dataset_skips_spec_checks_without_error():
    problems = validate_request({"B_1": "D999.V2", "V_D999.V2": ["A", "B"]})
    assert [p.severity for p in problems] == ["info"]


def test_form_defaults_reads_inputs_selects_and_textareas():
    page = """
    <input type="hidden" name="stage" value="request">
    <input type="radio" name="O_V2_fmode" value="freg" checked>
    <input type="radio" name="O_V2_fmode" value="fadv">
    <input type="checkbox" name="O_show_zeros" value="true">
    <select name="B_1"><option value="*None*">None</option>
      <option value="D77.V1-level1" selected>Year</option></select>
    <select name="V_D77.V7" multiple><option value="F" selected>F</option>
      <option value="M" selected>M</option></select>
    <select name="O_precision"><option value="1">1</option><option value="2">2</option></select>
    <textarea name="V_D77.V2">C71.0
C71.9</textarea>
    <textarea name="I_D77.V10"></textarea>
    """
    d = form_defaults(page)
    assert d["stage"] == "request"
    assert d["O_V2_fmode"] == "freg"
    assert d["O_show_zeros"] == ""
    assert d["B_1"] == "D77.V1-level1"
    assert d["V_D77.V7"] == ["F", "M"]
    assert d["O_precision"] == "1"
    assert d["V_D77.V2"] == "C71.0\nC71.9"
    assert d["I_D77.V10"] == "*All* (The United States)"


def test_value_list_under_advanced_finder_is_reported():
    """Ten <value> elements under fadv: the service applies only the first."""
    params = complete_request({"B_1": "D77.V1-level1", "V_D77.V2": C71}, keep_value_lists=True)
    problems = validate_request(params)
    assert any(p.parameter == "V_D77.V2" and p.severity == "warning" for p in problems)
    assert "<value>C71.0</value><value>C71.1</value>" not in build_request_xml(params)
