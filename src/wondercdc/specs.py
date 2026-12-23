"""Dataset descriptions used to validate requests before they are sent.

A WONDER response embeds a ``<dataset>`` element that lists every variable,
whether it is hierarchical, whether its selections go through a Finder control,
and which variables carry geography.  :class:`DatasetSpec` holds that
information.  Specifications for the two final Multiple Cause of Death files
(D77, 1999 to 2020; D157, 2018 onwards) ship with the package; any other
dataset can be described with :meth:`DatasetSpec.from_response`.
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from typing import Dict, List, Optional

__all__ = ["VariableSpec", "DatasetSpec", "load_spec", "available_specs", "dataset_code",
           "base_variable"]


@dataclass(frozen=True)
class VariableSpec:
    """One variable of a WONDER dataset.

    Attributes
    ----------
    code:
        Variable code, for example ``"D77.V2"``.
    label:
        Label shown on the request form.
    hierarchical:
        True when the variable is a code hierarchy (years and months, ICD-10
        chapters to four-character codes, regions to counties).  Grouping by
        such a variable needs a level suffix such as ``-level3``.
    finder:
        True when selections are made through a Finder control.  The finder
        mode parameter (``O_V2_fmode`` for ``D77.V2``) then decides whether
        the ``F_`` or the ``V_`` parameter is read.
    levels:
        Valid grouping codes for hierarchical variables, in order.
    location:
        True for regions, states, counties and urbanisation classes, which
        the XML web service refuses for vital statistics datasets.
    """

    code: str
    label: str = ""
    hierarchical: bool = False
    finder: bool = False
    levels: tuple = ()
    location: bool = False

    @property
    def number(self) -> str:
        """The part after the dataset prefix, e.g. ``"V2"`` for ``"D77.V2"``."""
        return self.code.split(".", 1)[1]

    @property
    def finder_mode_parameter(self) -> str:
        """Name of the parameter that selects the Finder mode, e.g. ``O_V2_fmode``."""
        return f"O_{self.number}_fmode"


@dataclass
class DatasetSpec:
    """Variables of one WONDER dataset, keyed by variable code."""

    code: str
    label: str = ""
    vintage: Optional[str] = None
    variables: Dict[str, VariableSpec] = field(default_factory=dict)

    def __contains__(self, code: str) -> bool:
        return base_variable(code) in self.variables

    def get(self, code: str) -> Optional[VariableSpec]:
        """Return the variable for a code with or without a level suffix."""
        return self.variables.get(base_variable(code))

    @property
    def location_variables(self) -> List[str]:
        return sorted(c for c, v in self.variables.items() if v.location)

    @property
    def hierarchical_variables(self) -> List[str]:
        return sorted(c for c, v in self.variables.items() if v.hierarchical)

    @classmethod
    def from_dict(cls, data: dict) -> "DatasetSpec":
        variables = {
            code: VariableSpec(
                code=code,
                label=v.get("label", ""),
                hierarchical=bool(v.get("hierarchical")),
                finder=bool(v.get("finder")),
                levels=tuple(v.get("levels", ())),
                location=bool(v.get("location")),
            )
            for code, v in data["variables"].items()
        }
        return cls(code=data["code"], label=data.get("label", ""),
                   vintage=data.get("vintage"), variables=variables)

    @classmethod
    def from_response(cls, text: str) -> "DatasetSpec":
        """Build a specification from the ``<dataset>`` element of any response.

        Raises ``ValueError`` if the response carries no dataset description,
        which is the case for processing-error pages.
        """
        m = re.search(r"<dataset\b([^>]*)>(.*?)</dataset>", text, re.S)
        if not m:
            raise ValueError("response contains no <dataset> description")
        attrs = dict(re.findall(r'(\S+)="([^"]*)"', m.group(1)))
        variables: Dict[str, VariableSpec] = {}
        pattern = re.compile(r"<variable\b([^>]*?)(/>|>(.*?)</variable>)", re.S)
        for vm in pattern.finditer(m.group(2)):
            vattrs = dict(re.findall(r'(\S+)="([^"]*)"', vm.group(1)))
            code = vattrs.get("code")
            if not code or code in variables:
                continue
            inner = vm.group(3) or ""
            types = vattrs.get("type", "").split(",")
            levels = re.findall(r'<hier-level code="([^"]+)"[^>]*type="([^"]*)"', inner)
            controls = re.findall(r'<other-param-control code="([^"]+)"', inner)
            location = (any(c in ("O_location", "O_urban") for c in controls)
                        or any("geo=" in lt for _, lt in levels))
            variables[code] = VariableSpec(
                code=code,
                label=html.unescape(vattrs.get("label", "")),
                hierarchical="hier1" in types,
                finder=vattrs.get("use-finder") == "true",
                levels=tuple(lc for lc, _ in levels),
                location=location,
            )
        return cls(code=attrs.get("code", ""), label=html.unescape(attrs.get("label", "")),
                   vintage=attrs.get("vintage"), variables=variables)

    def to_dict(self) -> dict:
        return {
            "code": self.code, "label": self.label, "vintage": self.vintage,
            "variables": {
                c: {"label": v.label, "hierarchical": v.hierarchical, "finder": v.finder,
                    "levels": list(v.levels), "location": v.location}
                for c, v in sorted(self.variables.items())
            },
        }


def base_variable(code: str) -> str:
    """Strip a level suffix: ``"D77.V2-level3"`` becomes ``"D77.V2"``."""
    return code.split("-", 1)[0]


def dataset_code(name: str) -> Optional[str]:
    """Dataset prefix of a parameter or variable name, or None.

    >>> dataset_code("V_D77.V2")
    'D77'
    >>> dataset_code("O_V2_fmode") is None
    True
    """
    m = re.search(r"(?:^|[^A-Za-z0-9])(D\d+)\.V\d+", name)
    return m.group(1) if m else None


def available_specs() -> List[str]:
    """Dataset codes with a bundled specification."""
    folder = resources.files("wondercdc") / "specs"
    return sorted(p.name[:-5] for p in folder.iterdir() if p.name.endswith(".json"))


def load_spec(code: str) -> DatasetSpec:
    """Load a bundled specification, e.g. ``load_spec("D77")``."""
    path = resources.files("wondercdc") / "specs" / f"{code}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise KeyError(f"no bundled specification for {code!r}; "
                       f"use DatasetSpec.from_response() instead") from None
    return DatasetSpec.from_dict(data)
