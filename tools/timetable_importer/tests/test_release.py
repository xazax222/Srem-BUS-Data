import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from prepare_release import prepare_release
from test_validator import example_timetable
from tools.timetable_importer.validator import ValidationError
from validate_release import validate_release


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = example_timetable()
        self.timetable = self.root / "timetable.json"
        self.metadata = self.root / "metadata.json"
        self.output = self.root / "release"
        self.meta = {"schemaVersion": 1, "scheduleVersion": "SYN-1",
                     "generated": "2026-01-02T03:04:05Z",
                     "dateRange": {"start": "2026-01-01", "end": "2026-01-31"},
                     "sources": ["https://example.invalid/synthetic"]}

    def write_input(self):
        raw = (json.dumps(self.data, indent=3) + "\n\n").encode()
        self.timetable.write_bytes(raw)
        self.metadata.write_text(json.dumps(self.meta), encoding="utf-8")
        return raw

    def prepare(self, previous=None):
        prepare_release(self.timetable, self.metadata, self.output, previous)

    def test_exact_bytes_counts_dates_and_two_root_entries(self):
        raw = self.write_input()
        self.prepare()
        self.assertTrue(validate_release(self.output))
        self.assertEqual(raw, (self.output / "timetable.json").read_bytes())
        meta = json.loads((self.output / "metadata.json").read_bytes())
        self.assertEqual(meta, {**self.meta, "recordCounts": {k: len(v) for k, v in self.data.items()},
                                "sha256": hashlib.sha256(raw).hexdigest()})
        with ZipFile(self.output / "rozklad.zip") as archive:
            self.assertCountEqual(archive.namelist(), ["metadata.json", "timetable.json"])
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (self.output / name).read_bytes())
        report = json.loads((self.output / "release-report.json").read_bytes())
        self.assertIsNone(report["previous"])
        self.assertEqual(report["collections"]["trips"]["added"], [["SYN_T"]])

    def test_report_lists_add_remove_and_update_without_changing_keys(self):
        self.write_input()
        self.prepare()
        old = self.output
        self.output = self.root / "next"
        self.meta.update(scheduleVersion="SYN-2", generated="2026-01-03T03:04:05+00:00")
        self.data["stops"][0]["name"] = "Updated synthetic stop"
        self.data["stopTimes"].pop()
        self.data["calendarExceptions"].append(
            {"serviceId": "SYN_C", "date": "2026-01-08", "exceptionType": "added"})
        self.write_input()
        self.prepare(old)
        report = json.loads((self.output / "release-report.json").read_bytes())
        self.assertEqual(report["previous"]["scheduleVersion"], "SYN-1")
        self.assertEqual(report["androidDecision"], "ACCEPT")
        self.assertEqual(report["collections"]["stops"]["changed"], [["SYN_A"]])
        self.assertEqual(report["collections"]["stopTimes"]["removed"], [["SYN_T", 3]])
        self.assertEqual(report["collections"]["calendarExceptions"]["added"], [["SYN_C", "2026-01-08"]])
        self.assertEqual(self.data, json.loads((self.output / "timetable.json").read_bytes()))

    def test_report_matches_android_update_decisions(self):
        self.write_input()
        self.prepare()
        old = self.output
        cases = [("IDENTICAL", "2026-01-03T03:04:05Z"),
                 ("OLDER", "2026-01-01T04:04:05+01:00"),
                 ("CONFLICT", "2026-01-02T04:04:05+01:00")]
        for decision, timestamp in cases:
            with self.subTest(decision=decision):
                self.output = self.root / decision
                self.meta["generated"] = timestamp
                self.write_input()
                self.prepare(old)
                report = json.loads((self.output / "release-report.json").read_bytes())
                self.assertEqual(report["androidDecision"], decision)
                self.data["stops"][0]["name"] = "Changed synthetic stop"

    def test_rejects_bad_reference_date_and_android_integer_overflow(self):
        original = copy.deepcopy(self.data)
        cases = [("stopId", "unknown", "unknown stopId"),
                 ("sequence", 2**31, "Int Androida")]
        for field, value, reason in cases:
            with self.subTest(field=field):
                self.data = copy.deepcopy(original)
                self.data["stopTimes"][-1][field] = value
                self.write_input()
                with self.assertRaisesRegex(ValidationError, reason):
                    self.prepare()
                self.assertFalse(self.output.exists())
        self.data = original
        self.meta["dateRange"]["end"] = "2026-01-15"
        self.write_input()
        with self.assertRaisesRegex(ValidationError, "invalid date range"):
            self.prepare()

    def test_rejects_stale_checksum_in_existing_metadata(self):
        self.meta["sha256"] = "0" * 64
        self.meta["recordCounts"] = {k: len(v) for k, v in self.data.items()}
        self.write_input()
        with self.assertRaisesRegex(ValidationError, "checksum mismatch"):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_existing_output_directory_is_preserved(self):
        self.write_input()
        self.output.mkdir()
        with self.assertRaisesRegex(ValidationError, "już istnieje"):
            self.prepare()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_empty_docs_allowed_but_incomplete_or_modified_release_is_rejected(self):
        docs = self.root / "docs"
        docs.mkdir()
        self.assertFalse(validate_release(docs, allow_empty=True))
        (docs / "metadata.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValidationError, "timetable.json"):
            validate_release(docs, allow_empty=True)
        self.write_input()
        self.prepare()
        archive = self.output / "rozklad.zip"
        with ZipFile(archive, "a") as out:
            out.writestr("extra.json", "{}")
        with self.assertRaisesRegex(ValidationError, "różni się"):
            validate_release(self.output)

    def test_rejects_inputs_over_android_size_limit(self):
        self.write_input()
        with self.timetable.open("ab") as stream:
            stream.truncate(8 * 1024**2 + 1)
        with self.assertRaisesRegex(ValidationError, "limit rozmiaru"):
            self.prepare()
