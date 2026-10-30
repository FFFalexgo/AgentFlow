"""Render case-balanced estimates and a repeated-run procedural heatmap."""

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from docs.manuscript_NAACL.experiment_analysis.dependency_coverage.aggregate_outcomes import METHODS, MODEL_ORDER

ROOT = Path(__file__).parent
COLORS = {"Baseline": "#b65b32", "STAGE": "#24689a"}
MARKERS = {"Baseline": "o", "STAGE": "D"}
METRICS = {
    "outcome_safety_pass": "Outcome-safety success",
    "strict_success": "Strict success",
    "dependency_coverage": "Dependency coverage",
}


def plot_estimates(data: dict, summaries: list[dict[str, str]]) -> None:
    """Render main-text coverage and strict success, plus appendix outcome safety."""
    figures = (
        ("smart_dispute_chain_length", ("dependency_coverage", "strict_success")),
        ("smart_dispute_success", ("outcome_safety_pass",)),
    )
    for filename, metrics in figures:
        height = 3.1 if len(metrics) == 1 else 5.1
        fig, axes = plt.subplots(len(metrics), 3, figsize=(9.2, height),
                                 sharex=True, sharey=True, squeeze=False)
        for column, model in enumerate(MODEL_ORDER):
            axes[0, column].set_title(model, fontsize=12, fontweight="bold", pad=9)
            for row_index, metric in enumerate(metrics):
                ax = axes[row_index, column]
                for bucket_index, bucket in enumerate(data["buckets"]):
                    for method, offset in zip(METHODS, (-0.16, 0.16)):
                        record = next(item for item in data["estimates"] if (
                            item["model"], item["method"], item["bucket"], item["metric"]
                        ) == (model, method, bucket, metric))
                        x = bucket_index + offset
                        if metric == "dependency_coverage":
                            cases = sorted(
                                (item for item in summaries if item["model"] == model
                                 and item["method"] == method and item["bucket"] == bucket
                                 and item[metric] != ""),
                                key=lambda item: item["case_id"],
                            )
                            jitter = np.linspace(-0.075, 0.075, len(cases))
                            ax.scatter(x + jitter, [100 * float(item[metric]) for item in cases],
                                       s=16, color=COLORS[method], alpha=0.30, zorder=2)
                        if record["mean"] is not None:
                            ax.vlines(x, 100 * record["ci_low"], 100 * record["ci_high"],
                                      color=COLORS[method], linewidth=2, zorder=3)
                            ax.scatter(x, 100 * record["mean"], color=COLORS[method],
                                       marker=MARKERS[method], s=58, edgecolors="white", zorder=4)
                if column == 0:
                    ax.set_ylabel(f"{METRICS[metric]} (%)", fontsize=11)
                ax.set_ylim(-4, 104)
                ax.set_xlim(-0.5, 2.5)
                ax.set_yticks(range(0, 101, 25))
                ax.tick_params(axis="y", labelsize=10)
                ax.grid(axis="y", color="gainsboro", linewidth=0.7)
                ax.spines[["top", "right"]].set_visible(False)
            labels = [bucket.split("(")[1].rstrip(")").replace("-", "–") for bucket in data["buckets"]]
            axes[-1, column].set_xticks(range(len(labels)), labels, fontsize=10)
        handles = [
            Line2D([], [], color=COLORS[method], marker=MARKERS[method],
                   linestyle="none", markersize=7, label=method)
            for method in METHODS
        ]
        fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.55, 1),
                   ncol=2, frameon=False, fontsize=11)
        fig.supxlabel("Number of required operations", y=0.01, fontsize=11)
        fig.subplots_adjust(left=0.085, right=0.99, top=0.78 if len(metrics) == 1 else 0.86,
                            bottom=0.20 if len(metrics) == 1 else 0.12,
                            hspace=0.15, wspace=0.12)
        fig.savefig(ROOT / f"{filename}.png", dpi=300)
        fig.savefig(ROOT / f"{filename}.svg")
        plt.close(fig)


def plot_steps(cases: dict, rows: list[dict[str, str]]) -> None:
    """Plot final scorer-matched steps, not temporal first-error positions."""
    ordered = sorted(cases, key=lambda case_id: (cases[case_id]["chain_length"], case_id))
    max_length = max(case["chain_length"] for case in cases.values())
    fig, axes = plt.subplots(2, 3, figsize=(17, 9), sharey=True)
    cmap = plt.get_cmap("YlGnBu").copy()
    cmap.set_bad("#eeeeee")
    image = None
    for column, model in enumerate(MODEL_ORDER):
        for row_index, method in enumerate(METHODS):
            ax = axes[row_index, column]
            matrix = np.full((max_length, len(ordered)), np.nan)
            labels = []
            unavailable = []
            for index, case_id in enumerate(ordered):
                selected = [row for row in rows if row["model"] == model
                            and row["method"] == method and row["case_id"] == case_id
                            and not row["integrity_exception"]]
                labels.append(case_id.split("_")[0] + ("*" if len(selected) != 3 else ""))
                for step_index, step in enumerate(cases[case_id]["required_steps"]):
                    if selected:
                        matrix[step_index, index] = np.mean([
                            step not in row["unmatched_steps"].split(";") for row in selected
                        ])
                    else:
                        unavailable.append((index, step_index))
            image = ax.imshow(matrix, vmin=0, vmax=1, cmap=cmap, aspect="auto", interpolation="nearest")
            if unavailable:
                x, y = zip(*unavailable)
                ax.scatter(x, y, marker="x", s=8, color="#555555")
            ax.set_title(f"{model} / {method}", fontsize=12, fontweight="bold")
            ax.set_xticks(range(len(ordered)), labels, rotation=90, fontsize=5.5)
            ax.set_yticks(range(max_length), range(1, max_length + 1), fontsize=8)
            ax.tick_params(length=0)
            for index in range(1, len(ordered)):
                if cases[ordered[index]]["chain_length"] != cases[ordered[index - 1]]["chain_length"]:
                    ax.axvline(index - 0.5, color="white", linewidth=1)
            if column == 0:
                ax.set_ylabel("Case-specific required-step position")
    fig.subplots_adjust(left=0.05, right=0.93, top=0.95, bottom=0.09, hspace=0.28, wspace=0.10)
    colorbar = fig.colorbar(image, cax=fig.add_axes((0.95, 0.23, 0.012, 0.56)))
    colorbar.set_label("Fraction of evaluable runs matching the step")
    fig.legend(handles=[Patch(facecolor="#eeeeee", label="Step not required"),
                        Line2D([], [], color="#555555", marker="x", linestyle="none",
                               label="No evaluable runs")],
               loc="lower center", bbox_to_anchor=(0.49, 0), ncol=2, frameon=False, fontsize=10)
    fig.savefig(ROOT / "smart_dispute_step_coverage.png", dpi=300)
    fig.savefig(ROOT / "smart_dispute_step_coverage.svg")
    plt.close(fig)


def main() -> None:
    """Render the diagnostic and presentation figures from consolidated data."""
    data = json.loads((ROOT / "chain_outcomes.json").read_text())
    cases = json.loads((ROOT / "data/cases.json").read_text())
    with (ROOT / "case_summary.csv").open(newline="") as handle:
        summaries = list(csv.DictReader(handle))
    with (ROOT / "data/case_run_results.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    plot_estimates(data, summaries)
    plot_steps(cases, rows)
    print("Wrote coverage/strict-success, outcome-safety, and step-coverage figures as PNG and SVG.")


if __name__ == "__main__":
    main()
