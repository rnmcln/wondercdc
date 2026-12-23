# wondercdc

Request and response rules for the CDC WONDER mortality databases, with checks
for queries that WONDER alters or truncates without reporting an error.

## Summary

CDC WONDER (https://wonder.cdc.gov) gives public access to United States death
certificate data through an interactive request form and an XML web service.
Both accept a request as a set of named parameters and return an aggregate
table. Some malformed requests are not rejected: the service applies part of
the selection, or none of it, and returns a table that looks complete. Rows
whose counts are suppressed are also left out of returned tables by default;
the response announces this in its message list, not in the table.

`wondercdc` is a small Python library that completes and checks request
documents, parses result tables from both transports, compares each response
with the request it echoes, and computes directly age-standardised rates with
Fay-Feuer intervals. It does not send requests; it is meant to sit inside an
extraction script that uses any HTTP client (`scripts/rerun_queries.py` is a
reference sender).

The repository also holds the evidence behind the accompanying article: the
request documents for every reported query, the live-check documents, a script
that derives each reported figure from the responses, and the figure code.

Main findings (Multiple Cause of Death, 1999-2020 (D77), malignant neoplasm of
brain, ICD-10 C71.0 to C71.9 as underlying cause; responses recorded on 31 July
2026 and requests sent again on 10 December 2026):

* The ten codes written as one newline-delimited value with the Finder in
  advanced mode returned 315,538 deaths. Written as ten `<value>` elements,
  they were echoed intact but only the first code was applied: 3,889 deaths
  (1.2%) with C71.0 first, 293,565 (93.0%) with C71.9 first, and no message in
  either case. The same held for two years (49.0% and 51.0% of the deaths in
  2019 and 2020) and for the opioid codes T40.1, T40.2 and T40.4 as multiple
  cause (145,740 of 482,366 deaths, 30.2%, equal to T40.1 alone). Ten repeated
  `V_` parameters returned C71.9 only.
* A request echo merged over the request-form defaults, with the Finder left
  in regular mode, returned 56,806,341 deaths, all causes, without a message:
  in regular mode the service reads `F_` and ignores `V_`.
* The R package wonderapi (commit a5c83b6) lays a request over its bundled
  form defaults, but leaves the Finder in regular mode. Its document for the
  same ten codes as underlying cause in Underlying Cause of Death, 1999-2020
  (D76), built offline and sent unchanged, returned 56,801,571 deaths, all
  causes, without a message; `validate_request` flags the document before it
  is sent, and the same intent completed by `complete_request` over
  wonderapi's own defaults returned the table for the ten codes, about one
  180th as many deaths.
* All ten reported queries, rebuilt with `complete_request`, were sent again
  on 10 December 2026 and returned tables identical cell for cell to those
  recorded on 31 July 2026 (the location query was refused as recorded).
* 53 of 66 recorded tables hid suppressed rows by default, as announced in a
  message; with `O_show_suppressed=true` the year-by-code table returned all
  220 cells, 5 of them marked as suppressed, and `reconcile` placed its
  shortfall against the 315,538 deaths within the bound for those 5 cells.
* Age-adjusted rates printed to three decimal places were reproduced exactly
  in every year with all age groups present (19 D77 and 5 D157 years) when the
  age-specific rates were rounded to one decimal place before weighting, as
  WONDER does; this explains the 2012 rate (printed 4.4, exact 4.339).

## Installation

```bash
pip install .            # library only (requires SciPy)
pip install .[test]      # with pytest
pip install .[dev]       # with pytest, ruff and mypy
```

Python 3.10 or later.

## Use

An echo is not a request. A response repeats the selections it applied in
`<request-parameters>` (with every Finder selection under `V_`, and no `F_` or
`I_` fields) and its options in `<other-parameters>`. Sent back on its own it
is refused; merged naively over the form defaults it returns a table in which
the Finder selections are ignored. Build requests with `complete_request`,
which lays the intended parameters over the bundled form defaults of D77 or
D157 and switches every restricted Finder to advanced mode:

```python
from wondercdc import (complete_request, build_request_xml, code_list, validate_request,
                       encode_post_body, parse_xml_table, check_echo, reconcile)

c71 = [f"C71.{i}" for i in range(10)]
params = complete_request({
    "B_1": "D77.V1-level1",             # group by year
    "B_2": "D77.V2-level3",             # and by four-character ICD-10 code
    "V_D77.V2": code_list(c71),         # one newline-delimited value
    "M_1": "D77.M1", "M_2": "D77.M2", "M_3": "D77.M3",
    "O_show_suppressed": "true",        # mark suppressed cells instead of hiding their rows
})
problems = validate_request(params)     # [] for a complete, well-formed request
xml = build_request_xml(params)         # lists encoded per Finder mode, empty values dropped
body = encode_post_body(xml)            # POST to https://wonder.cdc.gov/controller/datarequest/D77
```

Send `body` with any HTTP client, one request at a time, then check the
response:

```python
import urllib.request
from wondercdc import MinimumInterval

pace = MinimumInterval(60)              # seconds between requests
pace.wait()
req = urllib.request.Request("https://wonder.cdc.gov/controller/datarequest/D77", data=body,
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
response_text = urllib.request.urlopen(req, timeout=900).read().decode("utf-8")

table = parse_xml_table(response_text)  # raises WonderResponseError with WONDER's messages
check_echo(params, response_text)       # selections applied as sent?
table.notices.suppressed_rows_hidden    # did WONDER leave rows out?
reconcile(table, reference_total=315538).status   # 'within_bound': 5 cells marked Suppressed
```

`reconcile` returns only a classification. A shortfall is accepted
(`within_bound`) when it lies between one and nine deaths for each suppressed
cell, counting cells marked `Suppressed` (as requested above) and, when the
response announces hidden rows, the hidden cells passed as `hidden=`. It never
returns the difference between the table sum and the reference total, because
that difference is the sum of the suppressed counts.
`age_standardised_rate` lists age groups that are missing from its input
(rows hidden by WONDER) in `skipped`, so that an incomplete rate is not
mistaken for a complete one.

For datasets other than D77 and D157, build a specification from any response
with `DatasetSpec.from_response(text)` and pass it as `spec=`, and read the
defaults from a request form page with `form_defaults(html)`.

### Network use

The library makes no network calls. The article's requests of 10 December
2026 were sent one at a time; the query times recorded in the 23 responses
that returned a table were at least 31 s apart (median 34 s).
`scripts/rerun_queries.py` waits 60 s by default and refuses intervals below
30 s. CDC's API page asks automated clients to send queries one at a time and
suggests about two minutes between queries for bulk use; `MinimumInterval()` defaults to that value.
Sub-national data are not available through the web service for vital
statistics; they are available through the request form, subject to the data
use restrictions at https://wonder.cdc.gov/datause.html.

## Request and response rules

| Rule | What happens otherwise | Evidence |
|---|---|---|
| A Finder variable is read from `F_` in regular mode (`freg`) and from `V_` in advanced mode (`fadv`) | `V_` selection ignored, all values returned, no message (L5); without `F_`, "No values were selected" refusal (L5b) | CDC API page; live L5, L5b |
| In advanced mode, `V_` holds one value with items separated by newlines | Only the first `<value>` element is applied, no message | Recorded q03; live q03, L2, L2r, L8, L9b, L9c |
| A selection is not given as repeated parameters | Only the last parameter is applied, no message | Live L1 |
| Grouping by a hierarchical variable uses a level code (`D77.V2-level3`) | Refused with a message | Live L3 |
| The web service refuses grouping or restriction by location for vital statistics | Refused with a message | CDC API page; recorded and live q05 |
| Suppressed rows are hidden unless `O_show_suppressed=true` | Rows absent, announced in a `<message>` | Recorded (53 of 66 tables); live L10 |
| The request form returns its session identifier in the form action path (`;jsessionid=`) when the client keeps no cookies | Posting elsewhere does not continue the session | Recorded form pages (9 of 9); cookie case pending (L7) |

A request with an empty parameter value (`O_title`) was accepted and returned
the same table as without it (L4); `build_request_xml` drops empty values in
any case.

## Request documents

* `queries/replay/` holds the ten reported queries (q01 to q10), each rebuilt
  from its recorded response by `request_from_echo` and `complete_request`
  (`scripts/make_requests.py`). q03 keeps the faulty encoding it records.
* `queries/live_checks/` holds the live checks; `queries/live_checks/README.md`
  gives what each changes and what it returned on 10 December 2026.
* `queries/client_requests/` holds the D76 document built by wonderapi
  (`analysis/wonderapi_request.R`) and the same intent completed by
  `complete_request` (`analysis/compare_clients.py`); both were sent on
  10 December 2026.

Re-run and compare with the recorded tables:

```bash
python scripts/rerun_queries.py                 # queries/replay -> data/raw/live/, 60 s apart
python scripts/rerun_queries.py --live-checks   # queries/live_checks
python scripts/rerun_queries.py --client-requests   # queries/client_requests (D76)
python analysis/check_totals.py                 # compares with analysis/expected_totals.json
```

`analysis/expected_totals.json` holds the row count of each recorded table
and, for tables without hidden suppressed rows, a digest of the table and the
deaths it shows.

## Reproducing the article's figures

The WONDER responses are not distributed. Anyone can obtain new responses
with `scripts/rerun_queries.py` and compare them with the recorded tables
with `analysis/check_totals.py`; `analysis/evidence.py` also needs the
responses recorded in July 2026. With the recorded responses in
`data/raw/api/` and `data/raw/form/`, and the re-run responses in
`data/raw/live/`:

```bash
pip install .[test,analysis]
python analysis/evidence.py                     # results/evidence.json
python analysis/figure1.py                      # figures/figure1.pdf, .png, .tif
python analysis/compare_clients.py              # results/client_comparison.json (see below)
```

`analysis/compare_clients.py` feeds four test fixtures (trimmed copies of
recorded and live responses) to the response parsers of other CDC WONDER
clients, read from clones at the commits it lists
(`WONDER_CLIENTS=/path/to/clones`), and records everything each parser
emits (warnings, standard output and standard error);
`analysis/compare_clients.R` does the same for the R package wonderapi.
`analysis/wonderapi_request.R` calls wonderapi's `getData()` with the POST
replaced by a stop, so that the document it would send is written to
`queries/client_requests/`; `compare_clients.py` then passes it to
`validate_request`. All three run offline. `analysis/pubmed_counts.csv` holds the PubMed counts quoted in the
article (E-utilities, 10 December 2026; search string in
`analysis/pubmed_counts.md`).

## Tests

```bash
pytest          # 92 tests and 6 documentation examples
ruff check .
mypy
```

The tests run offline against trimmed copies of recorded and live responses
in `tests/fixtures/`. The fixtures are CDC WONDER outputs, subject to CDC's
data use restrictions; they keep the request echo, messages and results table
of each response. They are trimmed with the aim that no suppressed count can be
obtained from them.

Two test files guard against known ways in which a suppressed count could
follow from this repository. They are not a proof that none does.

- `tests/test_fixture_disclosure.py` checks the fixtures and
  `analysis/expected_totals.json` for counts of one to nine and for totals of
  tables with hidden rows.
- `tests/test_printed_totals.py` reads the numbers in all `.md`, `.txt`,
  `.csv`, `.cff`, `.toml`, `.json`, `.py` and `.R` files except the fixtures,
  the form specifications and untracked folders. It compares them with each
  other and with the sums of the fixtures. It recognises whole numbers from
  1000 with a comma, underscore, apostrophe, thin or no-break space as
  separator, whole numbers of five or more digits without one, and all
  integers from 1000 in `.json` files. It also checks that
  `figures/figure1_labels.txt`, the numbers drawn in Figure 1, was written
  together with the figure files.

They do not read images or request documents, and do not recognise smaller
numbers, numbers in words, percentages, ratios, or counts that follow only from
the sum or difference of several figures. They know nothing about figures
published elsewhere.

## Citation

See `CITATION.cff`.

## Licence

MIT (see `LICENSE`). CDC WONDER data are subject to CDC's data use
restrictions.
