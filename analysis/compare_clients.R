# Feed trimmed copies of recorded WONDER responses (tests/fixtures) to the response
# parser of the R package wonderapi.
#
# The parser (make_query_table and its helpers) is sourced from a local clone of
# https://github.com/socdataR/wonderapi at commit a5c83b6717c9eb868b02f1547e95e1ca48bb12b4;
# no request is sent.  Requires xml2, rvest, purrr, dplyr, readr, stringr, jsonlite.
#
#   WONDER_CLIENTS=/path/to/clones Rscript analysis/compare_clients.R
#
# Writes results/client_comparison_r.json, which analysis/compare_clients.py merges.

suppressPackageStartupMessages({
  library(magrittr)
})
args <- commandArgs(trailingOnly = FALSE)
here <- dirname(normalizePath(sub("^--file=", "", args[grep("^--file=", args)])))
root <- dirname(here)
clients <- Sys.getenv("WONDER_CLIENTS", file.path(root, "data", "clients"))
source(file.path(clients, "wonderapi", "R", "getData.R"))

cases <- list(
  "api_multi_value_elements.xml" = 2L,
  "api_year_by_code.xml" = 2L,
  "live_echo_over_defaults.xml" = 1L,
  "live_d76_wonderapi_request.xml" = 1L
)
out <- list()
for (f in names(cases)) {
  ngroup <- cases[[f]]
  doc <- xml2::read_xml(file.path(root, "tests", "fixtures", f))
  # A sum over a table with hidden suppressed rows is not reported: next to the
  # reference total it would give the suppressed deaths by subtraction.
  hidden <- any(grepl("^Rows with suppressed",
                      xml2::xml_text(xml2::xml_find_all(doc, "//message"))))
  # Everything the parser emits (warnings, messages, printed output) is
  # recorded; signals_problem is TRUE if it emitted anything at all.
  emitted <- character(0)
  res <- tryCatch({
    printed <- utils::capture.output(tab <- withCallingHandlers(
      make_query_table(doc),
      warning = function(w) { emitted <<- c(emitted, paste("warning:", conditionMessage(w)))
                              invokeRestart("muffleWarning") },
      message = function(m) { emitted <<- c(emitted, paste("message:", conditionMessage(m)))
                              invokeRestart("muffleMessage") }))
    emitted <- c(emitted, printed[nzchar(printed)])
    deaths <- suppressWarnings(as.numeric(gsub(",", "", tab[[ngroup + 1]])))
    r <- list(rows = nrow(tab), deaths = sum(deaths, na.rm = TRUE),
              codes = I(if (ngroup > 1) sort(unique(as.character(tab[[2]]))) else character(0)),
              emitted = I(emitted), signals_problem = length(emitted) > 0)
    if (hidden) r$deaths <- NULL
    r
  }, error = function(e) list(error = conditionMessage(e)))
  out[[f]] <- list(wonderapi = res)
}
dir.create(file.path(root, "results"), showWarnings = FALSE)
jsonlite::write_json(out, file.path(root, "results", "client_comparison_r.json"),
                     auto_unbox = TRUE, pretty = TRUE)
cat(jsonlite::toJSON(out, auto_unbox = TRUE, pretty = TRUE), "\n")
