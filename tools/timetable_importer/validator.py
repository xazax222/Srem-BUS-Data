"""Validate the two-file Śrem BUS v1 data contract, using only the stdlib."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
COLLECTIONS = ('stops', 'routes', 'trips', 'stopTimes', 'serviceCalendars', 'calendarExceptions')


class ValidationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def _bad_constant(value):
    raise ValidationError(f'Invalid JSON constant: {value}')


def _read_json(path, label):
    try:
        raw = Path(path).read_bytes()
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object,
                         parse_constant=_bad_constant)
        return raw, obj
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError) as exc:
        raise ValidationError(f'Failed to read {label} JSON: {exc}') from exc


def _validate_structure(data, schema, path='$'):
    # Deliberately limited to keywords in our two checked-in schemas.
    types = {'object': lambda x: type(x) is dict,
             'array': lambda x: type(x) is list,
             'integer': lambda x: type(x) is int,
             'number': lambda x: type(x) in (float, int),
             'string': lambda x: type(x) is str,
             'boolean': lambda x: type(x) is bool}
    supported = {'$schema', 'title', 'description', 'type', 'properties', 'required',
                 'additionalProperties', 'items', 'minItems', 'minLength', 'minimum',
                 'maximum', 'enum', 'const', 'pattern', 'uniqueItems'}
    require(not (set(schema) - supported), f'{path}: unsupported schema keyword')
    kind = schema.get('type')
    require(kind in types, f'{path}: unsupported schema type {kind}')
    require(types[kind](data), f'{path}: expected {kind}')
    if 'const' in schema:
        require(data == schema['const'], f'{path}: expected {schema["const"]!r}')
    if 'enum' in schema:
        require(data in schema['enum'], f'{path}: invalid value {data!r}')
    if kind == 'object':
        props = schema.get('properties', {})
        for key in schema.get('required', []):
            require(key in data, f"{path}: Missing required property '{key}'")
        for key, value in data.items():
            if key in props:
                _validate_structure(value, props[key], f'{path}.{key}')
            else:
                require(schema.get('additionalProperties', True),
                        f"{path}: Unexpected property '{key}'")
    elif kind == 'array':
        require(len(data) >= schema.get('minItems', 0), f'{path}: too few items')
        if schema.get('uniqueItems'):
            keys = [json.dumps(x, sort_keys=True) for x in data]
            require(len(set(keys)) == len(keys), f'{path}: duplicate items')
        for i, value in enumerate(data):
            _validate_structure(value, schema['items'], f'{path}[{i}]')
    elif kind == 'string':
        require(len(data) >= schema.get('minLength', 0), f'{path}: string too short')
        if schema.get('minLength', 0):
            require(bool(data.strip()), f'{path}: blank string')
        if 'pattern' in schema:
            require(re.fullmatch(schema['pattern'], data) is not None, f'{path}: invalid format')
    elif kind in ('integer', 'number'):
        if 'minimum' in schema:
            require(data >= schema['minimum'], f'{path}: below minimum')
        if 'maximum' in schema:
            require(data <= schema['maximum'], f'{path}: above maximum')


def _day(value, field):
    try:
        require(re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) is not None, f'{field}: invalid date')
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f'{field}: invalid date {value!r}') from exc


def _index(rows, label):
    result = {}
    for row in rows:
        key = row['id']
        require(key not in result, f'{label}: duplicate id {key!r}')
        result[key] = row
    return result


def _validate_semantics(data, meta, raw):
    require(hashlib.sha256(raw).hexdigest() == meta['sha256'], 'metadata.sha256: checksum mismatch')
    for key in COLLECTIONS:
        require(meta['recordCounts'][key] == len(data[key]), f'metadata.recordCounts.{key}: count mismatch')
    first = _day(meta['dateRange']['start'], 'metadata.dateRange.start')
    last = _day(meta['dateRange']['end'], 'metadata.dateRange.end')
    require(first <= last, 'metadata.dateRange: start after end')
    try:
        generated = datetime.fromisoformat(meta['generated'].replace('Z', '+00:00'))
        require(generated.utcoffset() is not None, 'metadata.generated: timezone required')
    except ValueError as exc:
        raise ValidationError('metadata.generated: invalid timestamp with timezone') from exc
    stops = _index(data['stops'], 'stops')
    routes = _index(data['routes'], 'routes')
    trips = _index(data['trips'], 'trips')
    calendars = _index(data['serviceCalendars'], 'serviceCalendars')
    for key, cal in calendars.items():
        start = _day(cal['startDate'], f'calendar {key}.startDate')
        end = _day(cal['endDate'], f'calendar {key}.endDate')
        require(first <= start <= end <= last, f'calendar {key}: invalid date range')
    exceptions = set()
    added = set()
    for item in data['calendarExceptions']:
        sid, day = item['serviceId'], _day(item['date'], 'calendarExceptions.date')
        require(sid in calendars, f'calendarExceptions: unknown serviceId {sid!r}')
        require(first <= day <= last, 'calendarExceptions: date outside schedule range')
        require((sid, day) not in exceptions, 'calendarExceptions: duplicate service/date')
        exceptions.add((sid, day))
        if item['exceptionType'] == 'added':
            added.add(sid)
    for key, cal in calendars.items():
        require(cal['weekdays'] or key in added, f'calendar {key}: no weekdays or added dates')
    for key, trip in trips.items():
        require(trip['routeId'] in routes, f'trip {key}: unknown routeId')
        require(trip['serviceId'] in calendars, f'trip {key}: unknown serviceId')
    grouped = defaultdict(list)
    seen = set()
    for row in data['stopTimes']:
        tid = row['tripId']
        require(tid in trips, f'stopTimes: unknown tripId {tid!r}')
        require(row['stopId'] in stops, f'stopTimes: unknown stopId {row["stopId"]!r}')
        pair = (tid, row['sequence'])
        require(pair not in seen, f'trip {tid}: duplicate sequence')
        seen.add(pair)
        require(row['arrivalMinutes'] <= row['departureMinutes'], f'trip {tid}: departure before arrival')
        grouped[tid].append(row)
    for tid in trips:
        rows = sorted(grouped[tid], key=lambda row: row['sequence'])
        require(len(rows) >= 2, f'trip {tid}: fewer than two stop times')
        for prev, current in zip(rows, rows[1:]):
            require(prev['departureMinutes'] <= current['arrivalMinutes'], f'trip {tid}: times go backwards')


def validate_timetable(timetable_path, *, metadata_path=None):
    """Return (ok, errors). Both independent JSON files are required."""
    try:
        raw, data = _read_json(timetable_path, 'timetable')
        _, meta = _read_json(metadata_path, 'metadata') if metadata_path is not None else (None, None)
        require(metadata_path is not None, 'Failed to read metadata JSON: path is required')
        _, timetable_schema = _read_json(HERE / 'timetable_schema.json', 'timetable schema')
        _, metadata_schema = _read_json(HERE / 'metadata_schema.json', 'metadata schema')
        _validate_structure(data, timetable_schema, 'timetable')
        _validate_structure(meta, metadata_schema, 'metadata')
        _validate_semantics(data, meta, raw)
        return True, []
    except (ValidationError, RecursionError) as exc:
        return False, [str(exc)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('timetable')
    parser.add_argument('--metadata', required=True)
    args = parser.parse_args()
    ok, errors = validate_timetable(args.timetable, metadata_path=args.metadata)
    if ok:
        print('Validation succeeded.')
    else:
        for error in errors:
            print(f'Validation failed: {error}')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
