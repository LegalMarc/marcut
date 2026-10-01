"""The shipped privacy manifest must declare every required-reason API the app uses,
and the assets/ copy must stay identical to the Swift resource that is the source of truth."""

import plistlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/swift/MarcutApp/Sources/MarcutApp/Resources/PrivacyInfo.xcprivacy"
COPY = ROOT / "assets/PrivacyInfo.xcprivacy"


def _declared():
    data = plistlib.loads(SOURCE.read_bytes())
    return data, {
        item["NSPrivacyAccessedAPIType"]: set(item["NSPrivacyAccessedAPITypeReasons"])
        for item in data["NSPrivacyAccessedAPITypes"]
    }


def test_assets_copy_is_byte_identical():
    assert COPY.read_bytes() == SOURCE.read_bytes()


def test_no_tracking_no_collected_data():
    data, _ = _declared()
    assert data["NSPrivacyTracking"] is False
    assert data["NSPrivacyCollectedDataTypes"] == []


def test_required_reason_apis_declared():
    _, declared = _declared()
    assert declared["NSPrivacyAccessedAPICategoryUserDefaults"] == {"CA92.1"}
    assert {"C617.1", "3B52.1"} <= declared["NSPrivacyAccessedAPICategoryFileTimestamp"]
    assert "E174.1" in declared["NSPrivacyAccessedAPICategoryDiskSpace"]
    assert "35F9.1" in declared["NSPrivacyAccessedAPICategorySystemBootTime"]
