# Client requests (D76)

The R package wonderapi (https://github.com/socdataR/wonderapi, commit
a5c83b6) completes a request over form defaults bundled for each database,
including Underlying Cause of Death, 1999-2020 (D76). These documents test
what that completion does with an underlying-cause restriction to C71.0 to
C71.9, grouped by year.

| File | Built by | Finder `O_V2_fmode` / `F_D76.V2` | Result on 10 December 2026 |
|---|---|---|---|
| wonderapi_D76_ucd_c71.xml | `getData("D76", list(list("B_1", "D76.V1-level1"), list("V_D76.V2", <ten codes, newline-delimited>)), save = TRUE)` with the POST replaced by a stop (`analysis/wonderapi_request.R`) | `freg` / `*All*` | All causes of death, 56,801,571 deaths; echo lists the ten codes; no message. `validate_request` reports the selection as ignored before sending; `check_echo` reports it after |
| wondercdc_D76_ucd_c71.xml | `complete_request` over wonderapi's own D76 defaults (`data-raw/D76_Defaults.xml`) with the same intent (`analysis/compare_clients.py`) | `fadv` / `*All*` | Table for the ten codes, about one 180th as many deaths; no message |

Both were sent once, unchanged, one after the other; the query times
recorded in the two responses were 35 s apart
(`python scripts/rerun_queries.py --client-requests`).
