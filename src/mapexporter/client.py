"""HTTP client for the MapExporter Google Maps API (https://mapexporter.app/google-maps-scraper-api/)."""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterator, Optional

from ._version import __version__

DEFAULT_BASE_URL = "https://api.mapexporter.app"
# The service allows up to 180 s for collecting media; the default leaves headroom above it.
DEFAULT_TIMEOUT = 200.0
API_KEY_ENV = "MAPEXPORTER_API_KEY"
USER_AGENT = f"mapexporter-python/{__version__} (+https://mapexporter.app)"

SUCCESS_CODE = 10000
AUTH_INVALID_TOKEN = 10001
QUOTA_EXHAUSTED = 31201

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class MapExporterError(Exception):
    """Base class for every error raised by this package."""


class APIError(MapExporterError):
    """The API answered with a non-success ``code`` or a non-2xx HTTP status.

    ``code`` is the business code from the response envelope (``None`` when the
    response was not a MapExporter envelope), ``status`` the HTTP status.
    """

    def __init__(self, message: str, *, code: Optional[int], status: int) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class AuthenticationError(APIError):
    """Missing, invalid or expired API key (code 10001, HTTP 401)."""


class QuotaExhaustedError(APIError):
    """The monthly API & MCP request quota is used up (code 31201)."""


class TransportError(MapExporterError):
    """The request did not get an answer: network failure, timeout or an unreadable response."""


def _check_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in _LOCAL_HOSTS):
        return base_url.rstrip("/")
    # The key travels in a header, so it is only ever sent over TLS or to this machine.
    raise MapExporterError("base_url must use https:// (plain http:// is allowed for localhost only)")


class MapExporterClient:
    """Synchronous client for ``/api/external/maps/{search,reviews,photos}``.

    Each successful call uses one request from the account's monthly quota, however
    many places, reviews or photos it returns; failed calls are not counted.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        key = api_key if api_key is not None else os.environ.get(API_KEY_ENV, "")
        if not key.strip():
            raise MapExporterError(f"No API key: pass api_key=... or set {API_KEY_ENV}")
        self._api_key = key.strip()
        self.base_url = _check_base_url(base_url)
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"MapExporterClient(base_url={self.base_url!r}, timeout={self.timeout!r})"

    def search_places(
        self,
        q: str,
        *,
        page: int = 1,
        hl: str = "en",
        ll: Optional[str] = None,
        extra: bool = False,
    ) -> Dict[str, Any]:
        """Search Google Maps places.

        ``page`` is the number of result pages to collect (1-10, about 20 places each),
        ``ll`` an optional viewport ``@lat,lng,zoom`` and ``extra=True`` visits each
        business website to add ``emails`` and ``medias``. Returns
        ``{"places": [...], "partial": bool, "warnings": [...]}``.
        """
        return self._post("search", {"q": q, "page": page, "hl": hl, "ll": ll, "extra": extra})

    def list_reviews(
        self,
        fid: str,
        *,
        cursor: Optional[str] = None,
        sort_by: int = 1,
        hl: str = "en",
    ) -> Dict[str, Any]:
        """Read one page of public reviews (up to 60) for the place ``fid`` (``0x...:0x...``).

        ``sort_by``: 1 most relevant, 2 newest, 3 highest rating, 4 lowest rating.
        Returns ``{"reviews": [...], "next_cursor": str | None}``; pass ``next_cursor``
        back as ``cursor`` with the same ``fid``, ``sort_by`` and ``hl`` for the next page.
        """
        return self._post("reviews", {"fid": fid, "cursor": cursor, "sort_by": sort_by, "hl": hl})

    def iter_review_pages(
        self,
        fid: str,
        *,
        sort_by: int = 1,
        hl: str = "en",
        cursor: Optional[str] = None,
        max_pages: Optional[int] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield review pages (``{"reviews", "next_cursor"}``) by following ``next_cursor``.

        Every page is one API request. Iteration stops after the last page or after
        ``max_pages`` pages; the last yielded ``next_cursor`` resumes from there.
        """
        if max_pages is not None and max_pages < 1:
            raise ValueError("max_pages must be at least 1")
        pages = 0
        while True:
            page = self.list_reviews(fid, cursor=cursor, sort_by=sort_by, hl=hl)
            pages += 1
            yield page
            cursor = page["next_cursor"]
            if not cursor or not page["reviews"] or (max_pages is not None and pages >= max_pages):
                return

    def iter_reviews(
        self,
        fid: str,
        *,
        sort_by: int = 1,
        hl: str = "en",
        cursor: Optional[str] = None,
        max_pages: Optional[int] = None,
        max_reviews: Optional[int] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield every review of a place, fetching pages lazily via ``next_cursor``.

        Stops on the last page, after ``max_pages`` pages (one API request each), or
        once ``max_reviews`` reviews have been yielded, without fetching another page.
        """
        if max_reviews is not None and max_reviews < 1:
            raise ValueError("max_reviews must be at least 1")
        yielded = 0
        for page in self.iter_review_pages(fid, sort_by=sort_by, hl=hl, cursor=cursor, max_pages=max_pages):
            for review in page["reviews"]:
                yield review
                yielded += 1
                if max_reviews is not None and yielded >= max_reviews:
                    return

    def list_photos(self, fid: str, *, max_results: int = 200) -> Dict[str, Any]:
        """Read public photo URLs of the place ``fid``.

        ``max_results`` caps this delivery; reaching it is not guaranteed. Returns
        ``{"photos": [{"url": ...}], "returned_count", "reported_total", "status": "partial", "reason"}``.
        """
        return self._post("photos", {"fid": fid, "max_results": max_results})

    def _post(self, endpoint: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/api/external/maps/{endpoint}"
        body = json.dumps({k: v for k, v in payload.items() if v is not None}).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = response.status
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read()
        except (socket.timeout, TimeoutError) as exc:
            raise TransportError(f"POST {url} timed out after {self.timeout:g} s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise TransportError(f"POST {url} timed out after {self.timeout:g} s") from exc
            raise TransportError(self._redact(f"POST {url} failed: {exc.reason}")) from exc
        except OSError as exc:
            raise TransportError(self._redact(f"POST {url} failed: {exc}")) from exc
        return self._unwrap(url, status, raw)

    def _unwrap(self, url: str, status: int, raw: bytes) -> Dict[str, Any]:
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            envelope = None
        if not isinstance(envelope, dict) or "code" not in envelope:
            hint = " (a proxy or firewall answered instead of the API)" if status in (403, 429, 503) else ""
            raise APIError(f"POST {url} returned HTTP {status} without a MapExporter response{hint}", code=None, status=status)
        code = envelope["code"]
        if code == SUCCESS_CODE and 200 <= status < 300:
            return envelope["data"]
        message = self._redact(f"MapExporter API error {code}: {envelope.get('msg') or 'no message'} (HTTP {status})")
        if code == AUTH_INVALID_TOKEN or status == 401:
            raise AuthenticationError(message, code=code, status=status)
        if code == QUOTA_EXHAUSTED:
            raise QuotaExhaustedError(message, code=code, status=status)
        raise APIError(message, code=code, status=status)

    def _redact(self, text: str) -> str:
        return text.replace(self._api_key, "[REDACTED]")
