# Build CDC WONDER request documents with the R package wonderapi, without sending them.
#
# getData() from a local clone of https://github.com/socdataR/wonderapi at commit
# a5c83b6717c9eb868b02f1547e95e1ca48bb12b4 is called with save = TRUE, so that it writes
# the document it would send; httr::POST is replaced by a function that stops before
# anything is sent.  The documents go to queries/client_requests/, where
# analysis/compare_clients.py passes them to wondercdc.validate_request.
# Requires XML, xml2, rvest, purrr, dplyr, readr, stringr, httr.
#
#   WONDER_CLIENTS=/path/to/clones Rscript analysis/wonderapi_request.R

suppressPackageStartupMessages(library(magrittr))
args <- commandArgs(trailingOnly = FALSE)
here <- dirname(normalizePath(sub("^--file=", "", args[grep("^--file=", args)])))
root <- dirname(here)
clients <- Sys.getenv("WONDER_CLIENTS", file.path(root, "data", "clients"))
pkg <- file.path(clients, "wonderapi")
load(file.path(pkg, "R", "sysdata.rda"))
for (f in c("aaa.R", "getData.R")) source(file.path(pkg, "R", f))

not_sent <- function(...) stop("request not sent")
utils::assignInNamespace("POST", not_sent, ns = "httr")

c71 <- sprintf("C71.%d", 0:9)
cases <- list(
  # underlying cause restricted to C71.0 to C71.9, one newline-delimited value
  wonderapi_D76_ucd_c71.xml = list(list("B_1", "D76.V1-level1"),
                                   list("V_D76.V2", paste(c71, collapse = "\n")))
)
out_dir <- file.path(root, "queries", "client_requests")
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
for (name in names(cases)) {
  fn <- file.path(out_dir, name)
  res <- tryCatch(getData("D76", cases[[name]], save = TRUE, fn = fn),
                  error = function(e) conditionMessage(e))
  cat(name, ":", res, "\n")
}
