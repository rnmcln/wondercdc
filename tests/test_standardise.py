import pytest

from wondercdc.parse import parse_count, parse_number, parse_xml_table
from wondercdc.standardise import STANDARD_2000, age_standardised_rate

# C71 underlying-cause deaths and populations, United States, 2001 (D77)
STRATA_2001 = {
    "< 1 year": (15, 4012658), "1-4 years": (94, 15285559), "5-14 years": (294, 41152040),
    "15-24 years": (216, 40213570), "25-34 years": (409, 39471522),
    "35-44 years": (1018, 45051752), "45-54 years": (1922, 39386268),
    "55-64 years": (2424, 25105295), "65-74 years": (2768, 18384179),
    "75-84 years": (2509, 12593618), "85+ years": (703, 4312494),
}


def test_reproduces_published_rate():
    r = age_standardised_rate(STRATA_2001)
    assert round(r.rate, 1) == 4.4                   # printed by WONDER for 2001
    assert r.lower < r.rate < r.upper
    assert r.deaths == 12372 and r.complete and r.skipped == ()


def test_age_group_absent_from_input_is_reported():
    """WONDER hides a row whose count is suppressed; the age group is then absent."""
    s = {k: v for k, v in STRATA_2001.items() if k != "< 1 year"}
    r = age_standardised_rate(s)
    assert r.skipped == ("< 1 year",) and not r.complete
    assert r.rate < age_standardised_rate(STRATA_2001).rate


def test_recomputed_rates_match_wonder_for_every_year(fixture_text):
    """Rates from age-specific counts agree with WONDER's printed age-adjusted rates."""
    by_age = parse_xml_table(fixture_text("api_year_by_age.xml"))
    strata = {}
    for r in by_age.data_rows:
        strata.setdefault(r.labels[0].text, {})[r.labels[1].text] = (
            parse_count(r.values[0]), parse_number(r.values[1]))
    published = {r.labels[0].text: parse_number(r.values[3])
                 for r in parse_xml_table(fixture_text("api_year_totals.xml")).data_rows}
    assert len(published) == 22 and len(strata) == 15     # seven years trimmed from the fixture
    mismatches = {year: (round(age_standardised_rate(strata[year]).rate, 3), published[year])
                  for year in strata
                  if round(age_standardised_rate(strata[year]).rate, 1) != published[year]}
    # 14 of these 15 years agree at the printed precision.  For 2012 WONDER
    # printed 4.4 while its own age-specific counts and populations give 4.339:
    # WONDER weights rounded age-specific rates (next test).
    assert mismatches == {"2012": (4.339, 4.4)}
    assert all(round(age_standardised_rate(strata[y], rate_decimals=1).rate, 1) == published[y]
               for y in strata)


def test_suppressed_strata_are_skipped_not_zeroed():
    # Illustrative data, not WONDER output: one group blanked, and an invented count with age not stated.
    s = dict(STRATA_2001)
    s["1-4 years"] = (None, 15285559)
    s["Not Stated"] = (25, None)
    r = age_standardised_rate(s)
    assert r.deaths == 12372 - 94
    assert r.rate < age_standardised_rate(STRATA_2001).rate
    assert set(r.skipped) == {"1-4 years"}
    assert r.unknown == ("Not Stated",)


def test_zero_deaths_gives_zero_lower_limit():
    r = age_standardised_rate({"85+ years": (0, 1000)})
    assert r.rate == 0 and r.lower == 0 and r.upper > 0


def test_no_usable_strata_returns_none_and_bad_input_raises():
    assert age_standardised_rate({"85+ years": (None, 1000)}) is None
    with pytest.raises(ValueError):
        age_standardised_rate(STRATA_2001, level=1.5)
    with pytest.raises(ValueError):
        age_standardised_rate({"85+ years": (-1, 1000)})


def test_interval_matches_exact_poisson_for_single_stratum():
    """With one stratum the gamma interval reduces to the exact Poisson interval."""
    from scipy import stats
    r = age_standardised_rate({"85+ years": (20, 100_000)}, weights={"85+ years": 1}, per=1)
    lo = stats.chi2.ppf(0.025, 40) / 2 / 100_000
    hi = stats.chi2.ppf(0.975, 42) / 2 / 100_000
    assert r.lower == pytest.approx(lo, rel=1e-9) and r.upper == pytest.approx(hi, rel=1e-9)


def test_standard_weights_sum_to_a_million():
    assert sum(STANDARD_2000.values()) == 1_000_000


def test_wonder_rounding_reproduces_printed_rate(fixture_text):
    """WONDER weights age-specific rates rounded to one decimal place.

    For 2012 the exact rate is 4.339, which rounds to 4.3; WONDER printed 4.4
    at its default precision and 4.354 when asked for three decimals (live
    response of 10 December 2026).
    """
    by_age = parse_xml_table(fixture_text("api_year_by_age.xml"))
    strata = {r.labels[1].text: (parse_count(r.values[0]), parse_number(r.values[1]))
              for r in by_age.data_rows if r.labels[0].text == "2012"}
    exact = age_standardised_rate(strata)
    wonder = age_standardised_rate(strata, rate_decimals=1)
    assert round(exact.rate, 3) == 4.339 and round(exact.rate, 1) == 4.3
    assert round(wonder.rate, 3) == 4.354 and round(wonder.rate, 1) == 4.4
