"""Offline pipeline on the saved snapshot (re-run fetch_snapshot.py to refresh it).

snapshot Bundles -> tidy tables -> validation -> UCUM normalisation & plausibility
-> quality report + figures -> simulated alarm Bundle (validated) -> reports/

Usage (from the project folder):  python src/run_all.py
"""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import alarm_bundle  # noqa: E402
import flatten  # noqa: E402
import vitals  # noqa: E402
from config import (FIGURES_DIR, OUTPUT_DIR, PROCESSED_DIR, REPORTS_DIR,  # noqa: E402
                    SNAPSHOT_DIR)

PRIORITY_COLORS = {"high": "#d03b3b", "moderate": "#f2a600", "low": "#257de0"}


def snapshot_summary(tables: dict[str, pd.DataFrame]) -> dict:
    """Counts and validation results for the raw snapshot."""
    v = tables["validation"]
    by_type = {}
    for rtype, g in v.groupby("resource_type"):
        invalid = g[g["valid"] == False]  # noqa: E712  (explicit False, not NaN)
        by_type[rtype] = {"resources": len(g), "valid": int((g["valid"] == True).sum()),  # noqa: E712
                          "invalid": len(invalid),
                          "top_errors": invalid["error"].str.split(":").str[0]
                          .value_counts().head(3).to_dict()}
    encounters = json.loads((SNAPSHOT_DIR / "encounters_sample.json").read_text(encoding="utf-8"))
    return {"validation": by_type,
            "observation_rows_flattened": len(tables["observations"]),
            "parse_issues": tables["observations"]["parse_issue"].value_counts().to_dict(),
            "encounters_for_sampled_patients": sum(len(x) for x in encounters.values())}


def plot_alarm_timeline(hr, alarms, path) -> None:
    """Simulated HR series with thresholds and prioritised alarm markers."""
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(range(len(hr)), hr, color="#191919", linewidth=1.5, label="Heart rate (simulated)")
    ax.axhline(alarm_bundle.HIGH_BPM, color=PRIORITY_COLORS["high"], linestyle="--", linewidth=1)
    ax.axhline(alarm_bundle.MODERATE_BPM_THRESHOLD, color=PRIORITY_COLORS["moderate"],
               linestyle="--", linewidth=1)
    for a in alarms:
        ax.scatter(a.minute, a.bpm, s=90, color=PRIORITY_COLORS[a.priority], zorder=3,
                   edgecolor="white", linewidth=1.5, label=f"{a.priority} priority alarm")
        ax.annotate(a.priority.upper(), (a.minute, a.bpm), textcoords="offset points",
                    xytext=(0, 9), ha="center", fontsize=8, color=PRIORITY_COLORS[a.priority],
                    fontweight="bold")
    ax.set_title("SIMULATED monitoring: 3 heart-rate alarms exported as FHIR DetectedIssue",
                 loc="left", fontweight="bold", fontsize=11)
    ax.set_xlabel("Minute", color="#666666")
    ax.set_ylabel("Heart rate (/min)", color="#666666")
    ax.grid(axis="y", color="#e6e6e6")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.text(0.01, 0.01, "Simulated data (seed 42), illustrative rule; not for clinical use.",
             fontsize=7, color="#666666")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    manifest = json.loads((SNAPSHOT_DIR / "manifest.json").read_text(encoding="utf-8"))
    tables = flatten.flatten(flatten.load_snapshot_resources())
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(PROCESSED_DIR / f"{name}.csv", index=False)

    df = vitals.normalise(tables["observations"], manifest["fetched_at_utc"])
    df.to_csv(PROCESSED_DIR / "vitals_normalised.csv", index=False)
    quality = vitals.quality_report(df)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    quality.to_csv(REPORTS_DIR / "vitals_quality_report.csv", index=False)
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    vitals.plot_distributions(df, FIGURES_DIR / "vital_sign_distributions.png")

    hr = alarm_bundle.simulate_heart_rate()
    alarms = alarm_bundle.detect_alarms(hr)
    bundle = alarm_bundle.build_bundle(alarms)
    problems = alarm_bundle.validate_bundle(bundle)
    if problems:
        raise ValueError(f"generated bundle has unresolved references: {problems}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "simulated_alarm_bundle.json").write_text(json.dumps(bundle, indent=2))
    plot_alarm_timeline(hr, alarms, FIGURES_DIR / "simulated_alarm_timeline.png")

    summary = {"snapshot": {k: manifest[k] for k in ("server", "fetched_at_utc", "requests_made")},
               **snapshot_summary(tables), **vitals.bp_consistency(df),
               "unit_unconvertible": df["conversion"].value_counts().to_dict(),
               "alarms": [{"minute": a.minute, "priority": a.priority, "bpm": float(a.bpm),
                           "rule": a.rule} for a in alarms],
               "bundle_entries": len(bundle["entry"]),
               "bundle_validation": alarm_bundle.validation_record(bundle)}
    (REPORTS_DIR / "pipeline_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(quality.to_string(index=False))
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
