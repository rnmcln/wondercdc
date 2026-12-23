"""Compare existing CDC WONDER clients with wondercdc, offline.

Response side: trimmed copies of recorded responses (tests/fixtures) are fed
to each client's parser.  For each, the script reports the number of data
rows, the deaths summed over them, and everything the parser emitted while
reading the table (Python warnings, standard output and standard error);
``signals_problem`` is true if it emitted anything.  The same fixtures are
passed through wondercdc's checks.

Request side: the document that the R package wonderapi builds for an
underlying-cause restriction (written by analysis/wonderapi_request.R to
queries/client_requests/) is passed to wondercdc.validate_request, and the
same intent is completed by wondercdc.complete_request over wonderapi's own
bundled form defaults.

Clients are read from local clones at the commits listed in CLIENTS; set
WONDER_CLIENTS to the folder that holds them:

    git clone https://github.com/alipphardt/cdc-wonder-api        # 28913dc
    git clone https://github.com/diegomtzg/CDC-WonderPy             # ee2469b
    git clone https://github.com/socdataR/wonderapi                 # a5c83b6
    WONDER_CLIENTS=. python analysis/compare_clients.py

The R package wonderapi is run by analysis/compare_clients.R, whose output
(results/client_comparison_r.json) is merged here if present.  wondr returns
the response as an XML document without a table parser, and cdcwonderpy
drives the request form in a browser and reads exported files, so neither
can be given an API response.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

from wondercdc.checks import check_echo, check_returned_codes
from wondercdc.encoding import build_request_xml, complete_request, validate_request
from wondercdc.parse import parse_count, parse_xml_table, request_echo

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
CLIENTS = {
    "cdc-wonder-api": ("https://github.com/alipphardt/cdc-wonder-api",
                       "28913dcf48550c3fc58b205f5569ba9f7a261c06"),
    "CDC-WonderPy": ("https://github.com/diegomtzg/CDC-WonderPy",
                     "ee2469bf055a5a66e22b3fa6589a62fc2b9b7478"),
    "wonderapi": ("https://github.com/socdataR/wonderapi",
                  "a5c83b6717c9eb868b02f1547e95e1ca48bb12b4"),
    "wondr": ("https://github.com/hrbrmstr/wondr", "de34f21735142d20fd1a15ad7c49dd76ee72f59c"),
    "cdcwonderpy": ("https://github.com/tlcaputi/cdcwonderpy",
                    "4d7ac8be81fd1a1a378e632b576ed257adde4e74"),
}
C71 = [f"C71.{i}" for i in range(10)]
# fixture: (intended selection sent, number of grouping columns, description)
CASES = {
    "api_multi_value_elements.xml": (
        {"V_D77.V2": C71, "O_V2_fmode": "fadv"}, 2,
        "C71.0 to C71.9 as ten <value> elements, Finder advanced (q03)"),
    "api_year_by_code.xml": (
        {"V_D77.V2": "\n".join(C71), "O_V2_fmode": "fadv"}, 2,
        "C71.0 to C71.9 as one value, year by code, suppressed rows hidden (q02)"),
    "live_echo_over_defaults.xml": (
        {"V_D77.V2": "\n".join(C71)}, 1,
        "q01 echo merged over the form defaults; Finder left in regular mode (L5)"),
    "live_d76_wonderapi_request.xml": (
        {"V_D76.V2": "\n".join(C71), "O_V2_fmode": "freg", "F_D76.V2": "*All*"}, 1,
        "C71.0 to C71.9 as underlying cause in D76, request built by wonderapi"),
}
SKIP = {"Total", "total"}


def commit(path: Path) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def notebook_parser(folder: Path):
    """xml2df() from the example notebook, executed from the notebook source."""
    nb = json.loads((folder / "CDC+WONDER+API+Example.ipynb").read_text(encoding="utf-8"))
    src = next("".join(c["source"]) for c in nb["cells"]
               if c["cell_type"] == "code" and "def xml2df" in "".join(c["source"]))
    ns: dict = {}
    exec("import bs4 as bs\n" + src, ns)
    return ns["xml2df"]


def wonderpy_parser(folder: Path):
    """Response.as_2d_list() from CDC-WonderPy, loaded from its module file."""
    spec = importlib.util.spec_from_file_location(
        "cdcwonderpy_response", folder / "cdcwonderpy" / "response.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return lambda xml: mod.Response(xml, []).as_2d_list()


def summarise_rows(rows: list, ngroup: int) -> dict:
    """Rows as returned by a list-of-lists parser: count rows and sum the deaths column."""
    data = [r for r in rows if len(r) > ngroup and isinstance(r[ngroup], float)
            and not any(str(x) in SKIP for x in r[:ngroup])]
    codes = sorted({str(r[1]).split("(")[-1].rstrip(")") for r in data}) if ngroup > 1 else []
    return {"rows": len(data), "deaths": int(sum(r[ngroup] for r in data)), "codes": codes}


# BeautifulSoup's note that an HTML parser is reading XML concerns the choice of
# parser, not the data; it is recorded separately and not counted as a signal.
PARSER_NOTE = "HTML parser to parse an XML document"


def run_python_client(name: str, parser, text: str, ngroup: int) -> dict:
    """Run a parser and record everything it emits while reading the table."""
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with warnings.catch_warnings(record=True) as caught, \
            contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        warnings.simplefilter("always")
        try:
            rows = parser(text)
        except Exception as err:  # report the failure as the observed behaviour
            return {"error": f"{type(err).__name__}: {err}"}
    notes = sorted({w.category.__name__ for w in caught if PARSER_NOTE in str(w.message)})
    emitted = [f"warning: {w.message}" for w in caught if PARSER_NOTE not in str(w.message)]
    emitted += [f"{stream}: {line}" for stream, buf in (("stdout", out_buf), ("stderr", err_buf))
                for line in buf.getvalue().splitlines() if line.strip()]
    out = summarise_rows(rows, ngroup)
    out.update({"emitted": emitted, "parser_notes": notes, "signals_problem": bool(emitted)})
    return out


def without_totals(text: str) -> str:
    """The response as it would come with O_show_totals=false (the setting used in
    the clients' own examples): subtotal and total rows removed, and each label's
    row span reduced by the removed rows it covered."""
    i, j = text.find("<data-table"), text.find("</data-table>")
    rows = re.findall(r"<r>.*?</r>", text[i:j], re.S)
    is_total = [bool(re.match(r'<r><c c="\d+"', r)) for r in rows]
    kept = []
    for k, row in enumerate(rows):
        if is_total[k]:
            continue

        def shrink(m: re.Match, k: int = k) -> str:
            n = int(m.group(2))
            return f'{m.group(1)}r="{n - sum(is_total[k:k + n])}"'
        kept.append(re.sub(r'(<c l="[^"]*" )r="(\d+)"', shrink, row))
    head = text[:i] + text[i:j].split("<r>", 1)[0]
    return head + "\n".join(kept) + "\n" + text[j:]


def hide_sum(out: dict, hidden: bool) -> dict:
    """Drop the summed deaths when the response hid suppressed rows: next to the
    reference total, that sum would give the suppressed deaths by subtraction."""
    if hidden and "deaths" in out:
        out = dict(out)
        out.pop("deaths")
    return out


def run_wondercdc(text: str, sent: dict) -> dict:
    t = parse_xml_table(text)
    echo = check_echo(sent, text)
    by_code = len(t.columns) > 1
    missing = check_returned_codes(t, C71, column=1) if by_code else []
    return {"rows": len(t.data_rows), "deaths": t.column_sum(),
            "codes": sorted({r.labels[1].code for r in t.data_rows}) if by_code else [],
            "echo_problems": [p.message for p in echo], "codes_missing": missing,
            "suppressed_rows_hidden": t.notices.suppressed_rows_hidden,
            "signals_problem": bool(echo or missing or t.notices.suppressed_rows_hidden)}


def read_request(path: Path) -> dict:
    """Parameters of a request document as name -> value (a list for repeated values)."""
    text = path.read_text(encoding="utf-8")
    params: dict = {}
    for name in re.findall(r"<name>(.*?)</name>", text, re.S):
        params.setdefault(name.strip(), "")
    for name, vals in request_echo(text).items():
        params[name] = "" if not vals else vals[0] if len(vals) == 1 else vals
    return params


def describe_problems(problems) -> list:
    return [{"parameter": p.parameter, "severity": p.severity, "message": p.message}
            for p in problems]


def request_side(base: Path) -> dict:
    """validate_request on wonderapi's document, and complete_request on the same intent."""
    out: dict = {}
    folder = ROOT / "queries" / "client_requests"
    doc = folder / "wonderapi_D76_ucd_c71.xml"
    if not doc.exists():
        return out
    sent = read_request(doc)
    defaults = read_request(base / "wonderapi" / "data-raw" / "D76_Defaults.xml") \
        if (base / "wonderapi").is_dir() else None
    intent = {"B_1": "D76.V1-level1", "V_D76.V2": "\n".join(C71)}
    case = {"intent": intent,
            "wonderapi": {"document": f"queries/client_requests/{doc.name}",
                          **{k: sent.get(k) for k in ("O_V2_fmode", "F_D76.V2", "V_D76.V2")},
                          "validate_request": describe_problems(
                              p for p in validate_request(sent) if p.severity == "error")}}
    if defaults is not None:
        completed = complete_request(intent, dataset="D76", defaults=defaults)
        target = folder / "wondercdc_D76_ucd_c71.xml"
        target.write_text(build_request_xml(completed), encoding="utf-8")
        case["wondercdc"] = {"document": f"queries/client_requests/{target.name}",
                             **{k: completed.get(k) for k in ("O_V2_fmode", "F_D76.V2", "V_D76.V2")},
                             "validate_request": describe_problems(
                                 p for p in validate_request(completed, defaults=defaults)
                                 if p.severity == "error")}
    out["D76_ucd_c71"] = case
    return out


def main() -> int:
    base = Path(os.environ.get("WONDER_CLIENTS", ROOT / "data" / "clients"))
    result: dict = {"clients": {}, "cases": {}}
    parsers = {}
    for name, (url, pinned) in CLIENTS.items():
        found = commit(base / name)
        result["clients"][name] = {"url": url, "pinned_commit": pinned, "found_commit": found}
        if found and found != pinned:
            print(f"warning: {name} is at {found}, not {pinned}", file=sys.stderr)
    if (base / "cdc-wonder-api").is_dir():
        parsers["cdc-wonder-api"] = notebook_parser(base / "cdc-wonder-api")
    if (base / "CDC-WonderPy").is_dir():
        parsers["CDC-WonderPy"] = wonderpy_parser(base / "CDC-WonderPy")
    rfile = ROOT / "results" / "client_comparison_r.json"
    rres = json.loads(rfile.read_text()) if rfile.exists() else {}
    for fixture, (sent, ngroup, desc) in CASES.items():
        text = (FIX / fixture).read_text(encoding="utf-8", errors="replace")
        table = parse_xml_table(text)
        hidden = table.notices.suppressed_rows_hidden
        total = table.total_row
        case = {"description": desc, "suppressed_rows_hidden": hidden,
                "printed_total": parse_count(total.values[0]) if total and not hidden else None,
                "wondercdc": hide_sum(run_wondercdc(text, sent), hidden)}
        for name, parser in parsers.items():
            case[name] = hide_sum(run_python_client(name, parser, text, ngroup), hidden)
            case[name + " (totals off)"] = hide_sum(
                run_python_client(name, parser, without_totals(text), ngroup), hidden)
        for key, val in rres.get(fixture, {}).items():
            case[key] = hide_sum(val, hidden)
        result["cases"][fixture] = case
    result["requests"] = request_side(base)
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "client_comparison.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result["cases"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
