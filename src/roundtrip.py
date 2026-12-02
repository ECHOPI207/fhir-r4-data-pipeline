"""Round-trip interoperability test against the PUBLIC HAPI FHIR R4 test server.

POSTs output/simulated_alarm_bundle.json (fake, HTEST-labelled data only) as a
transaction, reads every created resource back, and checks that content and the
rewritten references survived. Writes reports/roundtrip.json.
Run only deliberately:  python src/roundtrip.py
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from config import OUTPUT_DIR, REPORTS_DIR
from fhir_client import DEFAULT_BASE_URL, FhirClient


def relative_ref(location: str) -> str:
    """'Patient/123/_history/1' (or absolute URL) -> 'Patient/123'."""
    parts = location.split("/_history")[0].rstrip("/").split("/")
    return "/".join(parts[-2:])


def main() -> None:
    bundle = json.loads((OUTPUT_DIR / "simulated_alarm_bundle.json").read_text())
    client = FhirClient(DEFAULT_BASE_URL)
    response = client.transaction(bundle)

    created = {}                       # urn:uuid -> server reference
    for sent, got in zip(bundle["entry"], response.get("entry", [])):
        created[sent["fullUrl"]] = relative_ref(got["response"]["location"])

    checks = []
    for sent in bundle["entry"]:
        original, ref = sent["resource"], created[sent["fullUrl"]]
        back = client.read(ref)
        check = {"reference": ref, "type_matches": back["resourceType"] == original["resourceType"],
                 "htest_label_kept": any(s.get("code") == "HTEST"
                                         for s in back.get("meta", {}).get("security", []))}
        if original["resourceType"] == "Observation":
            check["value_matches"] = back["valueQuantity"]["value"] == original["valueQuantity"]["value"]
            check["subject_resolves_to_created_patient"] = (
                back["subject"]["reference"] == created[original["subject"]["reference"]])
        if original["resourceType"] == "DetectedIssue":
            check["severity_matches"] = back["severity"] == original["severity"]
            check["implicated_resolves_to_created_observation"] = (
                back["implicated"][0]["reference"] == created[original["implicated"][0]["reference"]])
        checks.append(check)

    passed = all(v for c in checks for k, v in c.items() if k != "reference")
    report = {"server": DEFAULT_BASE_URL, "posted_at_utc": datetime.now(timezone.utc)
              .isoformat(timespec="seconds"), "resources_created": len(created),
              "all_checks_passed": passed, "requests_made": client.requests_made, "checks": checks}
    (REPORTS_DIR / "roundtrip.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
