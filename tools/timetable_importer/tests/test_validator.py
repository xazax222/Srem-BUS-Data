"""Synthetic tests; no production files or network access."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from tools.timetable_importer.validator import COLLECTIONS, validate_timetable


def example_timetable():
    return {
        'stops': [{'id': 'SYN_A', 'name': 'Synthetic stop A'}, {'id': 'SYN_B', 'name': 'Synthetic stop B'}],
        'routes': [{'id': 'SYN_R', 'number': 'TEST', 'name': 'Synthetic route'}],
        'trips': [{'id': 'SYN_T', 'routeId': 'SYN_R', 'serviceId': 'SYN_C', 'direction': 'outbound', 'variant': 'loop'}],
        'stopTimes': [
            {'tripId': 'SYN_T', 'stopId': stop, 'sequence': i, 'arrivalMinutes': minute, 'departureMinutes': minute, 'boardingAllowed': True, 'alightingAllowed': True}
            for i, (stop, minute) in enumerate([('SYN_A', 1430), ('SYN_B', 1445), ('SYN_A', 1460)], 1)
        ],
        'serviceCalendars': [{'id': 'SYN_C', 'startDate': '2026-01-01', 'endDate': '2026-01-31', 'weekdays': [1, 2, 3, 4, 5]}],
        'calendarExceptions': [{'serviceId': 'SYN_C', 'date': '2026-01-01', 'exceptionType': 'removed'}],
    }


class TestTimetableValidator(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.timetable = Path(temp.name) / 'timetable.json'
        self.metadata = Path(temp.name) / 'metadata.json'
        self.data = example_timetable()

    def write_pair(self, **overrides):
        raw = (json.dumps(self.data, indent=2) + '\n').encode('utf-8')
        self.timetable.write_bytes(raw)
        meta = {'schemaVersion': 1, 'scheduleVersion': 'SYNTHETIC-TEST',
                'generated': '2026-01-01T10:00:00Z',
                'dateRange': {'start': '2026-01-01', 'end': '2026-01-31'},
                'sources': ['https://example.invalid/synthetic-test'],
                'sha256': hashlib.sha256(raw).hexdigest(),
                'recordCounts': {k: len(self.data[k]) for k in COLLECTIONS}}
        meta.update(overrides)
        self.metadata.write_text(json.dumps(meta), encoding='utf-8')
        return meta

    def reject(self, message):
        ok, errors = validate_timetable(self.timetable, metadata_path=self.metadata)
        self.assertFalse(ok, errors)
        self.assertIn(message, ' '.join(errors))

    def test_valid_timetable_and_metadata(self):
        self.write_pair()
        self.assertEqual(validate_timetable(self.timetable, metadata_path=self.metadata), (True, []))

    def test_midnight_and_loop(self):
        self.write_pair()
        self.assertGreater(self.data['stopTimes'][-1]['arrivalMinutes'], 1440)
        self.assertEqual(self.data['stopTimes'][0]['stopId'], self.data['stopTimes'][-1]['stopId'])
        self.assertTrue(validate_timetable(self.timetable, metadata_path=self.metadata)[0])

    def test_missing_metadata_file(self):
        self.write_pair()
        self.metadata.unlink()
        self.reject('Failed to read metadata JSON')

    def test_missing_metadata_argument(self):
        self.write_pair()
        ok, errors = validate_timetable(self.timetable)
        self.assertFalse(ok)
        self.assertIn('path is required', ' '.join(errors))

    def test_missing_timetable_file(self):
        self.write_pair()
        self.timetable.unlink()
        self.reject('Failed to read timetable JSON')

    def test_embedded_metadata_rejected(self):
        self.data['metadata'] = {}
        self.write_pair()
        self.reject("Unexpected property 'metadata'")

    def test_invalid_missing_schema_in_metadata(self):
        meta = self.write_pair()
        del meta['schemaVersion']
        self.metadata.write_text(json.dumps(meta), encoding='utf-8')
        self.reject("Missing required property 'schemaVersion'")

    def test_invalid_missing_trip_routeId(self):
        del self.data['trips'][0]['routeId']
        self.write_pair()
        self.reject("Missing required property 'routeId'")

    def test_checksum_detects_changed_bytes(self):
        self.write_pair()
        self.timetable.write_bytes(self.timetable.read_bytes() + b' ')
        self.reject('checksum mismatch')

    def test_counts(self):
        counts = {k: len(self.data[k]) for k in COLLECTIONS}
        counts['trips'] += 1
        self.write_pair(recordCounts=counts)
        self.reject('count mismatch')

    def test_duplicate_ids(self):
        self.data['stops'].append(copy.deepcopy(self.data['stops'][0]))
        self.write_pair()
        self.reject('duplicate id')

    def test_duplicate_exception(self):
        self.data['calendarExceptions'].append(copy.deepcopy(self.data['calendarExceptions'][0]))
        self.write_pair()
        self.reject('duplicate service/date')

    def test_trip_with_one_stop_time(self):
        self.data['trips'].append(dict(self.data['trips'][0], id='SYN_T2'))
        self.data['stopTimes'].append(dict(self.data['stopTimes'][0], tripId='SYN_T2'))
        self.write_pair()
        self.reject('fewer than two stop times')

    def test_empty_dataset_rejected(self):
        self.data = {k: [] for k in COLLECTIONS}
        self.write_pair()
        self.reject('too few items')

    def test_malformed_json(self):
        self.write_pair()
        self.timetable.write_bytes(b'{ invalid')
        self.reject('Failed to read timetable JSON')

    def test_duplicate_json_key(self):
        self.write_pair()
        self.timetable.write_bytes(b'{"stops":[],"stops":[]}')
        self.reject('Duplicate JSON key')

    def test_exception_only_service(self):
        self.data['serviceCalendars'][0]['weekdays'] = []
        self.data['calendarExceptions'][0]['exceptionType'] = 'added'
        self.write_pair()
        self.assertTrue(validate_timetable(self.timetable, metadata_path=self.metadata)[0])


# Independent named regression cases. Each mutation is written with a correct
# hash and counts so it reaches the intended validation rule.
DATA_CASES = {
    'boolean_is_not_integer': ('stopTimes', 0, 'sequence', True, 'expected integer'),
    'integer_is_not_boolean': ('stopTimes', 0, 'boardingAllowed', 1, 'expected boolean'),
    'unknown_route': ('trips', 0, 'routeId', 'MISSING', 'unknown routeId'),
    'unknown_service': ('trips', 0, 'serviceId', 'MISSING', 'unknown serviceId'),
    'unknown_stop': ('stopTimes', 0, 'stopId', 'MISSING', 'unknown stopId'),
    'unknown_trip': ('stopTimes', 0, 'tripId', 'MISSING', 'unknown tripId'),
    'duplicate_sequence': ('stopTimes', 1, 'sequence', 1, 'duplicate sequence'),
    'departure_before_arrival': ('stopTimes', 1, 'departureMinutes', 1444, 'departure before arrival'),
    'times_go_backwards': ('stopTimes', 1, 'arrivalMinutes', 1420, 'times go backwards'),
    'negative_time': ('stopTimes', 0, 'arrivalMinutes', -1, 'below minimum'),
    'calendar_outside_range': ('serviceCalendars', 0, 'endDate', '2026-02-01', 'invalid date range'),
    'invalid_weekday': ('serviceCalendars', 0, 'weekdays', [0], 'below minimum'),
    'exception_outside_range': ('calendarExceptions', 0, 'date', '2026-02-01', 'outside schedule range'),
    'no_service_days': ('serviceCalendars', 0, 'weekdays', [], 'no weekdays or added dates'),
}
META_CASES = {
    'unsupported_version': ('schemaVersion', 2, 'schemaVersion'),
    'bad_checksum_format': ('sha256', 'abcdef', 'invalid format'),
    'invalid_date': ('dateRange', {'start': '2026-02-30', 'end': '2026-03-01'}, 'invalid date'),
    'reversed_date_range': ('dateRange', {'start': '2026-01-31', 'end': '2026-01-01'}, 'start after end'),
    'missing_timezone': ('generated', '2026-01-01T10:00:00', 'invalid timestamp with timezone'),
}


def data_test(case):
    def run(self):
        collection, index, field, value, error = case
        self.data[collection][index][field] = value
        self.write_pair()
        self.reject(error)
    return run


def meta_test(case):
    def run(self):
        field, value, error = case
        self.write_pair(**{field: value})
        self.reject(error)
    return run


for name, case in DATA_CASES.items():
    setattr(TestTimetableValidator, 'test_' + name, data_test(case))
for name, case in META_CASES.items():
    setattr(TestTimetableValidator, 'test_' + name, meta_test(case))

if __name__ == '__main__':
    unittest.main()
