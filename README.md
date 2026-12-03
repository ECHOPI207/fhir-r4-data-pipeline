# FHIR R4 Data Pipeline

[![CI](https://github.com/ECHOPI207/fhir-r4-data-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ECHOPI207/fhir-r4-data-pipeline/actions/workflows/ci.yml)

From raw FHIR vitals to a validated DetectedIssue alarm bundle — with the invalid 3.4% explained, not hidden.

## What it does
Fetches a dated snapshot from a public HAPI FHIR R4 test server (patients + five LOINC vital-sign codes), validates every resource, harmonizes UCUM units, flags physiologically inconsistent blood-pressure panels, and turns a simulated ICU heart-rate stream into prioritized alarms delivered as a FHIR Bundle (Patient / Observation / DetectedIssue) that is POSTed and read back.

## Key results (executed, snapshot 2026-12-02)
- **3,591 resources** from 45 requests; Patients 1,091/1,091 valid; Observations **2,415/2,500 valid (96.6%)** — the 85 invalid are itemized (71 effectiveDateTime, 14 status).
- 2,995 flattened analysis rows; 470 complete BP panels, 18 systolic≤diastolic flagged; °F→°C harmonization applied 11 times.
- Alarm simulation (seed 42): moderate ≥120 sustained, high ≥140 sustained, low single-sample artefact correctly deprioritized.
- Round-trip: bundle POSTed to the test server and read back — **7/7 checks passed**.
- Companion HbA1c cohort analysis (n=300): mean 6.44%, **32.3% ≥ 6.5%**; a single-code sandbox artifact (C81.10) is flagged as such, never reported as epidemiology.

## Reproduce
```bash
pip install -r requirements.txt
python src/run_all.py     # fetch snapshot -> validate -> flatten -> alarms -> round-trip
pytest tests/             # pipeline tests
```

## Layout
- `src/fhir_client.py`, `src/fetch_snapshot.py` — snapshot acquisition with manifest
- `src/flatten.py`, `src/vitals.py` — validation, UCUM harmonization, BP consistency
- `src/alarm_bundle.py`, `src/roundtrip.py` — DetectedIssue bundle + POST/read-back
- `data/raw/snapshot/` — the exact dated snapshot behind every number

---

**Author:** Mohamed Mostafa Mohamed — Health & Biomedical Informatics
**Portfolio:** https://echopi207.github.io/biomedical-informatics-portfolio/
