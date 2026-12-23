"""Direct age standardisation with gamma confidence intervals.

WONDER prints age-adjusted rates to the precision chosen in the request
(one decimal place by default).  Recomputing them from age-specific deaths and
populations gives full precision, which matters when annual changes are
estimated from rates that differ in the second decimal place.

The standard is the year 2000 United States standard population in the eleven
age groups used by NCHS (Anderson and Rosenberg, Natl Vital Stat Rep
1998;47(3)).  Intervals follow Fay and Feuer (Stat Med 1997;16:791-801).
"""
from __future__ import annotations

from typing import List, Mapping, NamedTuple, Optional, Tuple

__all__ = ["STANDARD_2000", "StandardisedRate", "age_standardised_rate"]

#: Year 2000 standard population (per million), eleven NCHS age groups, keyed by
#: the labels WONDER uses for its ten-year age group variable plus the two
#: infant and early childhood groups.
STANDARD_2000 = {
    "< 1 year": 13818, "1-4 years": 55317, "5-14 years": 145565, "15-24 years": 138646,
    "25-34 years": 135573, "35-44 years": 162613, "45-54 years": 134834,
    "55-64 years": 87247, "65-74 years": 66037, "75-84 years": 44842, "85+ years": 15508,
}


class StandardisedRate(NamedTuple):
    """A directly standardised rate per ``per`` persons with its interval.

    ``deaths`` is the number of deaths in the strata that contributed;
    ``skipped`` lists the age groups of the standard that did not contribute:
    groups passed with a suppressed or missing count or a missing or zero
    population, and groups of the standard that are absent from the input,
    as happens when WONDER hides a row whose count is suppressed.  Labels in
    the input that are not in the standard are listed in ``unknown``.
    """

    rate: float
    lower: float
    upper: float
    deaths: int
    skipped: Tuple[str, ...]
    unknown: Tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """True when every age group of the standard contributed."""
        return not self.skipped and not self.unknown


def age_standardised_rate(
    strata: Mapping[str, Tuple[Optional[int], Optional[float]]],
    weights: Optional[Mapping[str, float]] = None,
    per: float = 100_000,
    level: float = 0.95,
    rate_decimals: Optional[int] = None,
) -> Optional[StandardisedRate]:
    """Directly standardised rate with a Fay-Feuer gamma interval.

    Parameters
    ----------
    strata:
        Age group label mapped to ``(deaths, population)``.  Use ``None`` for a
        suppressed or missing count.
    weights:
        Standard population by the same labels; defaults to
        :data:`STANDARD_2000`.  Weights are normalised over all labels of the
        standard, so a skipped stratum lowers the rate rather than being
        re-weighted away.
    per:
        Rate multiplier.
    level:
        Confidence level of the interval.
    rate_decimals:
        Round each age-specific rate (per ``per`` persons) to this many
        decimal places before weighting.  WONDER computes its printed
        age-adjusted rates from age-specific rates rounded to one decimal
        place, so ``rate_decimals=1`` reproduces the printed rate; the default
        (no rounding) gives the exact directly standardised rate.  The
        variance used for the interval is computed from the unrounded counts.

    Returns
    -------
    StandardisedRate, or ``None`` if no stratum contributes a population.

    Notes
    -----
    Suppressed strata, whether passed as ``None`` or absent from the input,
    are skipped, not set to zero, and are listed in ``skipped``.  The rate is
    then a lower bound for the rate that would be obtained with the hidden
    counts, and should be reported as such.
    """
    from scipy import stats

    if not 0 < level < 1:
        raise ValueError("level must lie between 0 and 1")
    w = dict(weights or STANDARD_2000)
    total = float(sum(w.values()))
    if total <= 0:
        raise ValueError("standard population weights must sum to a positive number")
    rate = var = wmax = 0.0
    deaths = 0
    used = 0
    skipped: List[str] = [age for age in w if age not in strata]
    unknown: List[str] = []
    for age, (d, pop) in strata.items():
        if age not in w:
            unknown.append(age)
            continue
        if d is None or pop is None or pop <= 0:
            skipped.append(age)
            continue
        if d < 0:
            raise ValueError(f"negative count in stratum {age!r}")
        wi = w[age] / total
        r_i = d / pop
        if rate_decimals is not None:
            r_i = round(r_i * per, rate_decimals) / per
        rate += wi * r_i
        var += (wi / pop) ** 2 * d
        wmax = max(wmax, wi / pop)
        deaths += int(d)
        used += 1
    if used == 0:
        return None
    alpha = 1 - level
    if rate == 0:
        lower = 0.0
    else:
        lower = stats.gamma.ppf(alpha / 2, rate ** 2 / var, scale=var / rate)
    upper = stats.gamma.ppf(1 - alpha / 2, (rate + wmax) ** 2 / (var + wmax ** 2),
                            scale=(var + wmax ** 2) / (rate + wmax))
    order = list(w)
    return StandardisedRate(rate * per, float(lower) * per, float(upper) * per, deaths,
                            tuple(sorted(skipped, key=order.index)), tuple(unknown))
