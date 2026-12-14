"""Przygotowuje wydanie rozkładu lokalnie, w nowym katalogu poza repozytorium."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import tempfile

from tools.timetable_importer.validator import (
    COLLECTIONS, ValidationError, _read_json, require, validate_timetable,
)
from validate_release import check_file, make_zip, read_pair, validate_release

ROOT = Path(__file__).resolve().parent
RECORD_KEY = {
    "stops": ("id",), "routes": ("id",), "trips": ("id",),
    "stopTimes": ("tripId", "sequence"), "serviceCalendars": ("id",),
    "calendarExceptions": ("serviceId", "date"),
}


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def record_diff(before, after, fields):
    def index(rows):
        return {tuple(row[field] for field in fields): row for row in rows}

    old, new = index(before), index(after)
    return {
        "keyFields": fields,
        "before": len(old),
        "after": len(new),
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
        "changed": sorted(key for key in old.keys() & new.keys() if old[key] != new[key]),
    }


def diff_report(data, meta, previous):
    _, _, old_data, old_meta = read_pair(previous) if previous is not None else (None, None, {}, None)
    fields = ("scheduleVersion", "generated", "dateRange", "sources", "sha256", "recordCounts")
    report = {
        "previous": {key: old_meta[key] for key in fields} if old_meta is not None else None,
        "candidate": {key: meta[key] for key in fields},
        "collections": {key: record_diff(old_data.get(key, ()), data[key], RECORD_KEY[key]) for key in COLLECTIONS},
        "androidDecision": "ACCEPT",
    }
    if old_meta is not None:
        if old_meta["sha256"] == meta["sha256"] and old_meta["dateRange"] == meta["dateRange"]:
            report["androidDecision"] = "IDENTICAL"
        else:
            old_time, new_time = (datetime.fromisoformat(item["generated"]) for item in (old_meta, meta))
            if new_time <= old_time:
                report["androidDecision"] = "OLDER" if new_time < old_time else "CONFLICT"
    return report


def prepare_release(timetable, metadata, output, previous=None):
    output = output.resolve()
    require(not output.is_relative_to(ROOT), "Katalog wyjściowy musi być poza tym repozytorium")
    require(output.parent.is_dir(), "Katalog nadrzędny wyjścia musi istnieć")
    require(not output.exists(), "Katalog wyjściowy już istnieje")
    timetable, metadata = timetable.resolve(), metadata.resolve()
    check_file(timetable, "timetable.json")
    check_file(metadata, "metadata.json")
    timetable_raw, data = _read_json(timetable, "timetable")
    _, meta = _read_json(metadata, "metadata")
    require(type(meta) is dict, "Metadane muszą być obiektem JSON")
    if "sha256" in meta or "recordCounts" in meta:
        ok, errors = validate_timetable(timetable, metadata_path=metadata)
        require(ok, "; ".join(errors))
    require(type(data) is dict and all(type(data.get(key)) is list for key in COLLECTIONS),
            "Rozkład musi zawierać sześć tablic formatu v1")
    meta["sha256"] = hashlib.sha256(timetable_raw).hexdigest()
    meta["recordCounts"] = {key: len(data[key]) for key in COLLECTIONS}
    metadata_raw = json_bytes(meta)

    with tempfile.TemporaryDirectory(prefix=".prepare-release-", dir=output.parent) as temp:
        staging = Path(temp) / "release"
        staging.mkdir(mode=0o700)
        (staging / "timetable.json").write_bytes(timetable_raw)
        (staging / "metadata.json").write_bytes(metadata_raw)
        (staging / "rozklad.zip").write_bytes(make_zip(timetable_raw, metadata_raw))
        validate_release(staging)
        (staging / "release-report.json").write_bytes(json_bytes(diff_report(data, meta, previous)))
        staging.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timetable", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True, help="Oryginalne metadane lub szablon formatu v1.")
    parser.add_argument("--output", type=Path, required=True, help="Nowy katalog poza repozytorium.")
    parser.add_argument("--previous", type=Path, help="Katalog poprzedniego wydania z oboma plikami JSON.")
    args = parser.parse_args()
    try:
        prepare_release(args.timetable, args.metadata, args.output, args.previous)
    except (OSError, ValueError, RecursionError) as exc:
        parser.exit(1, f"Błąd przygotowania: {exc}\n")
    print(f"Przygotowano lokalną paczkę do zatwierdzenia: {args.output}")


if __name__ == "__main__":
    main()
