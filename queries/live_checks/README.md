# Live checks

Each document is a complete request (built by `scripts/make_requests.py` with
`complete_request`) with one change. All were sent to the WONDER web service
on 10 December 2026, one at a time
(`python scripts/rerun_queries.py --live-checks`); the query times recorded
in the responses that returned a table were at least 31 s apart. Responses
are kept outside the repository; their SHA-256 digests are listed by `analysis/evidence.py`.
Deaths are given only for tables without suppressed cells.

| File | Change | Result on 10 December 2026 |
|---|---|---|
| L1_repeated_parameter.xml | q02 with `V_D77.V2` as ten parameters of one value each | Echo `C71.9` only; table for C71.9 only, 293,565 deaths (93.0% of 315,538); no message |
| L2_year_value_elements.xml | q01 with `V_D77.V1` as two `<value>` elements (2019, 2020), Finder advanced | Echo kept both elements; table for 2019 only, 16,902 deaths; no message |
| L2r_year_value_elements_reversed.xml | As L2 with 2020 first | Table for 2020 only, 17,625 deaths; no message |
| L3_bare_hierarchical_group.xml | q02 with `B_2=D77.V2` (no level code) | Refused: "Any by-variables picked from {0} need to appear in the order listed ..." |
| L4_empty_value.xml | q01 plus `O_title` with an empty value | Accepted; table identical to q01 (315,538 deaths) |
| L5_echo_over_defaults.xml | q01 echo merged over the D77 form defaults; Finder left in regular mode (`F_D77.V2=*All*`), codes in `V_D77.V2` | All causes of death, 56,806,341 deaths; echo still lists the ten codes; no message |
| L5b_regular_mode_without_f.xml | As L5 without `F_D77.V2` | Refused: "No values were selected for UCD - ICD-10 Codes ... The default value has been reset" |
| L6_precision_three_d77.xml | q01 with `O_precision=3` | Age-adjusted rates to three decimals; printed rates reproduced in all 19 years with every age group present (`analysis/evidence.py`) |
| L6b_precision_three_d157.xml | q07 with `O_precision=3` | As L6 for D157; 5 of 5 years with every age group present |
| L8_value_elements_reversed.xml | q03 with the ten `<value>` elements in reverse order (C71.9 first) | Table for C71.9 only, 293,565 deaths; no message |
| L9_mcd_opioid_newline.xml | Multiple cause T40.1, T40.2, T40.4 (`V_D77.V13`, one newline-delimited value), by year | 482,366 deaths |
| L9b_mcd_opioid_value_elements.xml | As L9 with three `<value>` elements | 145,740 deaths (30.2%); no message |
| L9c_mcd_t401_only.xml | As L9 with T40.1 alone | 145,740 deaths, equal to L9b |
| L10_show_suppressed.xml | q02 with `O_show_suppressed=true` | All 220 cells; 5 marked as suppressed; `reconcile` against 315,538: `within_bound` (at most 45 deaths in the 5 cells) |

## Pending: L7 (request form session)

L7 concerns the interactive request form and is not an XML request; form
requests were not sent for this check. Procedure: post the data use agreement
(`stage=about`, `action-I Agree=I Agree`) to
`https://wonder.cdc.gov/controller/datarequest/D77` without a cookie store and
note the form `action` returned; then post a request (a) to that action path,
(b) to the plain path, and (c) to the plain path with a cookie store kept from
the agreement step. The recorded form pages show the session identifier in the
action path (9 of 9); (a) is expected to return results and (b) the agreement
page; (c) is not predicted.
