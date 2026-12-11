"""Spreadsheet-safe CSV export for places, reviews and photos.

Scraped text is untrusted: a business name such as ``=HYPERLINK(...)`` would run as a
formula when the file is opened in Excel, LibreOffice or Google Sheets. Every cell that
starts like a formula is prefixed with ``'`` (OWASP "CSV Injection"), except plain
numbers, so coordinates such as ``-122.6784`` keep their value.
"""

from __future__ import annotations

import csv
import json
import os
import re
from typing import IO, Any, Iterable, List, Mapping, Optional, Sequence, Union

PLACE_COLUMNS = (
    "name", "fid", "search_keyword", "full_address", "street", "municipality", "categories",
    "about", "phone", "phones", "claimed", "owner", "owner_id", "owner_link", "review_count",
    "average_rating", "review_url", "cid", "latitude", "longitude", "featured_image", "time_zone",
    "website", "domain", "opening_hours", "google_knowledge_url", "kgmid", "google_maps_url",
    "place_id", "emails", "medias",
)
REVIEW_COLUMNS = (
    "review_id", "author_name", "origin", "published_at_ms", "rating", "relative_date",
    "author_url", "text", "translated_text", "language", "owner_response", "author_review_count",
    "owner_response_at_ms", "author_is_local_guide", "images",
)
PHOTO_COLUMNS = ("url",)

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")
_PLAIN_NUMBER = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?")

Destination = Union[str, "os.PathLike[str]", IO[str]]


def csv_cell(value: Any) -> str:
    """Convert one value to spreadsheet-safe cell text.

    ``None`` becomes empty, booleans ``true``/``false``, lists of scalars are joined
    with ``"; "`` and other lists or dicts become JSON text.
    """
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (list, tuple)) and all(not isinstance(item, (dict, list, tuple)) for item in value):
        text = "; ".join("" if item is None else str(item) for item in value)
    elif isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        text = str(value)
    if text.startswith(_FORMULA_START) and not _PLAIN_NUMBER.fullmatch(text):
        return f"'{text}"
    return text


def write_csv(rows: Iterable[Mapping[str, Any]], destination: Destination, columns: Sequence[str]) -> int:
    """Write ``rows`` as CSV with the given ``columns`` and return the number of rows written.

    Keys of a row that are not in ``columns`` are left out. A path is written as UTF-8
    with a byte-order mark so Excel detects the encoding; an open text file is written as is.
    Every cell is quoted, so opening the file with another delimiter cannot split a cell.
    """
    if isinstance(destination, (str, os.PathLike)):
        with open(destination, "w", encoding="utf-8-sig", newline="") as handle:
            return _write(rows, handle, columns)
    return _write(rows, destination, columns)


def write_places_csv(
    places: Iterable[Mapping[str, Any]], destination: Destination, columns: Optional[Sequence[str]] = None
) -> int:
    """Write ``search_places(...)["places"]`` as CSV (all 31 place fields by default)."""
    return write_csv(places, destination, columns or PLACE_COLUMNS)


def write_reviews_csv(
    reviews: Iterable[Mapping[str, Any]], destination: Destination, columns: Optional[Sequence[str]] = None
) -> int:
    """Write reviews from ``list_reviews`` or ``iter_reviews`` as CSV (all 15 review fields by default)."""
    return write_csv(reviews, destination, columns or REVIEW_COLUMNS)


def write_photos_csv(
    photos: Iterable[Mapping[str, Any]], destination: Destination, columns: Optional[Sequence[str]] = None
) -> int:
    """Write ``list_photos(...)["photos"]`` as CSV (one ``url`` column by default)."""
    return write_csv(photos, destination, columns or PHOTO_COLUMNS)


def _write(rows: Iterable[Mapping[str, Any]], handle: IO[str], columns: Sequence[str]) -> int:
    writer = csv.writer(handle, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(list(columns))
    count = 0
    for row in rows:
        writer.writerow([csv_cell(row.get(column)) for column in columns])
        count += 1
    return count


__all__: List[str] = [
    "PHOTO_COLUMNS",
    "PLACE_COLUMNS",
    "REVIEW_COLUMNS",
    "csv_cell",
    "write_csv",
    "write_photos_csv",
    "write_places_csv",
    "write_reviews_csv",
]
