"""Command line: ``mapexporter search|reviews|photos`` (also ``python -m mapexporter``)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ._version import __version__
from .client import DEFAULT_BASE_URL, DEFAULT_TIMEOUT, MapExporterClient, MapExporterError
from .export import write_photos_csv, write_places_csv, write_reviews_csv

Writer = Callable[..., int]


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mapexporter",
        description="Google Maps places, reviews and photos from the MapExporter API. "
        "Reads the API key from MAPEXPORTER_API_KEY (create one at https://mapexporter.app/dashboard/api/).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds per request (default: %(default)s)")
    out_help = "write to this file: .csv as spreadsheet-safe CSV, anything else as JSON (default: JSON on stdout)"
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search", help="search places, e.g. 'coffee in Seattle'")
    search.add_argument("q")
    search.add_argument("--page", type=int, default=1, help="result pages to collect, 1-10 (about 20 places each)")
    search.add_argument("--hl", default="en", help="language (default: en)")
    search.add_argument("--ll", help="map viewport @lat,lng,zoom")
    search.add_argument("--extra", action="store_true", help="visit websites to add emails and social profiles")
    search.add_argument("--out", help=out_help)

    reviews = commands.add_parser("reviews", help="reviews of a place by fid (0x...:0x...)")
    reviews.add_argument("fid")
    reviews.add_argument("--sort-by", type=int, choices=(1, 2, 3, 4), default=1,
                         help="1 relevant, 2 newest, 3 highest, 4 lowest (default: 1)")
    reviews.add_argument("--hl", default="en", help="language (default: en)")
    reviews.add_argument("--cursor", help="next_cursor printed by a previous run")
    reviews.add_argument("--pages", type=_positive_int, default=1,
                         help="pages to fetch, one request each, up to 60 reviews per page (default: 1)")
    reviews.add_argument("--out", help=out_help)

    photos = commands.add_parser("photos", help="public photo URLs of a place by fid")
    photos.add_argument("fid")
    photos.add_argument("--max-results", type=_positive_int, default=200, help="upper limit (default: 200)")
    photos.add_argument("--out", help=out_help)
    return parser


def _emit(result: Mapping[str, Any], rows_key: str, out: Optional[str], write_rows: Writer) -> None:
    rows: List[Dict[str, Any]] = result[rows_key]
    if out is None:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return
    if out.lower().endswith(".csv"):
        write_rows(rows, out)
        # The CSV holds only the rows; the rest (next_cursor, partial, warnings, ...) goes to stderr.
        meta = {key: value for key, value in result.items() if key != rows_key}
        print(json.dumps(meta, ensure_ascii=False), file=sys.stderr)
    else:
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
    print(f"Wrote {len(rows)} {rows_key} to {out}", file=sys.stderr)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        client = MapExporterClient(base_url=args.base_url, timeout=args.timeout)
        if args.command == "search":
            result = client.search_places(args.q, page=args.page, hl=args.hl, ll=args.ll, extra=args.extra)
            _emit(result, "places", args.out, write_places_csv)
        elif args.command == "reviews":
            collected: List[Dict[str, Any]] = []
            next_cursor = None
            for page in client.iter_review_pages(
                args.fid, sort_by=args.sort_by, hl=args.hl, cursor=args.cursor, max_pages=args.pages
            ):
                collected.extend(page["reviews"])
                next_cursor = page["next_cursor"]
            _emit({"reviews": collected, "next_cursor": next_cursor}, "reviews", args.out, write_reviews_csv)
        else:
            result = client.list_photos(args.fid, max_results=args.max_results)
            _emit(result, "photos", args.out, write_photos_csv)
    except MapExporterError as exc:
        print(f"mapexporter: {exc}", file=sys.stderr)
        return 1
    return 0
