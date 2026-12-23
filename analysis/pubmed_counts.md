# PubMed counts quoted in the article

Source: NCBI E-utilities esearch (db=pubmed, rettype=count), run on 10 December 2026 at 01:14 UTC.

* `cdc_wonder_or_fullname_tiab` (plotted):
  `("CDC WONDER"[tiab] OR "Wide-ranging Online Data for Epidemiologic Research"[tiab]) AND <year>[dp]`
* `cdc_wonder_tiab`: `"CDC WONDER"[tiab] AND <year>[dp]`

`"CDC-WONDER"[tiab]` returns the same set as `"CDC WONDER"[tiab]`. Counts for 2026 cover records indexed by the
search date. Example request:
`https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&rettype=count&term=...`
