"""Parsing of WONDER result tables from both transports.

Both the XML web service and the interactive request form print a label only
in the first row of a block and mark how many rows it covers (attribute ``r``
in XML, ``rowspan`` in HTML).  Subtotal and total rows replace one or more
label cells by a single cell spanning those columns (attribute ``c`` in XML)
and carry their figures in ``dt`` rather than ``v`` attributes.  A parser that
reads cells by position misaligns every row after the first in each block.

Cell values are returned as the strings WONDER printed.  :func:`parse_count`,
:func:`parse_number` and :func:`cell_status` interpret them; markers such as
``Suppressed``, ``Unreliable``, ``Not Applicable`` and ``Missing`` are never
converted to zero.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

__all__ = [
    "Label", "Row", "Table", "TableNotices", "parse_xml_table", "parse_html_table",
    "parse_count", "parse_number", "parse_interval", "cell_status", "to_int",
    "response_messages", "request_echo", "table_notices", "is_processing_error",
    "WonderResponseError",
]


class WonderResponseError(ValueError):
    """The response holds no results table; ``messages`` carries WONDER's text."""

    def __init__(self, messages: List[str], title: str = ""):
        self.messages = messages
        self.title = title
        detail = "; ".join(messages) if messages else "no message in response"
        super().__init__(f"{title or 'no results table'}: {detail}")


@dataclass(frozen=True)
class Label:
    """A row label: the code WONDER attaches (if any) and the printed text."""

    code: Optional[str]
    text: Optional[str]

    @property
    def key(self) -> Optional[str]:
        """The code if present, otherwise the text."""
        return self.code if self.code is not None else self.text


@dataclass(frozen=True)
class Row:
    """One table row.

    ``kind`` is ``"data"`` for ordinary rows, ``"subtotal"`` for rows that
    total over one or more inner grouping columns and ``"total"`` for the
    grand total.  In subtotal and total rows the labels of the columns being
    totalled over are ``Label(None, None)``.
    """

    labels: Tuple[Label, ...]
    values: Tuple[str, ...]
    kind: str = "data"

    def key(self) -> Tuple[Optional[str], ...]:
        return tuple(lab.key for lab in self.labels)


@dataclass
class TableNotices:
    """What the response says about rows it has left out.

    WONDER reports hidden rows only in its message list, not in the table.
    """

    suppressed_rows_hidden: bool = False
    zero_rows_hidden: bool = False
    totals_unavailable: bool = False
    hidden_values_in_totals: bool = False
    messages: List[str] = field(default_factory=list)


@dataclass
class Table:
    """A parsed results table."""

    columns: Tuple[str, ...]
    rows: List[Row]
    notices: TableNotices = field(default_factory=TableNotices)

    @property
    def data_rows(self) -> List[Row]:
        return [r for r in self.rows if r.kind == "data"]

    @property
    def total_row(self) -> Optional[Row]:
        totals = [r for r in self.rows if r.kind == "total"]
        return totals[-1] if totals else None

    def column_sum(self, index: int = 0) -> int:
        """Sum of a count column over data rows; unparseable cells count as 0.

        This is the figure a naive analysis obtains.  Compare it with a total
        obtained independently before relying on it (see
        :func:`wondercdc.checks.reconcile`).
        """
        return sum(parse_count(r.values[index]) or 0 for r in self.data_rows
                   if index < len(r.values))

    def to_records(self, measures: Optional[List[str]] = None) -> List[Dict[str, object]]:
        """Data rows as dictionaries, with code and label for each grouping column."""
        out = []
        for r in self.data_rows:
            rec: Dict[str, object] = {}
            for name, lab in zip(self.columns, r.labels):
                rec[f"{name}_code"] = lab.code
                rec[name] = lab.text
            names = measures or [f"m{i + 1}" for i in range(len(r.values))]
            rec.update(zip(names, r.values))
            out.append(rec)
        return out


_MARKERS = {
    "suppressed": "suppressed",
    "unreliable": "unreliable",
    "not applicable": "not_applicable",
    "missing": "missing",
    "not available": "not_available",
}


def cell_status(value: Optional[str]) -> str:
    """Classify a printed cell.

    Returns ``"value"`` for a number (or an interval), ``"unreliable"`` for a
    rate printed as ``Unreliable`` or with an ``(Unreliable)`` qualifier,
    ``"suppressed"``, ``"not_applicable"``, ``"missing"``, ``"not_available"``,
    ``"empty"`` for a blank cell or ``None``, and ``"other"`` otherwise.
    """
    if value is None:
        return "empty"
    v = html.unescape(value).replace("\xa0", " ").strip()
    if not v:
        return "empty"
    low = v.lower()
    if low in _MARKERS:
        return _MARKERS[low]
    if "(unreliable)" in low:
        return "unreliable"
    if _NUMBER.fullmatch(v) or _INTERVAL.fullmatch(v):
        return "value"
    return "other"


_NUMBER = re.compile(r"-?[\d,]*\.?\d+%?")
_INTERVAL = re.compile(r"\(\s*(-?[\d,.]+)\s*-\s*(-?[\d,.]+)\s*\)")


def parse_count(value: Optional[str]) -> Optional[int]:
    """A printed count as ``int``, or ``None`` for any marker or blank.

    >>> parse_count("315,538")
    315538
    >>> parse_count("Suppressed") is None
    True
    """
    if value is None:
        return None
    v = value.replace(",", "").strip()
    return int(v) if v.isdigit() else None


def parse_number(value: Optional[str]) -> Optional[float]:
    """A printed rate, percentage or population as ``float``, or ``None``.

    A trailing ``%`` is removed (the number is not divided by 100).  A rate
    qualified as ``(Unreliable)`` is returned with its number; use
    :func:`cell_status` to keep the flag.
    """
    if value is None:
        return None
    v = html.unescape(value).replace(",", "").replace("\xa0", " ").strip()
    v = re.sub(r"\s*\(unreliable\)\s*$", "", v, flags=re.I)
    if v.endswith("%"):
        v = v[:-1]
    try:
        return float(v)
    except ValueError:
        return None


def parse_interval(value: Optional[str]) -> Optional[Tuple[float, float]]:
    """A printed confidence interval ``"(4.3 - 4.7)"`` as ``(4.3, 4.7)``."""
    if value is None:
        return None
    m = _INTERVAL.fullmatch(value.strip())
    if not m:
        return None
    return float(m.group(1).replace(",", "")), float(m.group(2).replace(",", ""))


def to_int(value: Optional[str]) -> Optional[int]:
    """Alias of :func:`parse_count`, kept for code written against 0.1."""
    return parse_count(value)


def _strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ").strip()


def response_messages(text: str) -> List[str]:
    """All ``<message>`` texts of an XML response, with markup removed."""
    out = []
    for m in re.findall(r"<message>(.*?)</message>", text, re.S):
        m = re.sub(r"^<!\[CDATA\[|\]\]>$", "", m.strip())
        out.append(re.sub(r"\s+", " ", _strip_tags(m)))
    return out


def is_processing_error(text: str) -> bool:
    """True if the response is WONDER's ``Processing Error`` page."""
    m = re.search(r"<title>(.*?)</title>", text, re.S)
    return bool(m and "processing error" in m.group(1).lower())


def request_echo(text: str) -> Dict[str, List[str]]:
    """The request parameters as the service echoes them back.

    The XML response repeats the request under ``<request-parameters>``.  Each
    parameter maps to the list of its ``<value>`` texts, so a parameter written
    with several value elements has a list longer than one.  Parameters under
    ``<other-parameters>`` (the ``O_`` options) are added with their current
    value.  Returns an empty dict when the response has no echo.
    """
    out: Dict[str, List[str]] = {}
    m = re.search(r"<request-parameters>(.*?)</request-parameters>", text, re.S)
    if m:
        for name, body in re.findall(r"<parameter>\s*<name>(.*?)</name>(.*?)</parameter>",
                                     m.group(1), re.S):
            vals = [html.unescape(v) for v in re.findall(r"<value>(.*?)</value>", body, re.S)]
            out.setdefault(name.strip(), []).extend(vals)
    m = re.search(r"<other-parameters>(.*?)</other-parameters>", text, re.S)
    if m:
        for code, body in re.findall(r'<parameter code="([^"]+)"[^>]*>(.*?)</parameter>',
                                     m.group(1), re.S):
            vals = re.findall(r"<value>(.*?)</value>", body, re.S)
            if vals and code not in out:
                out[code] = [html.unescape(v) for v in vals]
    return out


def table_notices(text: str) -> TableNotices:
    """Read the messages that report hidden rows and unavailable totals.

    Works for both transports; the request form prints the same messages in
    its query criteria section.
    """
    msgs = response_messages(text)
    if not msgs:
        flat = re.sub(r"\s+", " ", _strip_tags(text))
        found = re.findall(r"(Rows with [^.]*\.|Totals are not available[^.]*\.)", flat)
        msgs = list(dict.fromkeys(found))
    n = TableNotices(messages=msgs)
    for msg in msgs:
        low = msg.lower()
        if low.startswith("rows with suppressed"):
            n.suppressed_rows_hidden = True
            if "included in the totals" in low:
                n.hidden_values_in_totals = True
        elif low.startswith("rows with zero"):
            n.zero_rows_hidden = True
        elif low.startswith("totals are not available"):
            n.totals_unavailable = True
    return n


def _group_columns(echo: Dict[str, List[str]]) -> List[str]:
    cols = []
    for i in range(1, 6):
        v = (echo.get(f"B_{i}") or [""])[0]
        if v and v != "*None*":
            cols.append(v)
    return cols


def parse_xml_table(text: str, ncols: Optional[int] = None) -> Table:
    """Parse the ``<data-table>`` of an XML web service response.

    Parameters
    ----------
    text:
        The response document.
    ncols:
        Number of grouping columns.  If omitted it is taken from the ``B_``
        parameters in the request echo.

    Raises
    ------
    WonderResponseError
        If the response has no results table, for example a processing error
        or a refusal of location variables; WONDER's messages are attached.
    """
    if "<data-table" not in text:
        title = re.search(r"<title>(.*?)</title>", text, re.S)
        raise WonderResponseError(response_messages(text), title.group(1) if title else "")
    echo = request_echo(text)
    columns = _group_columns(echo)
    if ncols is None:
        ncols = len(columns)
        if ncols == 0:
            raise ValueError("cannot infer the number of grouping columns; pass ncols")
    columns = (columns + [f"col{i + 1}" for i in range(len(columns), ncols)])[:ncols]
    root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    table = root.find(".//data-table")
    assert table is not None
    carry: List[Optional[List]] = [None] * ncols
    rows: List[Row] = []
    for r in table.findall("r"):
        explicit: List[Tuple[Optional[str], Optional[str], int, int]] = []  # code, text, rowspan, colspan
        values: List[str] = []
        is_total = False
        for c in r:
            if c.get("l") is not None:
                explicit.append((c.get("cd"), (c.get("l") or "").strip(), int(c.get("r") or 1), 1))
            elif c.get("c") is not None:
                explicit.append((None, None, 1, int(c.get("c") or 1)))
                is_total = True
            elif c.get("v") is not None:
                values.append(c.get("v"))  # type: ignore[arg-type]
            elif c.get("dt") is not None:
                values.append(c.get("dt"))  # type: ignore[arg-type]
                is_total = True
        labels = _place_labels(explicit, carry, ncols)
        kind = "data"
        if is_total:
            kind = "total" if all(lab.text is None for lab in labels) else "subtotal"
        rows.append(Row(tuple(labels), tuple(values), kind))
    return Table(tuple(columns), rows, table_notices(text))


def _place_labels(explicit, carry, ncols) -> List[Label]:
    """Fill grouping columns from carried rowspans, then from explicit cells."""
    labels: List[Label] = []
    i = 0
    col = 0
    while col < ncols:
        if carry[col] is not None and carry[col][2] > 0:
            labels.append(Label(carry[col][0], carry[col][1]))
            carry[col][2] -= 1
            col += 1
            continue
        if i < len(explicit):
            code, text, rowspan, colspan = explicit[i]
            i += 1
            for k in range(colspan):
                if col >= ncols:
                    break
                labels.append(Label(code, text))
                carry[col] = [code, text, rowspan - 1] if text is not None else None
                col += 1
        else:
            labels.append(Label(None, None))
            carry[col] = None
            col += 1
    return labels


_CODE_SUFFIX = re.compile(r"^(?P<text>.*?)\s*\((?P<code>[A-Za-z]?\d[\w.\-]*)\)$")
_CODE_PREFIX = re.compile(r"^(?P<code>[A-Z]\d{2}(?:\.\d)?(?:-[A-Z]\d{2}(?:\.\d)?)?)\s*\((?P<text>.*)\)$")


def _split_label(text: str) -> Label:
    """Split a form label such as ``"Alabama (01)"`` or ``"C71.0 (Cerebrum ...)"``."""
    m = _CODE_PREFIX.match(text)
    if m:
        return Label(m.group("code"), m.group("text"))
    m = _CODE_SUFFIX.match(text)
    if m:
        return Label(m.group("code"), m.group("text"))
    return Label(None, text)


def parse_html_table(text: str, ncols: int) -> Table:
    """Parse the results grid returned by the interactive request form.

    Labels of the form ``"Alabama (01)"`` or ``"C71.0 (Cerebrum ...)"`` are
    split into code and text.  Rows whose first header cell reads ``Total``
    are marked as subtotal or total rows.
    """
    start = text.find("Deaths")
    m = re.search(r"<tbody>(.*?)</tbody>", text[start if start >= 0 else 0:], re.S)
    if not m:
        raise WonderResponseError([], "no results table in form response")
    carry: List[Optional[List]] = [None] * ncols
    rows: List[Row] = []
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1), re.S):
        ths = re.findall(r"<th([^>]*)>(.*?)</th>", r, re.S)
        tds = re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
        if not ths and not tds:
            continue
        explicit: List[Tuple[Optional[str], Optional[str], int, int]] = []
        is_total = False
        for attr, body in ths:
            txt = _strip_tags(body)
            rs = re.search(r'rowspan="(\d+)"', attr)
            cs = re.search(r'colspan="(\d+)"', attr)
            rowspan = int(rs.group(1)) if rs else 1
            colspan = int(cs.group(1)) if cs else 1
            if txt.lower() == "total" or not txt:
                is_total = True
                explicit.append((None, None, 1, colspan))
            else:
                lab = _split_label(txt)
                explicit.append((lab.code, lab.text, rowspan, colspan))
        labels = _place_labels(explicit, carry, ncols)
        kind = "data"
        if is_total:
            kind = "total" if all(lab.text is None for lab in labels) else "subtotal"
        rows.append(Row(tuple(labels), tuple(_strip_tags(x) for x in tds), kind))
    return Table(tuple(f"col{i + 1}" for i in range(ncols)), rows, table_notices(text))
