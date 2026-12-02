"""Paths, LOINC codes, UCUM rules and plausibility limits for Project 4."""

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
SNAPSHOT_DIR = PROJECT_DIR / "data" / "raw" / "snapshot"
PROCESSED_DIR = PROJECT_DIR / "data" / "processed"
REPORTS_DIR = PROJECT_DIR / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
OUTPUT_DIR = PROJECT_DIR / "output"

# Snapshot size (politeness toward a shared public test server)
PAGE_SIZE = 100
MAX_PAGES_PER_CODE = 5            # <= 500 Observations per LOINC code
ENCOUNTER_SAMPLE_PATIENTS = 20
ENCOUNTER_DATE_FROM = "2000-01-01"

# Vital signs searched (LOINC). The BP panel's components are flattened.
VITAL_SIGNS = {
    "8867-4": "Heart rate",
    "9279-1": "Respiratory rate",
    "8310-5": "Body temperature",
    "85354-9": "Blood pressure panel",
    "59408-5": "SpO2 (pulse oximetry)",
}
BP_COMPONENTS = {"8480-6": "Systolic BP", "8462-4": "Diastolic BP"}

# Target UCUM unit per measure, and accepted source spellings per UCUM unit.
TARGET_UNITS = {"8867-4": "/min", "9279-1": "/min", "8310-5": "Cel",
                "8480-6": "mm[Hg]", "8462-4": "mm[Hg]", "59408-5": "%"}
UNIT_ALIASES = {
    "/min": ["/min", "beats/min", "{beats}/min", "bpm", "beats/minute", "{breaths}/min", "resp/min",
             "breaths/min", "breaths/minute", "1/min", "per min"],
    "Cel": ["Cel", "C", "°C", "degC", "cel"],
    "[degF]": ["[degF]", "F", "°F", "degF"],
    "mm[Hg]": ["mm[Hg]", "mmHg", "mm Hg", "mm[hg]"],
    "%": ["%", "percent"],
}

# Physiological plausibility limits (target units), deliberately wide:
# values outside are almost certainly entry/unit errors, not clinical findings.
PLAUSIBLE = {"8867-4": (20, 300), "9279-1": (4, 80), "8310-5": (25, 45),
             "8480-6": (50, 300), "8462-4": (20, 200), "59408-5": (50, 100)}

SIM_SEED = 42
