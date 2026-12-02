"""Vital-sign unit normalisation (UCUM), plausibility checks and quality report."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from config import (BP_COMPONENTS, FIGURES_DIR, PLAUSIBLE, TARGET_UNITS,  # noqa: E402
                    UNIT_ALIASES, VITAL_SIGNS)

LABELS = {**{k: v for k, v in VITAL_SIGNS.items() if k != "85354-9"}, **BP_COMPONENTS}
ALIAS_TO_CANONICAL = {alias: canon for canon, aliases in UNIT_ALIASES.items() for alias in aliases}
PRIMARY = "#257de0"
GRID = "#e6e6e6"
MUTED = "#666666"
F_OFFSET, F_SCALE = 32.0, 5.0 / 9.0     # degF -> Cel: (F - 32) * 5/9


def canonical_unit(raw: str | None) -> str | None:
    """Map a source unit spelling to its UCUM form, or None if unknown."""
    return ALIAS_TO_CANONICAL.get(raw.strip()) if isinstance(raw, str) else None


def convert(value: float, unit: str | None, target: str) -> tuple[float | None, str]:
    """Convert a value to the target UCUM unit. Returns (value, how)."""
    if pd.isna(value):
        return None, "missing value"
    if pd.isna(unit):                  # None or NaN (pandas turns missing map results into NaN)
        return None, "unknown unit"
    if unit == target:
        return float(value), "as is"
    if unit == "[degF]" and target == "Cel":
        return round((float(value) - F_OFFSET) * F_SCALE, 2), "converted [degF]->Cel"
    return None, f"no conversion {unit}->{target}"


def normalise(obs: pd.DataFrame, fetched_at: str) -> pd.DataFrame:
    """Add UCUM unit, converted value, plausibility and date-quality flags."""
    df = obs[obs["loinc_code"].isin(TARGET_UNITS)].copy()
    df["measure"] = df["loinc_code"].map(LABELS)
    df["target_unit"] = df["loinc_code"].map(TARGET_UNITS)
    df["unit_ucum"] = df["unit_raw"].map(canonical_unit)
    df["unit_respelled"] = df["unit_ucum"].notna() & (df["unit_raw"] != df["unit_ucum"])
    converted = [convert(v, u, t) for v, u, t in
                 zip(df["value"], df["unit_ucum"], df["target_unit"])]
    df["value_norm"] = [c[0] for c in converted]
    df["conversion"] = [c[1] for c in converted]
    low = df["loinc_code"].map(lambda c: PLAUSIBLE[c][0])
    high = df["loinc_code"].map(lambda c: PLAUSIBLE[c][1])
    df["implausible"] = df["value_norm"].notna() & ~df["value_norm"].between(low, high)
    # format="ISO8601": FHIR dateTimes mix precisions (date, dateTime +tz); without it
    # pandas infers one format from the first value and coerces the rest to NaT.
    when = pd.to_datetime(df["effective"], errors="coerce", utc=True, format="ISO8601")
    df["missing_date"] = when.isna()
    df["future_date"] = when > pd.Timestamp(fetched_at)
    df["usable"] = df["value_norm"].notna() & ~df["implausible"]
    return df


def bp_consistency(df: pd.DataFrame) -> dict:
    """Panels where systolic <= diastolic (physiologically impossible)."""
    wide = (df[df["panel_code"] == "85354-9"]
            .pivot_table(index="observation_id", columns="loinc_code", values="value_norm",
                         aggfunc="first"))
    both = wide.dropna(subset=[c for c in BP_COMPONENTS if c in wide.columns])
    bad = int((both.get("8480-6") <= both.get("8462-4")).sum()) if len(both) else 0
    return {"bp_panels_with_both_values": len(both), "bp_systolic_le_diastolic": bad}


def quality_report(df: pd.DataFrame) -> pd.DataFrame:
    """Per-measure data-quality and distribution summary."""
    rows = []
    for code, g in df.groupby("loinc_code"):
        ok = g.loc[g["usable"], "value_norm"]
        rows.append({
            "loinc_code": code, "measure": LABELS[code], "target_unit": TARGET_UNITS[code],
            "values": len(g), "missing_value": int(g["value"].isna().sum()),
            "unit_missing_or_unknown": int((g["value"].notna() & g["unit_ucum"].isna()).sum()),
            "unit_respelled_to_ucum": int(g["unit_respelled"].sum()),
            "converted_degF": int((g["conversion"] == "converted [degF]->Cel").sum()),
            "implausible": int(g["implausible"].sum()),
            "missing_date": int(g["missing_date"].sum()),
            "future_date": int(g["future_date"].sum()),
            "usable": len(ok), "usable_pct": round(100 * len(ok) / len(g), 1),
            "median": round(ok.median(), 1) if len(ok) else None,
            "p25": round(ok.quantile(0.25), 1) if len(ok) else None,
            "p75": round(ok.quantile(0.75), 1) if len(ok) else None,
        })
    return pd.DataFrame(rows)


def plot_distributions(df: pd.DataFrame, path) -> None:
    """Small multiples: histogram of usable normalised values per measure."""
    codes = [c for c in LABELS if c in set(df["loinc_code"])]
    fig, axes = plt.subplots(2, 3, figsize=(12, 6.5))
    for ax, code in zip(axes.ravel(), codes):
        vals = df.loc[(df["loinc_code"] == code) & df["usable"], "value_norm"]
        ax.hist(vals, bins=30, color=PRIMARY, edgecolor="white", linewidth=0.5)
        ax.set_title(f"{LABELS[code]} (LOINC {code})", loc="left", fontsize=10, fontweight="bold")
        ax.set_xlabel(f"{TARGET_UNITS[code]}  ·  n={len(vals)}", color=MUTED, fontsize=9)
        ax.tick_params(colors=MUTED, labelsize=8)
        ax.grid(axis="y", color=GRID)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    for ax in axes.ravel()[len(codes):]:
        ax.set_visible(False)
    fig.suptitle("Vital signs after UCUM normalisation and plausibility filtering",
                 x=0.01, ha="left", fontweight="bold")
    fig.text(0.01, 0.01, "Source: public HAPI FHIR R4 test server snapshot (arbitrary test data). "
             "Not for clinical use.", fontsize=7, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
