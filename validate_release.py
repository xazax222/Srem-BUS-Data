"""Sprawdza komplet plików publikacji i ograniczenia importera Androida."""
import argparse
import io
import re
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from tools.timetable_importer.validator import (
    ValidationError, _read_json, require, validate_timetable,
)

FILE_LIMITS = {"metadata.json": 1024**2, "timetable.json": 8 * 1024**2, "rozklad.zip": 10 * 1024**2}
GENERATED = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                       r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")


def check_file(path, name):
    require(path.is_file() and not path.is_symlink(), f"Brak zwykłego pliku {name}")
    require(path.stat().st_size <= FILE_LIMITS[name], f"{name}: przekroczono limit rozmiaru Androida")


def read_pair(directory):
    timetable = directory / "timetable.json"
    metadata = directory / "metadata.json"
    check_file(timetable, "timetable.json")
    check_file(metadata, "metadata.json")
    ok, errors = validate_timetable(timetable, metadata_path=metadata)
    require(ok, "; ".join(errors))
    timetable_raw, data = _read_json(timetable, "timetable")
    metadata_raw, meta = _read_json(metadata, "metadata")
    require(GENERATED.fullmatch(meta["generated"]), "generated: użyj YYYY-MM-DDTHH:MM:SS z Z lub ±HH:MM")
    for row in data["stopTimes"]:
        for key in ("sequence", "arrivalMinutes", "departureMinutes"):
            require(row[key] <= 2**31 - 1, f"stopTimes.{key}: przekroczono zakres Int Androida")
    return timetable_raw, metadata_raw, data, meta


def make_zip(timetable, metadata):
    """Stable ZIP layout with just the two root entries accepted by Android."""
    output = io.BytesIO()
    with ZipFile(output, "w", allowZip64=False) as archive:
        for name, content in (("metadata.json", metadata), ("timetable.json", timetable)):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=ZIP_STORED)
    return output.getvalue()


def validate_release(directory, *, allow_empty=False):
    require(directory.is_dir(), "Katalog publikacji nie istnieje")
    entries = [directory / name for name in FILE_LIMITS]
    if allow_empty and all(not path.exists() and not path.is_symlink() for path in entries):
        return False

    for path in entries:
        check_file(path, path.name)
    timetable, metadata, _, _ = read_pair(directory)
    require((directory / "rozklad.zip").read_bytes() == make_zip(timetable, metadata),
            "rozklad.zip różni się od pakietu wygenerowanego z opublikowanej pary JSON")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--allow-empty", action="store_true", help="Dopuszcza stronę bez opublikowanego rozkładu.")
    args = parser.parse_args()
    try:
        populated = validate_release(args.directory, allow_empty=args.allow_empty)
    except (ValidationError, OSError) as exc:
        parser.exit(1, f"Błąd walidacji: {exc}\n")
    print("Publikacja poprawna." if populated else "Strona oczekuje na dane. Brak plików publikacji.")


if __name__ == "__main__":
    main()
