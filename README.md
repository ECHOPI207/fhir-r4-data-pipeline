# FHIR R4 Data Pipeline

[![CI](https://github.com/ECHOPI207/fhir-r4-data-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ECHOPI207/fhir-r4-data-pipeline/actions/workflows/ci.yml)

From raw FHIR vitals to a DetectedIssue alarm bundle that parses as R4B — with the invalid 3.4% explained, and with what "valid" does and does not cover written down.

## What it does
Fetches a dated snapshot from a public HAPI FHIR R4 test server (patients + five LOINC vital-sign codes), checks every resource against the fhir.resources R4B model, harmonizes UCUM units, flags physiologically inconsistent blood-pressure panels, and turns a simulated ICU heart-rate stream into prioritized alarms delivered as a FHIR Bundle (Patient / Observation / DetectedIssue) that is POSTed and read back.

## Key results (executed, snapshot 2026-12-02)
- **3,591 resources** from 45 requests; Patients 1,091/1,091 valid; Observations **2,415/2,500 valid (96.6%)** — the 85 invalid are itemized (71 effectiveDateTime, 14 status).
- 2,995 flattened analysis rows; 470 complete BP panels, 18 systolic≤diastolic flagged; °F→°C harmonization applied 11 times.
- Alarm simulation (seed 42): moderate ≥120 sustained, high ≥140 sustained, low single-sample artefact correctly deprioritized.
- Round-trip: bundle POSTed to the test server and read back — **7/7 checks passed**.

## What "valid" means here
Validation is structural: each resource is parsed against its `fhir.resources` R4B model, and every `Reference` in the alarm bundle has to resolve to a `fullUrl` inside the bundle. That is not the same as being conformant. This project does not run the official HL7 FHIR Validator, does not check US Core or any other profile, and does not check terminology bindings against a server. Read the 96.6% as "parses cleanly as R4B", not as "passes HL7 validation".

`reports/pipeline_summary.json` carried `bundle_valid_r4b: true` as a constant rather than a result. It now records what was checked and what the check returned, along with the three things above that it does not check.

The committed `output/simulated_alarm_bundle.json` has a `retrieved_at` key at the top level that was added to the file after the run, by something outside this pipeline. FHIR forbids extra top-level keys, so the file as committed does not validate; remove that key and the bundle validates with no unresolved references. The same stamp is on `reports/roundtrip.json` and `reports/pipeline_summary.json`.

## Not in this repository
An HbA1c cohort analysis (n=300, mean 6.44%, 32.3% ≥ 6.5%, with a C81.10 sandbox artefact) was listed here as a companion result. No code, data or output for it is in this repository, so it cannot be reproduced from here and is not a result of this pipeline.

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
