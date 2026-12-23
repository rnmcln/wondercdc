import pytest

from wondercdc.pacing import CDC_RECOMMENDED_INTERVAL, MinimumInterval
from wondercdc.specs import DatasetSpec, available_specs, dataset_code, load_spec


def test_bundled_specs():
    assert available_specs() == ["D157", "D77"]
    d77 = load_spec("D77")
    assert d77.get("D77.V2-level3").finder
    assert d77.get("D77.V2").levels == ("D77.V2-level1", "D77.V2-level2", "D77.V2-level3")
    assert set(d77.location_variables) == {"D77.V9", "D77.V10", "D77.V11", "D77.V19", "D77.V27"}
    assert "D157.V18" in load_spec("D157").location_variables
    assert d77.get("D77.V2").finder_mode_parameter == "O_V2_fmode"
    with pytest.raises(KeyError):
        load_spec("D999")


def test_spec_from_response_matches_bundled(fixture_text):
    spec = DatasetSpec.from_response(fixture_text("api_year_by_code.xml"))
    assert spec.code == "D77"
    assert spec.to_dict()["variables"] == load_spec("D77").to_dict()["variables"]
    with pytest.raises(ValueError):
        DatasetSpec.from_response(fixture_text("api_processing_error.xml"))


def test_dataset_code():
    assert dataset_code("V_D157.V2") == "D157"
    assert dataset_code("accept_datause_restrictions") is None


def test_minimum_interval_waits_only_as_needed():
    now = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        now[0] += s

    pace = MinimumInterval(120, clock=lambda: now[0], sleep=sleep)
    assert pace.wait() == 0.0
    now[0] += 30
    assert pace.wait() == pytest.approx(90)
    now[0] += 200
    assert pace.wait() == 0.0
    assert slept == [pytest.approx(90)]
    assert CDC_RECOMMENDED_INTERVAL == 120
    with pytest.raises(ValueError):
        MinimumInterval(-1)
