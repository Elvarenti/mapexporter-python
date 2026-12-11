import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from mapexporter import PLACE_COLUMNS, REVIEW_COLUMNS, csv_cell, write_places_csv, write_reviews_csv
from mapexporter.cli import main

PLACE = {
    "name": "=HYPERLINK(\"http://evil\")",
    "fid": "0x1:0x2",
    "categories": ["Cafe", "Coffee roaster"],
    "phone": "+1 503-555-0100",
    "claimed": True,
    "latitude": 45.5152,
    "longitude": -122.6784,
    "opening_hours": [{"name": "Monday", "values": ["7AM-5PM"]}],
    "emails": ["hi@example.com"],
    "medias": {"instagram": "https://instagram.com/x"},
    "about": None,
}


class CsvCellTests(unittest.TestCase):
    def test_formula_prefixes_are_neutralized(self):
        for text in ("=1+1", "+1 503-555-0100", "-cmd", "@SUM(A1)", "\tx", "\rx", "\nx", "＝1", "＋1", "－1", "＠x"):
            self.assertEqual(csv_cell(text), "'" + text, text)

    def test_plain_numbers_keep_their_value(self):
        for value, text in ((-122.6784, "-122.6784"), ("-73.98", "-73.98"), ("+42", "+42"), (0, "0"), (4.5, "4.5")):
            self.assertEqual(csv_cell(value), text)

    def test_value_shapes(self):
        self.assertEqual(csv_cell(None), "")
        self.assertEqual(csv_cell(True), "true")
        self.assertEqual(csv_cell(["a", "b"]), "a; b")
        self.assertEqual(csv_cell({"k": "v"}), '{"k":"v"}')
        self.assertEqual(csv_cell([{"name": "Mon", "values": ["9"]}]), '[{"name":"Mon","values":["9"]}]')
        self.assertEqual(csv_cell("Café"), "Café")


class WriteCsvTests(unittest.TestCase):
    def read(self, path):
        with open(path, encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_places_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "places.csv")
            self.assertEqual(write_places_csv([PLACE], path), 1)
            with open(path, "rb") as handle:
                self.assertTrue(handle.read().startswith(b"\xef\xbb\xbf\"name\""))
            (row,) = self.read(path)
        self.assertEqual(list(row), list(PLACE_COLUMNS))
        self.assertEqual(row["name"], "'=HYPERLINK(\"http://evil\")")
        self.assertEqual(row["phone"], "'+1 503-555-0100")
        self.assertEqual(row["longitude"], "-122.6784")
        self.assertEqual(row["latitude"], "45.5152")
        self.assertEqual(row["categories"], "Cafe; Coffee roaster")
        self.assertEqual(row["claimed"], "true")
        self.assertEqual(json.loads(row["opening_hours"]), PLACE["opening_hours"])
        self.assertEqual(json.loads(row["medias"]), PLACE["medias"])
        self.assertEqual(row["about"], "")
        self.assertEqual(row["website"], "")

    def test_reviews_to_open_file_with_custom_columns(self):
        reviews = [{"review_id": "r1", "rating": 1, "text": "-bad, \"really\"\nbad", "images": ["u1", "u2"]}]
        buffer = io.StringIO()
        self.assertEqual(write_reviews_csv(reviews, buffer, columns=("review_id", "text", "images")), 1)
        rows = list(csv.reader(io.StringIO(buffer.getvalue())))
        self.assertEqual(rows, [["review_id", "text", "images"], ["r1", "'-bad, \"really\"\nbad", "u1; u2"]])
        self.assertTrue(buffer.getvalue().startswith('"review_id","text","images"\r\n'))

    def test_default_review_columns(self):
        buffer = io.StringIO()
        write_reviews_csv([], buffer)
        self.assertEqual(next(csv.reader(io.StringIO(buffer.getvalue()))), list(REVIEW_COLUMNS))


class FakeClient:
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []
        FakeClient.instances.append(self)

    def search_places(self, q, **kwargs):
        self.calls.append(("search", q, kwargs))
        return {"places": [PLACE], "partial": False, "warnings": []}

    def iter_review_pages(self, fid, **kwargs):
        self.calls.append(("reviews", fid, kwargs))
        yield {"reviews": [{"review_id": "r1"}], "next_cursor": "c1"}
        yield {"reviews": [{"review_id": "r2"}], "next_cursor": "c2"}

    def list_photos(self, fid, **kwargs):
        self.calls.append(("photos", fid, kwargs))
        return {"photos": [{"url": "https://x/1"}], "returned_count": 1, "reported_total": 9,
                "status": "partial", "reason": "limit_reached"}


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("mapexporter.cli.MapExporterClient", FakeClient), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue(), FakeClient.instances[-1]

    def test_search_to_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "places.csv")
            code, out, err, client = self.run_cli("search", "coffee in Seattle", "--page", "2", "--extra", "--out", path)
            with open(path, encoding="utf-8-sig") as handle:
                (row,) = list(csv.DictReader(handle))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(row["longitude"], "-122.6784")
        self.assertEqual(client.calls, [("search", "coffee in Seattle", {"page": 2, "hl": "en", "ll": None, "extra": True})])
        self.assertEqual(client.kwargs["timeout"], 200.0)
        self.assertIn('{"partial": false, "warnings": []}', err)
        self.assertIn("Wrote 1 places", err)

    def test_reviews_json_stdout_keeps_last_cursor(self):
        code, out, _, client = self.run_cli("reviews", "0x1:0x2", "--sort-by", "2", "--pages", "2", "--cursor", "c0")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"reviews": [{"review_id": "r1"}, {"review_id": "r2"}], "next_cursor": "c2"})
        self.assertEqual(client.calls, [("reviews", "0x1:0x2", {"sort_by": 2, "hl": "en", "cursor": "c0", "max_pages": 2})])

    def test_photos_to_json_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "photos.json")
            code, _, _, client = self.run_cli("photos", "0x1:0x2", "--max-results", "5", "--out", path)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["reported_total"], 9)
        self.assertEqual(code, 0)
        self.assertEqual(client.calls, [("photos", "0x1:0x2", {"max_results": 5})])

    def test_api_error_exit_code(self):
        with mock.patch.dict("os.environ", {}, clear=True), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["search", "pizza"]), 1)
        self.assertIn("MAPEXPORTER_API_KEY", err.getvalue())

    def test_usage_error_exit_code(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            main(["reviews", "0x1:0x2", "--pages", "0"])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
