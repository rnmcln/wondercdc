# Changelog

## 1.1.1 (2026-12-23)

- Test fixtures, tracked totals, documentation and Figure 1 revised; the fixture
  generator is corrected.
- New tests of the fixtures and of the totals printed in the repository; 92 tests
  and 6 documentation examples.
- Library code unchanged except for one docstring.

## 1.1.0 (2026-12-10)

- `reconcile` counts cells printed as `Suppressed` (requests with
  `O_show_suppressed=true`) together with hidden cells: a shortfall of one to
  nine deaths per suppressed cell is `within_bound`. Before, such tables were
  classified as `unexplained`. Hidden suppressed cells also set the lower
  limit of one death per cell unless zero rows were hidden as well.
  `Reconciliation` gains
  `suppressed_cells_shown` and `max_suppressed_deaths`; the gap itself is
  still not returned. New helper `checks.suppressed_cells`.
- `validate_request` describes an empty value as dropped by
  `build_request_xml` (the service accepted an empty `O_title` in live check
  L4).
- `analysis/wonderapi_request.R` writes the document that wonderapi's
  `getData()` would send; `analysis/compare_clients.py` passes it to
  `validate_request`, completes the same intent with `complete_request`, and
  records what each client parser emits instead of assuming that nothing is
  emitted. Documents in `queries/client_requests/`, sent with
  `scripts/rerun_queries.py --client-requests`.
- Fixtures `live_show_suppressed.xml` (L10, with the visible cells of years
  holding a suppressed cell removed) and `live_d76_wonderapi_request.xml`;
  81 tests and 6 documentation examples.
- Figure 1: reference marker for the two-year group; panel b adds the D76
  pair.

## 1.0.0 (2026-12-10)

- `complete_request` lays the intended parameters over the request-form
  defaults of the dataset (bundled for D77 and D157) and switches every
  restricted Finder to advanced mode with `F_` left at `*All*`.
  `request_from_echo` recovers the intended parameters from a response, and
  `bundled_defaults` returns the bundled form defaults.
- `validate_request` reports incomplete requests (parameters the form would
  supply, and regular-mode Finders without an `F_` value), lists of items
  under an advanced-mode Finder, and, as information, hidden suppressed rows
  when `O_show_suppressed` is not set.
- `check_echo` compares an `F_` selection with the echoed `V_` parameter (the
  echo never contains `F_`), and reports a `V_` selection sent while the
  Finder is in regular mode.
- `reconcile` returns a classification (`agrees`, `within_bound`,
  `declared_shortfall`, `unexplained`) and no longer exposes the gap between
  table sum and reference total, which for hidden suppressed rows is the sum
  of the suppressed counts.
- `age_standardised_rate` lists age groups of the standard that are absent
  from the input (rows hidden by WONDER) in `skipped`, and reports labels
  outside the standard in `unknown`; `StandardisedRate.complete`.
- `build_request_xml(as_given=True)` writes lists as separate `<value>`
  elements, for reproducing a faulty request.
- Dataset specifications for D77 (Multiple Cause of Death, 1999-2020) and D157
  (Multiple Cause of Death, 2018-2024, single race), and `DatasetSpec.from_response`
  for any other dataset.
- `build_request_xml` encodes a list according to the Finder mode of its
  variable: one newline-delimited value under an advanced-mode Finder, one
  `<value>` element per item otherwise. Optional `accept_datause_restrictions`.
- `validate_request` reports grouping by a hierarchical variable without a
  level code, invalid level codes, duplicate groupings, location variables on
  the web service, selections placed in the parameter that the Finder mode
  ignores, comma-separated selections and empty values.
- `encode_post_body` for the URL-encoded POST body.
- `parse_xml_table` returns a `Table` with typed `Label` and `Row` objects,
  classifies subtotal and total rows, infers grouping columns from the request
  echo and carries both `r` row spans and `c` column spans.
- `parse_html_table` splits form labels such as `Alabama (01)` into code and
  text and recognises total rows.
- `cell_status`, `parse_number` and `parse_interval` for rate, percentage and
  interval cells; markers are never converted to zero.
- `request_echo`, `response_messages`, `table_notices`, `is_processing_error`.
- `checks` module: `check_echo`, `check_returned_codes`, `reconcile`,
  `hidden_cells`, `max_suppressed_deaths`.
- `age_standardised_rate` returns a `StandardisedRate` with the strata skipped,
  supports other confidence levels and gives a zero lower limit for zero deaths.
- `MinimumInterval` for spacing requests (default 120 s).
- `form_defaults` reads multiple selected options and textarea content.
- Test suite of 77 tests and 5 documentation examples on trimmed recorded and
  live responses; continuous integration with ruff and mypy configured for
  Python 3.10 to 3.13.
- `scripts/make_requests.py` writes complete request documents for the
  reported queries (`queries/replay/`) and the live checks
  (`queries/live_checks/`); `scripts/rerun_queries.py` reports refused
  requests with WONDER's messages and waits 60 s between requests by default
  (minimum 30 s).

## 0.1.0 (2026-07-31)

- First version: request encoding helpers, table parsing for both transports,
  direct age standardisation.
