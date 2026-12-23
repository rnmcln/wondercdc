"""Printed totals must not give or narrow a suppressed count.  A guard against known patterns, not a proof.

Read: every .md, .txt, .csv, .cff, .toml, .json, .py and .R file of the repository (code, comments and
docstrings alike) except the test fixtures, the form specifications in ``src/wondercdc/specs`` and
untracked folders.  Request documents (.xml) and images are not read; ``figures/figure1_labels.txt``
lists the numbers drawn in Figure 1 and the digests of the figure files it belongs to.

Recognised: whole numbers from 1000 whose groups of three digits are separated by a comma, underscore,
apostrophe, thin or no-break space; whole numbers of five or more digits without a separator; and in
.json files every integer from 1000.  A decimal part is ignored; web addresses and DOIs are skipped.
Not recognised: smaller numbers, four digits without a separator, plain spaces as separator, numbers in
words, percentages, ratios, and counts that follow only from the sum or difference of several figures.

Each number is compared with every other one and with the sums of the test fixtures.
"""
import csv
import hashlib
import html
import json
import re
from pathlib import Path

from wondercdc.parse import WonderResponseError, parse_count, parse_html_table, parse_xml_table

ROOT = Path(__file__).resolve().parents[1]
SUFFIXES = {".md", ".txt", ".csv", ".cff", ".toml", ".json", ".py", ".R"}
NOT_READ = {"data", "results", "build", "dist", "fixtures", "specs", "venv", "__pycache__"}
# Pairs of a place and a fixture that are not about the same deaths: C71.0 against D32, D42 and D43, wherever
# the figure for C71.0 is printed, and an invented number.
DIFFERENT_DEATHS = {("q03_c71_value_elements_d77", "api_show_all_labels.xml"),
                    ("test_parse.py", "form_state_by_code.html")}
SEPARATOR = "[,_'\u2009\u202f\u00a0]"
NUMBER = re.compile(rf"(?<![A-Za-z0-9])(?<!\d[.,])([1-9]\d{{0,2}}(?:{SEPARATOR}\d{{3}})+|[1-9]\d{{4,}})"
                    r"(?![A-Za-z0-9])")
ADDRESS = re.compile(r"https?://\S+|\b10\.\d{4,}/\S+")


def numbers(text):
    text = ADDRESS.sub(" ", html.unescape(text))
    return {int(re.sub(SEPARATOR, "", n)) for n in NUMBER.findall(text)}


def leaves(value):
    if isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from leaves(v)
    else:
        yield f"{value:,}" if type(value) is int else str(value)


def pieces(path):
    """(name, text) of a file; the cells of a .csv file and the values of a .json file one by one"""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".csv":
        return [(path.name, cell) for row in csv.reader(text.splitlines()) for cell in row]
    if path.suffix == ".json":
        content = json.loads(text)
        entries = content.items() if isinstance(content, dict) else [(path.name, content)]
        return [(name, leaf) for name, entry in entries for leaf in leaves(entry)]
    return [(path.name, text)]


def printed(root=ROOT):
    """{figure: places that print it}"""
    out: dict = {}
    for path in sorted(root.rglob("*")):
        folders = path.relative_to(root).parts[:-1]
        if path.suffix not in SUFFIXES or any(f in NOT_READ or f.startswith(".") for f in folders):
            continue
        for name, text in pieces(path):
            for n in numbers(text):
                out.setdefault(n, set()).add(name)
    return out


def displayed(root=ROOT):
    """(fixture, slice, sum of displayed deaths, number of cells that are not displayed)"""
    for path in sorted((root / "tests" / "fixtures").iterdir()):
        text = path.read_text(encoding="utf-8")
        try:
            t = parse_html_table(text, 2) if path.suffix == ".html" else parse_xml_table(text)
        except WonderResponseError:
            continue
        cells = {tuple(str(lab.key).strip() for lab in r.labels): parse_count(r.values[0])
                 for r in t.data_rows}
        width = len(next(iter(cells)))
        axes = [sorted({k[i] for k in cells}) for i in range(width)]
        slices = [("all", None, None)] + [(v, i, v) for i in range(width) for v in axes[i]]
        for name, i, v in slices:
            part = [n for k, n in cells.items() if i is None or k[i] == v]
            full = 1
            for j, axis in enumerate(axes):
                full *= 1 if j == i else len(axis)
            yield path.name, name, sum(n or 0 for n in part), full - sum(n is not None for n in part)


def test_numbers_are_recognised():
    n = [f"{90_100_100 + 100 * i:,}" for i in range(9)]
    plain = n[8].replace(",", "")
    text = (f"{n[0]} _{n[1]}_ a/{n[2]} {n[3].replace(',', '_')} {n[4].replace(',', chr(0x2009))} "
            f"{n[5].replace(',', chr(0x202f))} {n[6].replace(',', '&nbsp;')} {n[7]}.0 # {plain}\n"
            f"2001 01001 0.{plain} a{plain}b https://example.org/{plain} 10.5281/zenodo.{plain}")
    assert numbers(text) == {90_100_100 + 100 * i for i in range(9)}


def test_printed_totals_do_not_differ_by_one_to_nine():
    where = printed()
    figures = sorted(where)
    assert len(figures) > 10
    close = [(where[a], where[b]) for a, b in zip(figures, figures[1:]) if b - a <= 9]
    assert not close


def test_printed_totals_do_not_close_a_table():
    figures = printed()
    close = [(figures[n], fixture, part) for fixture, part, total, hidden in displayed() for n in figures
             if (1 <= abs(n - total) <= 9 or 1 <= n - total <= 9 * hidden)
             and not any((source, fixture) in DIFFERENT_DEATHS for source in figures[n])]
    assert not close


def test_label_list_belongs_to_the_figure_files():
    text = (ROOT / "figures" / "figure1_labels.txt").read_text(encoding="utf-8")
    listed = dict(re.findall(r"^(figure1\.\w+) sha256 (\w{64})$", text, re.M))
    actual = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in (ROOT / "figures").iterdir() if p.suffix in {".pdf", ".png", ".tif"}}
    assert listed == actual
