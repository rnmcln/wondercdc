"""Construction and validation of WONDER request documents.

A request is a ``<request-parameters>`` document of name and value pairs.
Several ways of writing it are accepted by the service but change the query
without any error being raised.  This module builds the document so that those
cases do not arise, and :func:`validate_request` reports them when parameters
were assembled elsewhere.

The rules applied here, and the evidence for each, are described in the
package README.  In brief:

* A variable that is selected through a Finder control is read either from its
  ``F_`` parameter (finder mode ``freg``) or from its ``V_`` parameter (finder
  mode ``fadv``).  The parameter that is not read is ignored without notice.
* In advanced mode the ``V_`` parameter must hold one value in which the codes
  are separated by newlines.  Several ``<value>`` elements under an
  advanced-mode ``V_`` parameter are accepted, and only the first is applied.
* Grouping by a hierarchical variable needs a level suffix (``D77.V2-level3``).
* The XML web service refuses grouping or restriction by any location variable
  for vital statistics datasets.
* A request must be complete.  The service does not fill in parameters that
  the request form would have supplied: a Finder in regular mode without its
  ``F_`` parameter is refused ("No values were selected"), and a Finder left
  in regular mode with ``F_`` at ``*All*`` ignores a selection placed in
  ``V_`` and returns a table for all values, without a message.
  :func:`complete_request` overlays the intended parameters on the form
  defaults of the dataset and switches every restricted Finder to advanced
  mode.
* The echo in a response (``<request-parameters>``) is not a sendable
  request: it omits the ``F_`` and ``I_`` Finder fields and the form options,
  and reports Finder selections under ``V_`` whichever field carried them.
  Pass an echo through :func:`complete_request` before sending it again.
* Empty values are dropped.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from .specs import DatasetSpec, base_variable, dataset_code, load_spec

__all__ = [
    "ALL", "code_list", "years", "build_request_xml", "encode_post_body",
    "validate_request", "check_group_by", "RequestProblem", "RequestError",
    "form_defaults", "split_selection", "complete_request", "bundled_defaults",
    "request_from_echo",
]

ALL = "*All*"
NONE = "*None*"
Value = Union[str, int, float, None, Sequence[Union[str, int]]]

LEVEL_SUFFIX = re.compile(r"-level\d+$")
_VAR_PARAM = re.compile(r"^(V|F|I)_(D\d+\.V\d+)$")


class RequestError(ValueError):
    """Raised when a request would be refused or silently altered by WONDER."""

    def __init__(self, problems: Sequence["RequestProblem"]):
        self.problems = list(problems)
        super().__init__("; ".join(p.message for p in self.problems))


@dataclass(frozen=True)
class RequestProblem:
    """A defect found in a set of request parameters.

    ``severity`` is ``"error"`` for defects that change the query result or
    cause the request to be refused, and ``"warning"`` for defects that the
    builder corrects (such as empty values, which it drops).
    """

    parameter: str
    severity: str
    message: str


def code_list(codes: Iterable[Union[str, int]]) -> str:
    """Join a selection into one newline-delimited string.

    This is the form an advanced-mode Finder expects in its ``V_`` parameter.
    Blank entries are discarded; an empty selection raises ``ValueError``
    because WONDER would read it as no restriction at all.

    >>> code_list(["C71.0", "C71.9"])
    'C71.0\\nC71.9'
    """
    items = [str(c).strip() for c in codes]
    items = [c for c in items if c]
    if not items:
        raise ValueError("empty selection")
    for c in items:
        if "\n" in c or "\r" in c:
            raise ValueError(f"selection item {c!r} contains a line break")
    return "\n".join(items)


def years(start: int, end: int) -> str:
    """A contiguous run of years as a newline-delimited selection."""
    if end < start:
        raise ValueError("end year precedes start year")
    return code_list(range(start, end + 1))


def split_selection(value: Value) -> List[str]:
    """Return the individual items of a selection however it was written."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        out: List[str] = []
        for v in value:
            out.extend(split_selection(v))
        return out
    return [p.strip() for p in str(value).splitlines() if p.strip()]


def _spec_for(params: Mapping[str, Value], spec: Optional[DatasetSpec]) -> Optional[DatasetSpec]:
    if spec is not None:
        return spec
    codes = {dataset_code(k) for k in params} | {
        dataset_code(str(v)) for k, v in params.items() if k.startswith("B_") and isinstance(v, str)
    }
    codes.discard(None)
    if len(codes) != 1:
        return None
    try:
        return load_spec(codes.pop())  # type: ignore[arg-type]
    except KeyError:
        return None


def _finder_mode(params: Mapping[str, Value], variable: str) -> Optional[str]:
    number = variable.split(".", 1)[1]
    mode = params.get(f"O_{number}_fmode")
    return None if mode is None else str(mode)


def _is_advanced_finder(params: Mapping[str, Value], variable: str,
                        spec: Optional[DatasetSpec]) -> bool:
    """Whether a V_ parameter for this variable is read as a newline text area."""
    mode = _finder_mode(params, variable)
    if mode is not None:
        return mode == "fadv"
    if spec is not None and variable in spec:
        return bool(spec.get(variable).finder)  # type: ignore[union-attr]
    return False


def _values_for(name: str, value: Value, params: Mapping[str, Value],
                spec: Optional[DatasetSpec]) -> List[str]:
    """The ``<value>`` texts to emit for one parameter."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple, set, frozenset)):
        text = str(value)
        return [text] if text != "" else []
    items = [str(v) for v in value if v is not None and str(v) != ""]
    if not items:
        return []
    m = _VAR_PARAM.match(name)
    if m and m.group(1) == "V" and _is_advanced_finder(params, m.group(2), spec):
        return [code_list(items)]
    return items


def build_request_xml(params: Mapping[str, Value], spec: Optional[DatasetSpec] = None,
                      accept_datause_restrictions: bool = False, as_given: bool = False) -> str:
    """Serialise parameters to a ``<request-parameters>`` document.

    Parameters
    ----------
    params:
        Parameter names mapped to a string or to a sequence of strings.
    spec:
        Dataset specification.  If omitted, the bundled specification is used
        when all parameters refer to one dataset with a bundled specification.
    accept_datause_restrictions:
        Add the ``accept_datause_restrictions`` parameter.  The service
        requires it, either inside the document or as a separate POST field
        (see :func:`encode_post_body`).
    as_given:
        Write every sequence as separate ``<value>`` elements without applying
        the Finder rule below.  Only for reproducing a faulty request.

    A sequence given for the ``V_`` parameter of a variable whose Finder is in
    advanced mode (``O_Vn_fmode`` = ``fadv``, or no mode given and the variable
    uses a Finder) is joined into one newline-delimited value.  Sequences for
    all other parameters, including ``F_`` parameters and ordinary multiple
    selection lists, are written as one ``<value>`` element per item, which is
    the form documented for those parameters.  Empty values are omitted.
    """
    spec = _spec_for(params, spec)
    parts: List[str] = []
    for name, value in params.items():
        if as_given and isinstance(value, (list, tuple)):
            values = [str(v) for v in value if v is not None and str(v) != ""]
        else:
            values = _values_for(name, value, params, spec)
        if not values:
            continue
        body = "".join(f"<value>{html.escape(v, quote=False)}</value>" for v in values)
        parts.append(f"<parameter><name>{html.escape(name)}</name>{body}</parameter>")
    if accept_datause_restrictions and "accept_datause_restrictions" not in params:
        parts.append("<parameter><name>accept_datause_restrictions</name>"
                     "<value>true</value></parameter>")
    return "<request-parameters>" + "".join(parts) + "</request-parameters>"


def bundled_defaults(dataset: str) -> Dict[str, Union[str, List[str]]]:
    """Request-form defaults of a dataset bundled with the package (D77, D157).

    The defaults were read with :func:`form_defaults` from the request form
    pages of each dataset.  For other datasets, read them from the form page
    and pass them to :func:`complete_request` as ``defaults``.
    """
    from importlib import resources

    try:
        text = resources.files("wondercdc").joinpath("defaults").joinpath(f"{dataset}.json").read_text(
            encoding="utf-8")
    except FileNotFoundError:
        raise KeyError(f"no bundled form defaults for {dataset}") from None
    data: Dict[str, Union[str, List[str]]] = json.loads(text)
    return data


def _dataset_of(params: Mapping[str, Value]) -> Optional[str]:
    codes = {dataset_code(k) for k in params} | {
        dataset_code(str(v)) for k, v in params.items()
        if k.startswith(("B_", "M_")) and isinstance(v, str)}
    codes.discard(None)
    return codes.pop() if len(codes) == 1 else None


def complete_request(params: Mapping[str, Value], dataset: Optional[str] = None,
                     defaults: Optional[Mapping[str, Value]] = None,
                     keep_value_lists: bool = False) -> Dict[str, Value]:
    """Complete a set of intended parameters into a request the service accepts.

    Parameters
    ----------
    params:
        The intended parameters (groupings, measures, selections, options),
        for example the echo of a cached response read with
        :func:`wondercdc.request_echo`.
    dataset:
        Dataset code; inferred from the parameter names if omitted.
    defaults:
        Request-form defaults of the dataset; the bundled defaults
        (:func:`bundled_defaults`) are used if omitted.
    keep_value_lists:
        Keep a list given for a ``V_`` parameter as several ``<value>``
        elements.  Only useful to reproduce a request that was sent in that
        form; the service then applies only the first element.

    The parameters are laid over the form defaults.  For every Finder variable
    whose ``V_`` selection is restricted, the Finder is switched to advanced
    mode (``O_Vn_fmode=fadv``), the selection is written as one
    newline-delimited value and ``F_`` is left at ``*All*``.  The radio
    options for the underlying and multiple cause lists and the age grouping
    are set to match restricted or grouped variables, and empty values are
    dropped.

    >>> p = complete_request({"B_1": "D77.V1-level1", "V_D77.V2": ["C71.0", "C71.9"]})
    >>> p["O_V2_fmode"], p["F_D77.V2"], p["V_D77.V2"]
    ('fadv', '*All*', 'C71.0\\nC71.9')
    """
    ds = dataset or _dataset_of(params)
    if ds is None:
        raise ValueError("dataset not identifiable from the parameters; pass dataset=")
    d: Dict[str, Value] = dict(defaults if defaults is not None else bundled_defaults(ds))
    d.update(params)
    finders = [k[2:-6] for k in list(d) if re.fullmatch(r"O_V\d+_fmode", k)]
    for num in finders:
        name = f"V_{ds}.{num}"
        v = d.get(name)
        if v is None or _is_unrestricted(v):
            continue
        d[f"O_{num}_fmode"] = "fadv"
        d[f"F_{ds}.{num}"] = ALL
        if not (keep_value_lists and isinstance(v, (list, tuple))):
            d[name] = code_list(split_selection(v))
    groups = [str(d.get(f"B_{i}", "")) for i in range(1, 6)]
    if not _is_unrestricted(d.get(f"V_{ds}.V4", ALL)):
        d["O_ucd"] = f"{ds}.V4"
    if not _is_unrestricted(d.get(f"V_{ds}.V15", ALL)):
        d["O_mcd"] = f"{ds}.V15"
    for age in ("V51", "V52"):
        if any(base_variable(g) == f"{ds}.{age}" for g in groups):
            d["O_age"] = f"{ds}.{age}"
    d["O_javascript"] = "off"
    return {k: v for k, v in d.items() if v not in ("", [], None)}


def request_from_echo(response_text: str,
                      defaults: Optional[Mapping[str, Value]] = None) -> Dict[str, Value]:
    """The intended parameters of a request, recovered from a response.

    Takes the selections in ``<request-parameters>`` (a parameter echoed with
    several ``<value>`` elements stays a list) and adds the options in
    ``<other-parameters>`` whose value differs from the form default, other
    than Finder modes and options the form does not have.  The result is not
    yet sendable; pass it to :func:`complete_request`.
    """
    out: Dict[str, Value] = {}
    m = re.search(r"<request-parameters>(.*?)</request-parameters>", response_text, re.S)
    if not m:
        raise ValueError("response carries no request echo")
    for name, body in re.findall(r"<parameter>\s*<name>(.*?)</name>(.*?)</parameter>",
                                 m.group(1), re.S):
        vals = [html.unescape(v) for v in re.findall(r"<value>(.*?)</value>", body, re.S)]
        out[html.unescape(name.strip())] = vals[0] if len(vals) == 1 else vals
    ds = _dataset_of(out)
    if defaults is None and ds is not None:
        try:
            defaults = bundled_defaults(ds)
        except KeyError:
            defaults = None
    other = re.search(r"<other-parameters>(.*?)</other-parameters>", response_text, re.S)
    if other and defaults is not None:
        for code, body in re.findall(r'<parameter code="([^"]+)"[^>]*>(.*?)</parameter>',
                                     other.group(1), re.S):
            vals = [html.unescape(v) for v in re.findall(r"<value>(.*?)</value>", body, re.S)]
            if (len(vals) != 1 or code in out or code not in defaults
                    or re.fullmatch(r"O_V\d+_fmode", code) or vals[0] in ("", "false")
                    or vals[0] == defaults[code]):
                continue
            out[code] = vals[0]
    return out


def encode_post_body(request_xml: str, accept_datause_restrictions: bool = True) -> bytes:
    """URL-encode a request document as the POST body the service expects.

    The body is ``request_xml=<document>`` plus, by default, the separate
    ``accept_datause_restrictions=true`` field.  Sending the body, spacing
    requests and handling failures are left to the caller.
    """
    fields: List[Tuple[str, str]] = [("request_xml", request_xml)]
    if accept_datause_restrictions:
        fields.append(("accept_datause_restrictions", "true"))
    return urllib.parse.urlencode(fields).encode("ascii")


def _is_unrestricted(value: Value) -> bool:
    items = split_selection(value)
    return not items or all(i.startswith(ALL) for i in items)


def validate_request(params: Mapping[str, Value], spec: Optional[DatasetSpec] = None,
                     transport: str = "api", raise_on_error: bool = False,
                     defaults: Optional[Mapping[str, Value]] = None) -> List[RequestProblem]:
    """Check request parameters for defects that WONDER does not report.

    Parameters
    ----------
    params:
        The parameters as they will be sent.
    spec:
        Dataset specification; inferred from the parameter names if omitted.
        Without a specification the hierarchy and location checks are skipped.
    transport:
        ``"api"`` for the XML web service or ``"form"`` for the interactive
        request form.  Location variables are checked only for ``"api"``.
    raise_on_error:
        Raise :class:`RequestError` if any problem of severity ``"error"`` is
        found.
    defaults:
        Request-form defaults against which completeness is checked; the
        bundled defaults are used for D77 and D157.  Completeness is checked
        only for the ``"api"`` transport.

    Returns
    -------
    list of RequestProblem, empty when no defect was found.  Severities are
    ``"error"`` (refused, or silently altered), ``"warning"`` (corrected by
    :func:`build_request_xml`) and ``"info"`` (accepted as intended, but the
    output will omit rows; currently only hidden suppressed rows).
    """
    if transport not in ("api", "form"):
        raise ValueError("transport must be 'api' or 'form'")
    spec = _spec_for(params, spec)
    problems: List[RequestProblem] = []

    seen_groups: Dict[str, str] = {}
    for name in sorted(k for k in params if re.fullmatch(r"B_\d+", k)):
        group = str(params[name] or "")
        if group in ("", NONE):
            continue
        if group in seen_groups:
            problems.append(RequestProblem(name, "error",
                            f"{group} is already used by {seen_groups[group]}"))
        seen_groups[group] = name
        var = spec.get(group) if spec else None
        if var is None:
            continue
        if var.hierarchical and not LEVEL_SUFFIX.search(group):
            problems.append(RequestProblem(name, "error",
                f"grouping by hierarchical variable {group} needs a level suffix "
                f"(one of {', '.join(var.levels)})"))
        elif var.hierarchical and group not in var.levels:
            problems.append(RequestProblem(name, "error",
                f"{group} is not a level of {var.code} (valid: {', '.join(var.levels)})"))
        if transport == "api" and var.location:
            problems.append(RequestProblem(name, "error",
                f"the web service refuses grouping by location variable {var.code} "
                f"({var.label}); use the request form, where suppression rules apply"))

    for name, value in params.items():
        if value is None or (isinstance(value, str) and value == ""):
            problems.append(RequestProblem(name, "warning",
                "empty value; dropped by build_request_xml"))
            continue
        m = _VAR_PARAM.match(name)
        if not m:
            continue
        prefix, variable = m.groups()
        var = spec.get(variable) if spec else None
        if transport == "api" and var is not None and var.location and prefix in ("V", "F") \
                and not _is_unrestricted(value):
            problems.append(RequestProblem(name, "error",
                f"the web service refuses restriction by location variable {variable}"))
        mode = _finder_mode(params, variable)
        is_finder = (var.finder if var is not None else mode is not None)
        if not is_finder or prefix == "I":
            continue
        restricted = not _is_unrestricted(value)
        if prefix == "V" and mode == "freg" and restricted:
            problems.append(RequestProblem(name, "error",
                f"O_{variable.split('.', 1)[1]}_fmode is 'freg', so the service reads "
                f"F_{variable} and ignores this selection"))
        if prefix == "F" and mode == "fadv" and restricted:
            problems.append(RequestProblem(name, "error",
                f"O_{variable.split('.', 1)[1]}_fmode is 'fadv', so the service reads "
                f"V_{variable} and ignores this selection"))
        if prefix == "V" and mode == "fadv" and isinstance(value, (list, tuple)) \
                and len(split_selection(value)) > 1:
            problems.append(RequestProblem(name, "warning",
                "several items under an advanced-mode Finder: sent as separate <value> elements "
                "(or repeated parameters) the service applies only one of them; "
                "build_request_xml writes them as one newline-delimited value"))
        if prefix == "V" and mode in (None, "fadv") and isinstance(value, str) \
                and restricted and "," in value and "\n" not in value:
            problems.append(RequestProblem(name, "warning",
                "advanced-mode selections are separated by newlines; a comma-separated "
                "string is read as a single item"))
    if transport == "api":
        problems.extend(_completeness(params, defaults))
        shown = str(params.get("O_show_suppressed", "") or "").lower()
        if shown != "true":
            problems.append(RequestProblem("O_show_suppressed", "info",
                "suppressed rows will be hidden from the table and reported only in a "
                "<message>; set O_show_suppressed=true to have them listed as Suppressed"))
    if raise_on_error and any(p.severity == "error" for p in problems):
        raise RequestError([p for p in problems if p.severity == "error"])
    return problems


def _completeness(params: Mapping[str, Value],
                  defaults: Optional[Mapping[str, Value]]) -> List[RequestProblem]:
    problems: List[RequestProblem] = []
    ds = _dataset_of(params)
    if ds is None:
        return problems
    for key, mode in params.items():
        m = re.fullmatch(r"O_(V\d+)_fmode", key)
        if not m or str(mode) != "freg":
            continue
        f_name = f"F_{ds}.{m.group(1)}"
        if f_name not in params or _is_empty(params[f_name]):
            problems.append(RequestProblem(f_name, "error",
                f"{key} is 'freg' but {f_name} is missing; the service refuses the request "
                "('No values were selected'), or, on the request form, resets the selection "
                "to its default"))
    if defaults is None:
        try:
            defaults = bundled_defaults(ds)
        except KeyError:
            return problems
    missing = [k for k, v in defaults.items() if k not in params and not _is_empty(v)]
    if missing:
        problems.append(RequestProblem(", ".join(missing[:4]) + (" ..." if len(missing) > 4 else ""),
            "error",
            f"request lacks {len(missing)} parameters that the request form supplies; the "
            "service does not fill them in, and a Finder left at its default reads F_ and "
            "ignores V_; build the request with complete_request()"))
    return problems


def _is_empty(value: Value) -> bool:
    if value is None:
        return True
    if isinstance(value, (list, tuple, set, frozenset)):
        return not any(str(v) != "" for v in value)
    return str(value) == ""


def check_group_by(group_by: Sequence[str], hierarchical: Iterable[str] = (),
                   spec: Optional[DatasetSpec] = None) -> None:
    """Raise ``ValueError`` if a hierarchical variable lacks a level suffix.

    Either pass the hierarchical variable codes directly or a dataset
    specification.
    """
    hier = set(hierarchical)
    if spec is not None:
        hier |= set(spec.hierarchical_variables)
    for g in group_by:
        base = base_variable(g)
        if base in hier and not LEVEL_SUFFIX.search(g):
            raise ValueError(
                f"grouping variable {g!r} needs a level suffix, e.g. {base}-level1; "
                "WONDER accepts the bare name without an error")


def form_defaults(html_text: str) -> Dict[str, Union[str, List[str]]]:
    """Read default parameter values from a WONDER request form page.

    Reading the defaults from the live form, rather than keeping a fixed list,
    keeps a request complete when WONDER adds variables to a dataset.  Covers
    ``input`` (text, hidden, checked radio and checkbox), ``select`` (selected
    options, or the first option) and ``textarea`` elements.  Multiple
    selected options are returned as a list.
    """
    d: Dict[str, Union[str, List[str]]] = {}

    def attr(tag: str, name: str) -> Optional[str]:
        m = re.search(r'\b%s\s*=\s*"([^"]*)"' % name, tag, re.I)
        return html.unescape(m.group(1)) if m else None

    for m in re.finditer(r"<input\b[^>]*>", html_text, re.I):
        tag = m.group(0)
        name = attr(tag, "name")
        if not name:
            continue
        typ = (attr(tag, "type") or "text").lower()
        val = attr(tag, "value") or ""
        if typ in ("radio", "checkbox"):
            if re.search(r"\bchecked\b", tag, re.I):
                d[name] = val
            else:
                d.setdefault(name, "")
        elif typ in ("hidden", "text"):
            d[name] = val
    for m in re.finditer(r"<select\b([^>]*)>(.*?)</select>", html_text, re.S | re.I):
        name = attr(m.group(1), "name")
        if not name:
            continue
        options = re.findall(r"<option\b([^>]*)>", m.group(2), re.I)
        chosen = [attr(o, "value") or "" for o in options if re.search(r"\bselected\b", o, re.I)]
        if not chosen and options:
            chosen = [attr(options[0], "value") or ""]
        d[name] = chosen[0] if len(chosen) == 1 else chosen
    for m in re.finditer(r"<textarea\b([^>]*)>(.*?)</textarea>", html_text, re.S | re.I):
        name = attr(m.group(1), "name")
        if not name:
            continue
        content = html.unescape(m.group(2)).strip()
        if not content:
            content = "*All* (The United States)" if name.startswith("I_") else ALL
        d[name] = content
    return d
