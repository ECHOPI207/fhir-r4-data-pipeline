"""Parse snapshot Bundles into tidy pandas tables and validate each resource.

Tables
- observations: one row per measured value (BP panels exploded into components)
- patients:     one row per Patient (no names or identifiers kept: minimisation)
- validation:   one row per resource with structural validity (fhir.resources R4B)

Missing or malformed fields are never dropped silently: each row carries a
`parse_issue` explaining why a value could not be extracted.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from fhir.resources.R4B.observation import Observation
from fhir.resources.R4B.patient import Patient
from pydantic import ValidationError

from config import BP_COMPONENTS, SNAPSHOT_DIR, VITAL_SIGNS

LOINC = "http://loinc.org"
MODELS = {"Observation": Observation, "Patient": Patient}
MAX_ERROR_CHARS = 120


def load_snapshot_resources(snapshot_dir: Path = SNAPSHOT_DIR) -> list[dict]:
    """All resources from every observations_*.json page, de-duplicated by type/id."""
    seen, resources = set(), []
    for path in sorted(snapshot_dir.glob("observations_*.json")):
        for page in json.loads(path.read_text(encoding="utf-8")):
            for entry in page.get("entry", []):
                res = entry.get("resource")
                if not res:
                    continue
                key = (res.get("resourceType"), res.get("id"))
                if key not in seen:
                    seen.add(key)
                    resources.append(res)
    return resources


def loinc_codes(codeable: dict | None) -> list[str]:
    """LOINC codes in a CodeableConcept (other systems ignored)."""
    return [c.get("code") for c in (codeable or {}).get("coding", [])
            if c.get("system") == LOINC and c.get("code")]


def effective_time(obs: dict) -> str | None:
    """effectiveDateTime, effectiveInstant or effectivePeriod.start."""
    return (obs.get("effectiveDateTime") or obs.get("effectiveInstant")
            or (obs.get("effectivePeriod") or {}).get("start"))


def quantity_row(qty: dict | None) -> dict:
    """value / unit / UCUM-ness of a valueQuantity, with the reason if unusable."""
    if not qty:
        return {"value": None, "unit_raw": None, "unit_is_ucum": None,
                "parse_issue": "no valueQuantity"}
    value = qty.get("value")
    unit = qty.get("code") or qty.get("unit")
    issue = None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        issue, value = "value not numeric", None
    elif unit is None:
        issue = "no unit"
    return {"value": value, "unit_raw": unit,
            "unit_is_ucum": qty.get("system") == "http://unitsofmeasure.org",
            "parse_issue": issue}


def subject_id(obs: dict) -> str | None:
    ref = (obs.get("subject") or {}).get("reference", "")
    return ref.split("/", 1)[1] if ref.startswith("Patient/") else None


def observation_rows(obs: dict) -> list[dict]:
    """One row per value: plain vital, or each BP component of a panel."""
    base = {"observation_id": obs.get("id"), "patient_id": subject_id(obs),
            "status": obs.get("status"), "effective": effective_time(obs)}
    codes = loinc_codes(obs.get("code"))
    if "85354-9" in codes:
        rows = []
        for comp in obs.get("component", []):
            comp_codes = [c for c in loinc_codes(comp.get("code")) if c in BP_COMPONENTS]
            if comp_codes:
                rows.append({**base, "panel_code": "85354-9", "loinc_code": comp_codes[0],
                             **quantity_row(comp.get("valueQuantity"))})
        if not rows:
            rows.append({**base, "panel_code": "85354-9", "loinc_code": None,
                         "value": None, "unit_raw": None, "unit_is_ucum": None,
                         "parse_issue": "BP panel without systolic/diastolic components"})
        return rows
    # Prefer the searched vital-sign code when several LOINC codings are present
    # (e.g. SpO2 observations coded with both 59408-5 and 2708-6).
    preferred = [c for c in codes if c in VITAL_SIGNS]
    code = preferred[0] if preferred else (codes[0] if codes else None)
    return [{**base, "panel_code": None, "loinc_code": code,
             **quantity_row(obs.get("valueQuantity"))}]


def validate(resource: dict) -> dict:
    """Structural validation with the fhir.resources R4B model for the type."""
    rtype = resource.get("resourceType")
    model = MODELS.get(rtype)
    row = {"resource_type": rtype, "id": resource.get("id"), "valid": None, "error": None}
    if model is None:
        return row
    try:
        model.model_validate(resource)
        row["valid"] = True
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(p) for p in first.get("loc", ()))
        row.update(valid=False, error_count=exc.error_count(),
                   error=f"{loc}: {first.get('msg', '')}"[:MAX_ERROR_CHARS])
    return row


def patient_row(pat: dict) -> dict:
    """Minimal demographics only; names/identifiers/addresses are not kept."""
    return {"patient_id": pat.get("id"), "gender": pat.get("gender"),
            "birth_date": pat.get("birthDate"),
            "deceased": bool(pat.get("deceasedBoolean") or pat.get("deceasedDateTime"))}


def flatten(resources: list[dict]) -> dict[str, pd.DataFrame]:
    """Build the three tidy tables from a list of resources."""
    obs_rows, pat_rows, val_rows = [], [], []
    for res in resources:
        rtype = res.get("resourceType")
        if rtype == "Observation":
            obs_rows.extend(observation_rows(res))
        elif rtype == "Patient":
            pat_rows.append(patient_row(res))
        val_rows.append(validate(res))
    return {"observations": pd.DataFrame(obs_rows), "patients": pd.DataFrame(pat_rows),
            "validation": pd.DataFrame(val_rows)}
