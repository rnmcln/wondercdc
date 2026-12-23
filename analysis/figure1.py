"""Figure 1: deaths returned by live requests that differ only in how a selection is written.

Reads results/evidence.json (written by analysis/evidence.py from the live
responses of 10 December 2026) and writes figures/figure1.pdf (vector),
figures/figure1.png and figures/figure1.tif (600 dpi, RGB), sized for a
full-width (170 mm) BMC figure, and figures/figure1_labels.txt, the numbers
printed in it with the digests of the three files, which
tests/test_printed_totals.py reads.

    python analysis/figure1.py
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.text import Text  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MM = 1 / 25.4
INK = "#222222"
GREY = "#8c8c8c"
LIGHT = "#d0d0d0"
ACCENT = "#a6611a"  # muted ochre; used only for responses that were altered without a message


def style() -> None:
    family = "Inter" if any(f.name == "Inter" for f in font_manager.fontManager.ttflist) else "Arial"
    plt.rcParams.update({
        "font.family": family, "font.size": 7, "axes.labelsize": 7, "xtick.labelsize": 6.5,
        "ytick.labelsize": 6.5, "axes.linewidth": 0.5, "xtick.major.width": 0.5,
        "ytick.major.width": 0.5, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": INK,
        "xtick.color": INK, "ytick.color": INK, "axes.labelcolor": INK, "text.color": INK,
        "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 600,
    })


def dot(ax, x, y, altered):
    ax.plot([0, x], [y, y], color=LIGHT, lw=0.6, zorder=1, solid_capstyle="butt")
    if altered:
        ax.scatter([x], [y], s=16, facecolors="white", edgecolors=ACCENT, linewidths=0.9, zorder=2)
    else:
        ax.scatter([x], [y], s=16, color=INK, zorder=2)


def main() -> None:
    live = json.loads((ROOT / "results" / "evidence.json").read_text())["live"]
    d, chk = live["derived"], live["checks"]
    style()
    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(170 * MM, 78 * MM),
                                     gridspec_kw={"width_ratios": [1.55, 1], "wspace": 0.12})
    fig.subplots_adjust(left=0.01, right=0.985, bottom=0.13, top=0.93)

    # Panel a: deaths returned as a percentage of the correctly written request
    groups = [
        ("C71.0 to C71.9, underlying cause, 1999 to 2020 (100%% = %s)" % f"{d['reference_deaths_q01']:,}", [
            ("One newline-delimited value", 100.0, False),
            ("Ten <value> elements, C71.0 first", d["q03_pct"], True),
            ("Ten <value> elements, C71.9 first", d["L8_value_elements_reversed_pct_of_q01"], True),
            ("Ten repeated V_ parameters", d["L1_repeated_parameter_pct_of_q01"], True),
        ]),
        ("Years 2019 and 2020, same codes (100%% = %s)" % f"{d['years_2019_2020_reference']:,}", [
            ("2019 and 2020 rows of the request by year (reference)", 100.0, False),
            ("Two <value> elements, 2019 first", d["L2_year_value_elements_pct"], True),
            ("Two <value> elements, 2020 first", d["L2r_year_value_elements_reversed_pct"], True),
        ]),
        ("T40.1, T40.2, T40.4, multiple cause, 1999 to 2020 (100%% = %s)"
         % f"{d['opioid_newline_deaths']:,}", [
            ("One newline-delimited value", 100.0, False),
            ("Three <value> elements, T40.1 first", d["opioid_elements_pct"], True),
        ]),
    ]
    y = 0.0
    for title, rows in groups:
        ax_a.text(0, y, title, ha="left", va="bottom", fontsize=6.5, color=INK, style="italic")
        y -= 0.55
        for label, pct, altered in rows:
            dot(ax_a, pct, y, altered)
            ax_a.text(0, y + 0.13, label, ha="left", va="bottom", fontsize=6.3, color=INK)
            lab = "100%" if not altered else f"{pct:.1f}%"
            ax_a.annotate(lab, (pct, y), xytext=(5, 0), textcoords="offset points",
                          ha="left", va="center", fontsize=6.3)
            y -= 0.62
        y -= 0.25
    ax_a.set_ylim(y + 0.3, 0.45)
    ax_a.set_yticks([])
    ax_a.spines["left"].set_visible(False)
    ax_a.set_xlim(0, 112)
    ax_a.set_xticks([0, 25, 50, 75, 100])
    ax_a.spines["bottom"].set_bounds(0, 100)
    ax_a.set_xlabel("Deaths returned, % of the correctly written request")

    # Panel b: requests whose Finder was left in regular mode, against the same
    # intent completed with the Finder in advanced mode.  Only rounded ratios are
    # drawn, because marker positions in the PDF can be read back exactly.
    groups_b = [
        ("D77, C71.0 to C71.9 as underlying cause", "Echo merged over the form defaults",
         d["L5_multiple_of_q01"], chk["L5_echo_over_defaults"]["deaths"]),
        ("D76, the same codes", "Built by wonderapi getData()",
         d["d76_multiple_of_completed"], d["d76_wonderapi_deaths"]),
    ]
    yy = 0.0
    for title, label_b, multiple, all_causes in groups_b:
        ax_b.text(1, yy, title, ha="left", va="bottom", fontsize=6.5, color=INK, style="italic")
        yy -= 0.55
        for label, value, altered in (("Completed by complete_request", 1, False), (label_b, multiple, True)):
            ax_b.plot([1, value], [yy, yy], color=LIGHT, lw=0.6, zorder=1)
            if altered:
                ax_b.scatter([value], [yy], s=16, facecolors="white", edgecolors=ACCENT,
                             linewidths=0.9, zorder=2, clip_on=False)
            else:
                ax_b.scatter([value], [yy], s=16, color=INK, zorder=2, clip_on=False)
            ax_b.annotate(label, (1, yy), xytext=(0, 3) if altered else (5, 0),
                          textcoords="offset points", ha="left",
                          va="bottom" if altered else "center", fontsize=6.3)
            if altered:
                ax_b.annotate(f"about {value:.0f} times", (value, yy), xytext=(5, 0),
                              textcoords="offset points", ha="left", va="center", fontsize=6.3)
                ax_b.annotate(f"{all_causes:,} deaths, all causes", (value, yy), xytext=(0, -5),
                              textcoords="offset points", ha="right", va="top", fontsize=6.3)
            yy -= 0.62
        yy -= 0.35
    ax_b.set_xscale("log")
    ax_b.set_xlim(1, 600)
    ax_b.set_xticks([1, 10, 100])
    ax_b.set_xticklabels(["1", "10", "100"])
    ax_b.minorticks_off()
    ax_b.spines["bottom"].set_bounds(1, 200)
    ax_b.set_ylim(y + 0.3, 0.45)
    ax_b.set_yticks([])
    ax_b.spines["left"].set_visible(False)
    ax_b.set_xlabel("Multiple of the completed request (log scale)")

    for ax, letter in ((ax_a, "a"), (ax_b, "b")):
        ax.text(0.0, 1.03, letter, transform=ax.transAxes, fontsize=8, ha="left", va="bottom")
    out = ROOT / "figures"
    out.mkdir(exist_ok=True)
    fig.savefig(out / "figure1.pdf", bbox_inches="tight", pad_inches=0.02,
                metadata={"CreationDate": None, "ModDate": None})
    fig.savefig(out / "figure1.png", bbox_inches="tight", pad_inches=0.02)
    for ext in ("png",):
        Image.open(out / f"figure1.{ext}").convert("RGB").save(out / f"figure1.{ext}", dpi=(600, 600))
    Image.open(out / "figure1.png").save(out / "figure1.tif", compression="tiff_lzw", dpi=(600, 600))
    labels = [t.get_text() for t in fig.findobj(Text) if re.search(r"\d", t.get_text())]
    # Read by tests/test_printed_totals.py: the numbers drawn and the files they were drawn in.
    digests = [f"figure1.{ext} sha256 {hashlib.sha256((out / f'figure1.{ext}').read_bytes()).hexdigest()}"
               for ext in ("pdf", "png", "tif")]
    (out / "figure1_labels.txt").write_text("\n".join(labels + digests) + "\n", encoding="utf-8")
    print("wrote", out / "figure1.pdf")


if __name__ == "__main__":
    main()
