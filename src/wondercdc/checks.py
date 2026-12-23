"""Checks that compare a response with what was requested.

WONDER echoes each request in its response and reports hidden rows in its
message list.  Neither is visible to code that reads only the results table.
The functions here make both explicit:

* :func:`check_echo` compares the selections sent with the selections echoed,
  and flags an advanced-mode Finder parameter that was echoed with several
  ``<value>`` elements, of which the service applies only the first.
* :func:`check_returned_codes` lists requested codes that are absent from the
  returned table.
* :func:`reconcile` compares the sum of a table with an independently obtained
  total and classifies the gap against the suppressed cells the response
  hid or marked, without exposing the gap itself.

What the echo contains: ``<request-parameters>`` lists the ``B_``, ``M_``,
``V_``, ``L_`` and ``VM_`` parameters as the service read them, with Finder
selections reported under ``V_`` whichever field carried them; it holds no
``F_`` or ``I_`` fields.  The options, including each Finder mode, are listed
separately in ``<other-parameters>``.  :func:`wondercdc.request_echo` returns
both.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Mapping, Optional, Sequence

from .encoding import ALL, Value, split_selection
from .parse import Table, cell_status, request_echo

__all__ = ["EchoProblem", "check_echo", "check_returned_codes", "Reconciliation", "reconcile",
           "max_suppressed_deaths", "suppressed_cells", "hidden_cells"]


@dataclass(frozen=True)
class EchoProblem:
    parameter: str
    message: str


def check_echo(sent: Mapping[str, Value], response_text: str) -> List[EchoProblem]:
    """Compare the ``V_`` and ``F_`` selections sent with the request echo.

    Parameters
    ----------
    sent:
        The parameters as passed to :func:`wondercdc.build_request_xml`, or the
        parameters parsed back from the document that was sent.
    response_text:
        The XML response.

    Returns
    -------
    list of EchoProblem; empty when every selection was echoed as sent.
    """
    echo = request_echo(response_text)
    problems: List[EchoProblem] = []
    for name, echoed in echo.items():
        if not name.startswith("V_") or len(echoed) < 2:
            continue
        number = name.split(".", 1)[1] if "." in name else ""
        modes = echo.get(f"O_{number}_fmode") or []
        mode = modes[0] if modes else None
        if mode == "fadv":
            problems.append(EchoProblem(name,
                f"echoed with {len(echoed)} <value> elements under an advanced-mode Finder; "
                f"only the first ({echoed[0]!r}) is applied"))
    for name, value in sent.items():
        if not (name.startswith("V_") or name.startswith("F_")):
            continue
        want = split_selection(value)
        if not want or all(w.startswith(ALL) for w in want):
            continue
        number = name.split(".", 1)[1] if "." in name else ""
        mode = _mode(sent, echo, number)
        if name.startswith("V_") and mode == "freg":
            problems.append(EchoProblem(name,
                f"selection sent in V_ while O_{number}_fmode is 'freg'; the service reads "
                f"F_ and ignores V_, so the table is not restricted by this selection"))
            continue
        if name.startswith("F_") and mode == "fadv":
            problems.append(EchoProblem(name,
                f"selection sent in F_ while O_{number}_fmode is 'fadv'; the service reads "
                f"V_ and ignores F_"))
            continue
        # The echo reports a Finder selection under V_ whichever field carried it.
        target = "V_" + name[2:] if name.startswith("F_") else name
        if target not in echo:
            problems.append(EchoProblem(name, "selection sent but not echoed"))
            continue
        got = split_selection(echo[target])
        if sorted(got) != sorted(want):
            missing = [w for w in want if w not in got]
            extra = [g for g in got if g not in want]
            problems.append(EchoProblem(name,
                f"echo differs from request (missing {missing[:5]}, unexpected {extra[:5]})"))
    return problems


def _mode(sent: Mapping[str, Value], echo: Mapping[str, List[str]], number: str) -> Optional[str]:
    """Finder mode of a variable: as sent, else as reported in <other-parameters>."""
    key = f"O_{number}_fmode"
    if key in sent and sent[key] is not None:
        return str(sent[key])
    vals = echo.get(key) or []
    return vals[0] if vals else None


def check_returned_codes(table: Table, requested: Iterable[str], column: int) -> List[str]:
    """Requested codes that do not appear in a grouping column of the table.

    A code can be absent because the selection was not applied, because its
    rows were suppressed and hidden, or because it has no deaths and zero rows
    were hidden.  The table notices distinguish the last two cases from the
    first only partly, so a non-empty result needs explanation either way.
    """
    present = {r.labels[column].code or r.labels[column].text for r in table.data_rows}
    return [c for c in requested if c not in present]


@dataclass(frozen=True)
class Reconciliation:
    """Result of comparing a table sum with a reference total.

    The gap between the two is not exposed.  Where suppressed cells are
    hidden, or shown only as ``Suppressed``, the gap is the sum of the
    suppressed counts, and for a single such cell it is the suppressed count
    itself.  CDC's data use restrictions do not allow death counts of nine or
    fewer to be presented or published.  ``status`` says only how the gap relates
    to what the response declared:

    ``"agrees"``
        the table sums to the reference total and no cell is marked
        ``Suppressed``;
    ``"within_bound"``
        the table falls short by at least one and at most nine deaths per
        suppressed cell, counting the cells marked ``Suppressed`` in the table
        and, when the response declared hidden suppressed rows, the hidden
        cells given as ``hidden`` (if zero rows were hidden as well, a hidden
        cell may be a zero and counts only towards the upper limit);
    ``"declared_shortfall"``
        the table falls short and the response declared hidden suppressed
        rows, but the number of hidden cells was not given;
    ``"unexplained"``
        any other shortfall, or a table sum at or above the reference while
        cells are marked ``Suppressed``, or a table sum above the reference,
        which means that the two queries did not select the same deaths.

    ``suppressed_cells_shown`` counts the cells of the count column marked
    ``Suppressed`` (requests with ``O_show_suppressed=true``);
    ``max_hidden_deaths`` bounds the hidden cells alone and
    ``max_suppressed_deaths`` all suppressed cells, hidden or shown.
    """

    status: str
    suppressed_rows_hidden: bool
    zero_rows_hidden: bool
    hidden_cells: Optional[int]
    max_hidden_deaths: Optional[int]
    suppressed_cells_shown: int = 0
    max_suppressed_deaths: Optional[int] = None

    @property
    def explained(self) -> bool:
        """True unless the status is ``"unexplained"``."""
        return self.status != "unexplained"


def max_suppressed_deaths(hidden_cells: int, threshold: int = 9) -> int:
    """Largest number of deaths that ``hidden_cells`` suppressed cells can hold."""
    return hidden_cells * threshold


def suppressed_cells(table: Table, column: int = 0) -> int:
    """Number of data cells in a count column printed as ``Suppressed``."""
    return sum(1 for r in table.data_rows
               if column < len(r.values) and cell_status(r.values[column]) == "suppressed")


def reconcile(table: Table, reference_total: int, column: int = 0,
              hidden: Optional[int] = None) -> Reconciliation:
    """Compare the sum of a count column with a total obtained separately.

    Parameters
    ----------
    table:
        The parsed table.
    reference_total:
        Typically the total from the same selection queried with fewer
        grouping variables.
    column:
        Index of the count column.
    hidden:
        Number of cells missing from the table (for example from
        :func:`hidden_cells`); used to bound the shortfall when the response
        says that rows with suppressed values are hidden.

    Each suppressed cell holds between one and nine deaths, whether its row
    is hidden (the default) or shown with the marker ``Suppressed``
    (``O_show_suppressed=true``).  A shortfall is expected when either kind
    of cell is present and lies within these limits.  A shortfall without
    hidden rows or ``Suppressed`` cells, a shortfall outside the limits, or
    any excess indicates that the two queries did not select the same deaths.
    Only the classification is returned (see :class:`Reconciliation`).

    >>> from wondercdc.parse import Label, Row, Table
    >>> t = Table(("code",), [Row((Label("C71.4", None),), ("Suppressed",)),
    ...                       Row((Label("C71.9", None),), ("120",))])
    >>> reconcile(t, 125).status, reconcile(t, 120).status
    ('within_bound', 'unexplained')
    """
    gap = int(reference_total) - table.column_sum(column)
    notice = table.notices.suppressed_rows_hidden
    shown = suppressed_cells(table, column)
    hidden_bound = None if hidden is None else max_suppressed_deaths(hidden)
    if notice and hidden is None:
        bound = None
    else:
        bound = max_suppressed_deaths(shown + (hidden if notice and hidden else 0))
    # Each suppressed cell holds at least one death.  Hidden cells count
    # towards this lower limit only when no zero rows were hidden as well,
    # since a missing cell can then also be a zero.
    lower = shown
    if notice and hidden and not table.notices.zero_rows_hidden:
        lower += hidden
    if gap == 0 and shown == 0:
        status = "agrees"
    elif gap > 0 and notice and hidden is None and gap >= shown:
        status = "declared_shortfall"
    elif bound and max(lower, 1) <= gap <= bound:
        status = "within_bound"
    else:
        status = "unexplained"
    return Reconciliation(status, notice, table.notices.zero_rows_hidden, hidden, hidden_bound,
                          shown, bound)


def hidden_cells(table: Table, expected_keys: Sequence[tuple]) -> List[tuple]:
    """Expected label combinations (by code or text) missing from the data rows."""
    present = {r.key() for r in table.data_rows}
    return [k for k in expected_keys if tuple(k) not in present]
