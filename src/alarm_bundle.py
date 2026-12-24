"""SIMULATED ICU heart-rate monitoring -> prioritised alarms -> FHIR R4 Bundle.

Links to the author's thesis on ICU alarm prioritisation with FHIR-compatible
reporting. Everything here is simulated, labelled with the HL7 security label
HTEST ("test health data"), and NOT for clinical use. The alarm rule is an
illustrative teaching rule, not a validated clinical algorithm.

Representation
- Patient       obviously fake test patient
- Observation   heart rate (LOINC 8867-4, UCUM /min) that triggered each alarm
- DetectedIssue one per alarm; DetectedIssue.severity carries the alarm priority
                (high | moderate | low); DetectedIssue.implicated -> Observation
Why DetectedIssue rather than Flag: R4 Flag has no priority element (it needs the
flag-priority extension), whereas DetectedIssue.severity is a core, coded field.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np
from fhir.resources.R4B.bundle import Bundle

from config import SIM_SEED

START = datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)   # fixed => reproducible
MINUTES = 60
BASELINE_BPM, NOISE_BPM = 82.0, 3.0
TACHY_WINDOW, TACHY_PEAK = (25, 35), 150.0        # sustained tachycardia episode
ARTIFACT_MINUTE, ARTIFACT_BPM = 48, 128.0         # single-sample spike (e.g. motion)
MODERATE_WINDOW, MODERATE_BPM = (12, 16), 126.0   # sustained moderate tachycardia

HIGH_BPM, MODERATE_BPM_THRESHOLD = 140, 120       # illustrative thresholds
SUSTAINED_MINUTES = 2                              # consecutive samples to call "sustained"

NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:example:fhir-portfolio:simulated")
HTEST = {"system": "http://terminology.hl7.org/CodeSystem/v3-ActReason", "code": "HTEST",
         "display": "test health data"}
LOINC_HR = {"system": "http://loinc.org", "code": "8867-4", "display": "Heart rate"}
VITAL_CATEGORY = {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category",
                              "code": "vital-signs", "display": "Vital Signs"}]}


@dataclass
class Alarm:
    minute: int
    priority: str          # FHIR DetectedIssue.severity: high | moderate | low
    rule: str
    bpm: float


def simulate_heart_rate(seed: int = SIM_SEED) -> np.ndarray:
    """One heart-rate sample per minute for 60 minutes (seeded)."""
    rng = np.random.default_rng(seed)
    hr = BASELINE_BPM + rng.normal(0, NOISE_BPM, MINUTES)
    lo, hi = MODERATE_WINDOW
    hr[lo:hi] = MODERATE_BPM + rng.normal(0, 1.5, hi - lo)
    lo, hi = TACHY_WINDOW
    ramp = np.concatenate([np.linspace(110, TACHY_PEAK, 3), np.full(hi - lo - 3, TACHY_PEAK)])
    hr[lo:hi] = ramp + rng.normal(0, 2.0, hi - lo)
    hr[ARTIFACT_MINUTE] = ARTIFACT_BPM
    return np.round(hr, 0)


def detect_alarms(hr: np.ndarray) -> list[Alarm]:
    """Illustrative priority rule; one alarm per episode, at its first sample.

    high     : >= 140 /min for >= 2 consecutive minutes
    moderate : >= 120 /min for >= 2 consecutive minutes (not high)
    low      : a single isolated sample >= 120 /min (possible artefact)
    """
    alarms, i = [], 0
    while i < len(hr):
        if hr[i] < MODERATE_BPM_THRESHOLD:
            i += 1
            continue
        j = i
        while j < len(hr) and hr[j] >= MODERATE_BPM_THRESHOLD:
            j += 1
        episode = hr[i:j]
        high_run = longest_run(episode >= HIGH_BPM)
        if high_run >= SUSTAINED_MINUTES:
            first_high = i + int(np.argmax(episode >= HIGH_BPM))
            alarms.append(Alarm(first_high, "high", f">= {HIGH_BPM}/min sustained", hr[first_high]))
        elif len(episode) >= SUSTAINED_MINUTES:
            alarms.append(Alarm(i, "moderate", f">= {MODERATE_BPM_THRESHOLD}/min sustained", hr[i]))
        else:
            alarms.append(Alarm(i, "low", "single sample >= 120/min (possible artefact)", hr[i]))
        i = j
    return alarms


def longest_run(mask: np.ndarray) -> int:
    best = run = 0
    for flag in mask:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


def urn(name: str) -> str:
    return f"urn:uuid:{uuid.uuid5(NAMESPACE, name)}"


def entry(full_url: str, resource: dict) -> dict:
    resource["meta"] = {"security": [HTEST]}
    return {"fullUrl": full_url, "resource": resource,
            "request": {"method": "POST", "url": resource["resourceType"]}}


def patient_resource() -> dict:
    return {"resourceType": "Patient", "active": True,
            "identifier": [{"system": "urn:example:simulated-patients", "value": "SIM-0001"}],
            "name": [{"family": "Simulated", "given": ["Test"], "text": "SIMULATED TEST PATIENT"}],
            "gender": "unknown", "birthDate": "1970-01-01"}


def observation_resource(alarm: Alarm, patient_url: str) -> dict:
    when = (START + timedelta(minutes=alarm.minute)).isoformat()
    return {"resourceType": "Observation", "status": "final", "category": [VITAL_CATEGORY],
            "code": {"coding": [LOINC_HR], "text": "Heart rate"},
            "subject": {"reference": patient_url}, "effectiveDateTime": when,
            "valueQuantity": {"value": float(alarm.bpm), "unit": "/min",
                              "system": "http://unitsofmeasure.org", "code": "/min"}}


def detected_issue_resource(alarm: Alarm, patient_url: str, obs_url: str) -> dict:
    when = (START + timedelta(minutes=alarm.minute)).isoformat()
    return {"resourceType": "DetectedIssue", "status": "final",
            "code": {"coding": [{"system": "urn:example:alarm-type", "code": "HR-HIGH",
                                 "display": "Heart rate above limit"}],
                     "text": "Physiological alarm: heart rate"},
            "severity": alarm.priority, "patient": {"reference": patient_url},
            "identifiedDateTime": when, "implicated": [{"reference": obs_url}],
            "detail": f"SIMULATED alarm, priority={alarm.priority}: {alarm.rule} "
                      f"(HR {alarm.bpm:.0f}/min). Not for clinical use."}


def build_bundle(alarms: list[Alarm]) -> dict:
    """Transaction Bundle: Patient + one Observation and one DetectedIssue per alarm."""
    patient_url = urn("patient")
    entries = [entry(patient_url, patient_resource())]
    for k, alarm in enumerate(alarms):
        obs_url = urn(f"observation-{k}")
        entries.append(entry(obs_url, observation_resource(alarm, patient_url)))
        entries.append(entry(urn(f"issue-{k}"), detected_issue_resource(alarm, patient_url, obs_url)))
    return {"resourceType": "Bundle", "type": "transaction",
            "meta": {"security": [HTEST]}, "timestamp": START.isoformat(), "entry": entries}


def validate_bundle(bundle: dict) -> list[str]:
    """Structural validation (fhir.resources R4B) + every reference resolves in-bundle."""
    Bundle.model_validate(bundle)                   # raises on structural errors
    full_urls = {e["fullUrl"] for e in bundle["entry"]}
    problems = []
    for e in bundle["entry"]:
        for ref in iter_references(e["resource"]):
            if ref not in full_urls:
                problems.append(f"{e['resource']['resourceType']}: unresolved {ref}")
    return problems


def validation_record(bundle: dict) -> dict:
    """What was actually checked on this bundle, and what was not.

    The summary used to carry a literal True for this. It happened to be
    correct, because run_all raises before writing the summary if the bundle
    does not validate, but a constant is not a result: it would keep saying
    valid if the check above it were ever moved or removed. This runs the
    check and reports it, together with the checks this project does not do.
    """
    try:
        Bundle.model_validate(bundle)
        structural, error = True, None
    except Exception as exc:                      # noqa: BLE001 - recorded, not raised
        structural, error = False, f"{type(exc).__name__}: {exc}"[:300]
    problems = []
    if structural:
        problems = validate_bundle(bundle)
    return {
        "method": "fhir.resources R4B model validation, plus every Reference "
                  "resolving to a fullUrl inside the bundle",
        "structurally_valid_r4b": structural,
        "structural_error": error,
        "unresolved_references": len(problems),
        "not_checked": ["official HL7 FHIR Validator",
                        "US Core or any other profile",
                        "terminology bindings against a server"],
    }


def iter_references(node) -> list[str]:
    """All 'reference' strings anywhere inside a resource."""
    refs = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "reference" and isinstance(value, str):
                refs.append(value)
            else:
                refs.extend(iter_references(value))
    elif isinstance(node, list):
        for item in node:
            refs.extend(iter_references(item))
    return refs
