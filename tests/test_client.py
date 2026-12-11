import io
import json
import socket
import unittest
import urllib.error
from unittest import mock

from mapexporter import (
    APIError,
    AuthenticationError,
    MapExporterClient,
    MapExporterError,
    QuotaExhaustedError,
    TransportError,
    __version__,
)

KEY = "maps_secret_test_key_123"
FID = "0x54906aba6d3f6c6d:0x41f7e4a9a5c8e6b1"


class FakeResponse:
    def __init__(self, body, status=200):
        self.status = status
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def ok(data):
    return FakeResponse({"code": 10000, "data": data, "msg": "success"})


def http_error(status, body):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    return urllib.error.HTTPError("https://api.mapexporter.app/x", status, "error", {}, io.BytesIO(raw))


class ClientTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("urllib.request.urlopen")
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)
        self.client = MapExporterClient(KEY)

    def sent(self, index=-1):
        request = self.urlopen.call_args_list[index].args[0]
        return request, json.loads(request.data.decode("utf-8"))


class RequestTests(ClientTestCase):
    def test_search_request(self):
        self.urlopen.return_value = ok({"places": [], "partial": False, "warnings": []})
        result = self.client.search_places("coffee in Seattle", page=2, ll="@47.6,-122.3,13", extra=True)
        self.assertEqual(result, {"places": [], "partial": False, "warnings": []})
        request, body = self.sent()
        self.assertEqual(request.full_url, "https://api.mapexporter.app/api/external/maps/search")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(body, {"q": "coffee in Seattle", "page": 2, "hl": "en", "ll": "@47.6,-122.3,13", "extra": True})
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 200.0)

    def test_headers(self):
        self.urlopen.return_value = ok({"photos": []})
        self.client.list_photos(FID)
        request, _ = self.sent()
        headers = {k.lower(): v for k, v in request.header_items()}
        self.assertEqual(headers["authorization"], f"Bearer {KEY}")
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["accept"], "application/json")
        self.assertEqual(headers["user-agent"], f"mapexporter-python/{__version__} (+https://mapexporter.app)")

    def test_none_fields_are_omitted(self):
        self.urlopen.return_value = ok({"reviews": [], "next_cursor": None})
        self.client.list_reviews(FID)
        request, body = self.sent()
        self.assertEqual(request.full_url, "https://api.mapexporter.app/api/external/maps/reviews")
        self.assertEqual(body, {"fid": FID, "sort_by": 1, "hl": "en"})

    def test_photos_request(self):
        self.urlopen.return_value = ok({"photos": [{"url": "https://x/1"}]})
        self.client.list_photos(FID, max_results=20)
        request, body = self.sent()
        self.assertEqual(request.full_url, "https://api.mapexporter.app/api/external/maps/photos")
        self.assertEqual(body, {"fid": FID, "max_results": 20})

    def test_api_key_from_environment(self):
        with mock.patch.dict("os.environ", {"MAPEXPORTER_API_KEY": " maps_env_key "}):
            client = MapExporterClient(base_url="http://localhost:8000/", timeout=5)
        self.urlopen.return_value = ok({"photos": []})
        client.list_photos(FID)
        request, _ = self.sent()
        self.assertEqual(request.get_header("Authorization"), "Bearer maps_env_key")
        self.assertEqual(request.full_url, "http://localhost:8000/api/external/maps/photos")
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 5)

    def test_missing_api_key(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(MapExporterError, "MAPEXPORTER_API_KEY"):
                MapExporterClient()

    def test_key_is_never_sent_over_plain_http(self):
        with self.assertRaises(MapExporterError):
            MapExporterClient(KEY, base_url="http://api.mapexporter.app")

    def test_repr_hides_key(self):
        self.assertNotIn(KEY, repr(self.client))


class ErrorTests(ClientTestCase):
    def assert_no_key(self, exc):
        self.assertNotIn(KEY, str(exc))
        self.assertNotIn(KEY, repr(exc.args))

    def test_business_error(self):
        self.urlopen.return_value = FakeResponse({"code": 999, "data": {}, "msg": "fid is invalid"})
        with self.assertRaises(APIError) as ctx:
            self.client.list_reviews("bad")
        self.assertEqual((ctx.exception.code, ctx.exception.status), (999, 200))
        self.assertIn("fid is invalid", str(ctx.exception))

    def test_invalid_key(self):
        self.urlopen.side_effect = http_error(401, {"code": 10001, "data": {}, "msg": "Invalid token"})
        with self.assertRaises(AuthenticationError) as ctx:
            self.client.search_places("pizza")
        self.assertEqual((ctx.exception.code, ctx.exception.status), (10001, 401))
        self.assert_no_key(ctx.exception)

    def test_quota_exhausted(self):
        self.urlopen.return_value = FakeResponse({"code": 31201, "data": {}, "msg": "quota"})
        with self.assertRaises(QuotaExhaustedError):
            self.client.search_places("pizza")

    def test_echoed_key_is_redacted(self):
        self.urlopen.return_value = FakeResponse({"code": 500, "data": {}, "msg": f"bad header Bearer {KEY}"})
        with self.assertRaises(APIError) as ctx:
            self.client.search_places("pizza")
        self.assert_no_key(ctx.exception)
        self.assertIn("[REDACTED]", str(ctx.exception))

    def test_non_json_firewall_response(self):
        self.urlopen.side_effect = http_error(403, b"<html>error code: 1010</html>")
        with self.assertRaises(APIError) as ctx:
            self.client.search_places("pizza")
        self.assertIsNone(ctx.exception.code)
        self.assertEqual(ctx.exception.status, 403)
        self.assertIn("HTTP 403", str(ctx.exception))
        self.assert_no_key(ctx.exception)

    def test_network_error(self):
        self.urlopen.side_effect = urllib.error.URLError(f"connection refused {KEY}")
        with self.assertRaises(TransportError) as ctx:
            self.client.search_places("pizza")
        self.assert_no_key(ctx.exception)

    def test_timeout(self):
        for error in (socket.timeout("timed out"), urllib.error.URLError(socket.timeout("timed out"))):
            self.urlopen.side_effect = error
            with self.assertRaisesRegex(TransportError, "timed out after 200 s"):
                self.client.list_photos(FID)


def review(n):
    return {"review_id": f"r{n}", "rating": 5}


class ReviewPaginationTests(ClientTestCase):
    def pages(self, *pages):
        self.urlopen.side_effect = [ok({"reviews": reviews, "next_cursor": cursor}) for reviews, cursor in pages]

    def test_follows_cursor_to_last_page(self):
        self.pages(([review(1), review(2)], "c1"), ([review(3)], "c2"), ([review(4)], None))
        ids = [r["review_id"] for r in self.client.iter_reviews(FID, sort_by=2, hl="de")]
        self.assertEqual(ids, ["r1", "r2", "r3", "r4"])
        self.assertEqual(self.urlopen.call_count, 3)
        bodies = [self.sent(i)[1] for i in range(3)]
        self.assertNotIn("cursor", bodies[0])
        self.assertEqual([b.get("cursor") for b in bodies[1:]], ["c1", "c2"])
        self.assertTrue(all(b["sort_by"] == 2 and b["hl"] == "de" and b["fid"] == FID for b in bodies))

    def test_max_pages(self):
        self.pages(([review(1)], "c1"), ([review(2)], "c2"), ([review(3)], "c3"))
        ids = [r["review_id"] for r in self.client.iter_reviews(FID, max_pages=2)]
        self.assertEqual(ids, ["r1", "r2"])
        self.assertEqual(self.urlopen.call_count, 2)

    def test_max_reviews_stops_without_extra_request(self):
        self.pages(([review(1), review(2)], "c1"), ([review(3), review(4)], "c2"))
        ids = [r["review_id"] for r in self.client.iter_reviews(FID, max_reviews=3)]
        self.assertEqual(ids, ["r1", "r2", "r3"])
        self.assertEqual(self.urlopen.call_count, 2)

    def test_empty_page_stops(self):
        self.pages(([], "c1"))
        self.assertEqual(list(self.client.iter_reviews(FID)), [])
        self.assertEqual(self.urlopen.call_count, 1)

    def test_resume_from_cursor_and_page_iterator(self):
        self.pages(([review(5)], "c6"))
        pages = list(self.client.iter_review_pages(FID, cursor="c5", max_pages=1))
        self.assertEqual(pages, [{"reviews": [review(5)], "next_cursor": "c6"}])
        self.assertEqual(self.sent()[1]["cursor"], "c5")

    def test_invalid_limits(self):
        with self.assertRaises(ValueError):
            list(self.client.iter_reviews(FID, max_pages=0))
        with self.assertRaises(ValueError):
            list(self.client.iter_reviews(FID, max_reviews=0))
        self.urlopen.assert_not_called()

    def test_lazy(self):
        self.pages(([review(1)], "c1"))
        iterator = self.client.iter_reviews(FID)
        self.urlopen.assert_not_called()
        next(iterator)
        self.assertEqual(self.urlopen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
