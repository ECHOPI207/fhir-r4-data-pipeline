"""Fetch a dated snapshot of vital-sign Observations (+ their Patients and a
sample of Encounters) from the public HAPI FHIR R4 test server.

The public server holds arbitrary test data that changes constantly, so every
analysis runs on the saved snapshot (data/raw/snapshot/), never live.
Usage (from the project folder):  python src/fetch_snapshot.py
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from config import (ENCOUNTER_DATE_FROM, ENCOUNTER_SAMPLE_PATIENTS, MAX_PAGES_PER_CODE,
                    PAGE_SIZE, SNAPSHOT_DIR, VITAL_SIGNS)
from fhir_client import DEFAULT_BASE_URL, FhirClient

LOINC = "http://loinc.org"


def save(name: str, payload) -> None:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    (SNAPSHOT_DIR / name).write_text(json.dumps(payload), encoding="utf-8")


def fetch_vitals(client: FhirClient) -> dict[str, int]:
    """One raw file per LOINC code: all pages of Observations + included Patients."""
    counts = {}
    for code, label in VITAL_SIGNS.items():
        params = {"code": f"{LOINC}|{code}", "_count": PAGE_SIZE,
                  "_include": "Observation:subject"}
        pages = list(client.iter_pages("Observation", params, max_pages=MAX_PAGES_PER_CODE))
        save(f"observations_{code}.json", pages)
        counts[code] = sum(1 for p in pages for e in p.get("entry", [])
                           if e.get("resource", {}).get("resourceType") == "Observation")
        print(f"{label:28s} LOINC {code:8s} {counts[code]:>5} observations, {len(pages)} pages")
    return counts


def sample_patient_ids() -> list[str]:
    """First N distinct Patient ids referenced by the heart-rate snapshot."""
    pages = json.loads((SNAPSHOT_DIR / "observations_8867-4.json").read_text(encoding="utf-8"))
    ids = []
    for page in pages:
        for entry in page.get("entry", []):
            ref = entry.get("resource", {}).get("subject", {}).get("reference", "")
            if ref.startswith("Patient/"):
                pid = ref.split("/")[1]
                if pid not in ids:
                    ids.append(pid)
    return ids[:ENCOUNTER_SAMPLE_PATIENTS]


def fetch_encounters(client: FhirClient) -> int:
    """Encounters (date >= ENCOUNTER_DATE_FROM) for a sample of patients (subject search)."""
    result = {}
    for pid in sample_patient_ids():
        params = {"subject": f"Patient/{pid}", "date": f"ge{ENCOUNTER_DATE_FROM}",
                  "_count": PAGE_SIZE}
        result[pid] = client.search("Encounter", params, max_pages=1)
    save("encounters_sample.json", result)
    return sum(len(v) for v in result.values())


def main() -> None:
    client = FhirClient(DEFAULT_BASE_URL)
    started = datetime.now(timezone.utc)
    counts = fetch_vitals(client)
    n_enc = fetch_encounters(client)
    manifest = {"server": DEFAULT_BASE_URL, "fetched_at_utc": started.isoformat(timespec="seconds"),
                "page_size": PAGE_SIZE, "max_pages_per_code": MAX_PAGES_PER_CODE,
                "observations_per_loinc": counts, "encounters_sampled": n_enc,
                "encounter_sample_patients": ENCOUNTER_SAMPLE_PATIENTS,
                "requests_made": client.requests_made, "server_warnings": client.warnings}
    save("manifest.json", manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
