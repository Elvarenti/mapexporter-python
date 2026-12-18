# MapExporter Python SDK — Google Maps Scraper API

[![PyPI](https://img.shields.io/pypi/v/mapexporter)](https://pypi.org/project/mapexporter/)
[![Python](https://img.shields.io/pypi/pyversions/mapexporter)](https://pypi.org/project/mapexporter/)
[![test](https://github.com/Elvarenti/mapexporter-python/actions/workflows/test.yml/badge.svg)](https://github.com/Elvarenti/mapexporter-python/actions/workflows/test.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

The official Python client and command-line tool for the [MapExporter Google Maps Scraper API](https://mapexporter.app/google-maps-scraper-api/). Search Google Maps places with phone numbers, websites, emails and social profiles, read every review of a place page by page, collect public photo URLs, and save the results as spreadsheet-safe CSV.

- **Zero dependencies.** Standard library only (`urllib`, `json`, `csv`); Python 3.9 or later.
- **Synchronous JSON.** One HTTPS call returns the data; no jobs to poll, no headless browser, no proxies to manage.
- **Reviews pagination built in.** `iter_reviews()` follows `next_cursor` for you, with page and review limits.
- **Safe CSV export.** Cells that would run as Excel formulas are neutralized; coordinates such as `-122.6784` keep their value.
- **Plays well with Cloudflare.** Every request sends `User-Agent: mapexporter-python/<version> (+https://mapexporter.app)`, so you never hit the `403` that the default `Python-urllib` agent gets.

## Install

```sh
pip install mapexporter
```

Or run the CLI without installing: `uvx mapexporter search "coffee in Seattle"`.

## Get a free API key

Sign in and create a key (it starts with `maps_`) on the [API dashboard](https://mapexporter.app/dashboard/api/), then export it:

```sh
export MAPEXPORTER_API_KEY=maps_your_key
```

The Free plan includes **100 requests per month**, no credit card required. Each successful `search_places`, `list_reviews` or `list_photos` call uses one request, however many places, reviews or photos it returns. **Failed calls and errors are not counted.** Larger plans are on the [API pricing page](https://mapexporter.app/pricing/#api).

## Search places and export leads to CSV

```python
from mapexporter import MapExporterClient, write_places_csv

client = MapExporterClient()  # reads MAPEXPORTER_API_KEY

result = client.search_places(
    "specialty coffee roasters in Portland, OR",
    page=3,                       # pages to collect, 1-10 (about 20 places each)
    ll="@45.5152,-122.6784,13",   # optional map viewport @lat,lng,zoom
    extra=True,                   # visit websites to add emails and social profiles
)
print(len(result["places"]), "places; partial:", result["partial"])

write_places_csv(result["places"], "places.csv")
```

Each place has 31 fields, including `name`, `fid`, `place_id`, `full_address`, `phone`, `website`, `emails`, `medias`, `categories`, `average_rating`, `review_count`, `opening_hours`, `latitude`, `longitude` and `google_maps_url`. With `extra=True`, `emails` and `medias` are filled on a best-effort basis from each business website.

## Get all reviews of a place

Reviews come up to 60 per page. `iter_reviews()` requests the next page only when you need it and stops on the last page, after `max_pages`, or once `max_reviews` reviews have been read:

```python
from mapexporter import MapExporterClient, write_reviews_csv

client = MapExporterClient()
fid = result["places"][0]["fid"]  # "0x...:0x..." from search_places

reviews = list(client.iter_reviews(fid, sort_by=2, max_pages=5))  # newest first, at most 5 requests
write_reviews_csv(reviews, "reviews.csv")
```

`sort_by`: `1` most relevant, `2` newest, `3` highest rating, `4` lowest rating. Need the cursor to resume later? Use `client.list_reviews(fid, cursor=...)` or `client.iter_review_pages(...)`, which return `{"reviews": [...], "next_cursor": ...}`.

Have a Google Maps link but no `fid`? The free [Place ID Finder](https://mapexporter.app/tools/place-id-finder/) shows it. More on reviews: [Google Maps Reviews Scraper API](https://mapexporter.app/google-maps-reviews-scraper-api/).

## Get public photo URLs

```python
from mapexporter import MapExporterClient, write_photos_csv

photos = MapExporterClient().list_photos(fid, max_results=50)
print(photos["returned_count"], "of", photos["reported_total"], "photos:", photos["reason"])
write_photos_csv(photos["photos"], "photos.csv")
```

`status` is always `"partial"`: Google does not guarantee a complete album, and `reason` tells you why the delivery ended. See the [Google Maps Photos API](https://mapexporter.app/google-maps-photos-api/).

## Command line

```sh
mapexporter search "coffee in Seattle" --page 2 --extra --out places.csv
mapexporter reviews "0x...:0x..." --sort-by 2 --pages 3 --out reviews.csv
mapexporter photos "0x...:0x..." --max-results 20 --out photos.json
python -m mapexporter search "dentists in Austin"   # JSON on stdout
```

`--out` writes CSV when the file name ends in `.csv` and JSON otherwise; without it the full JSON result goes to stdout. With CSV output, the remaining fields (`partial`, `warnings`, `next_cursor`, …) are printed to stderr as one JSON line, so `mapexporter reviews <fid> --cursor <next_cursor>` continues where you stopped. Exit codes: `0` success, `1` API or network error, `2` usage error.

## Errors

| Exception | When |
| --- | --- |
| `AuthenticationError` | Missing, invalid or expired API key (code `10001`, HTTP 401) |
| `QuotaExhaustedError` | Monthly request quota used up (code `31201`) |
| `APIError` | Any other non-success `code` (for example `999` validation error, `31203` media unavailable) or an HTTP error without a MapExporter response; has `.code` and `.status` |
| `TransportError` | Network failure or timeout |

All of them derive from `MapExporterError`. Your API key is never included in an error message. The default timeout is 200 seconds per request, above the 180-second budget the service allows for collecting photos and reviews; change it with `MapExporterClient(timeout=...)`.

## Spreadsheet-safe CSV

`write_places_csv`, `write_reviews_csv`, `write_photos_csv` and the generic `write_csv(rows, path, columns)` accept a file path (written as UTF-8 with a BOM so Excel detects the encoding) or an open text file. Lists become `a; b` text, nested objects become JSON text, and every cell that starts with `=`, `+`, `-`, `@`, a tab or a line break gets a leading `'` so it cannot run as a formula ([OWASP CSV Injection](https://owasp.org/www-community/attacks/CSV_Injection)). Plain numbers are left alone, so negative coordinates stay numbers.

## No code? Other ways to get the same data

- [Online Google Maps Scraper](https://mapexporter.app/online-scraper/): run searches and download CSV or Excel in the browser.
- [Google Maps Scraper MCP server](https://mapexporter.app/google-maps-scraper-mcp/): let Claude, Cursor, VS Code or ChatGPT call `search_places`, `list_reviews` and `list_photos` directly. Stdio package: [Elvarenti/google-maps-scraper-mcp](https://github.com/Elvarenti/google-maps-scraper-mcp).

## Documentation

- [How to scrape Google Maps with Python](https://mapexporter.app/guides/scrape-google-maps-python/): step-by-step guide with pagination, CSV and troubleshooting
- [Google Maps Scraper API](https://mapexporter.app/google-maps-scraper-api/) and its [OpenAPI description](https://mapexporter.app/openapi.json)
- [Google Maps Reviews Scraper API](https://mapexporter.app/google-maps-reviews-scraper-api/) · [Google Maps Photos API](https://mapexporter.app/google-maps-photos-api/)
- [google-maps-scraper-examples](https://github.com/Elvarenti/google-maps-scraper-examples): standard-library Python and Node.js scripts, plus MCP setup for Claude Code, Cursor, VS Code and Codex

## Development

```sh
git clone https://github.com/Elvarenti/mapexporter-python.git
cd mapexporter-python
PYTHONPATH=src python -m unittest discover -s tests   # no dependencies to install
```

## License

[MIT](LICENSE)
