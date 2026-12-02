import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import build_symbols_tw as builder


def response(body):
    return io.BytesIO(json.dumps(body).encode())


GOOD = {"data": [{"symbol": "2330", "name": "台積電"}]}


class FugleCatalogTests(unittest.TestCase):
    def setUp(self):
        self.sleep = patch.object(builder.time, "sleep").start()
        patch("builtins.print").start()
        self.addCleanup(patch.stopall)

    def test_empty_response_recovers(self):
        with patch.object(builder.urllib.request, "urlopen", side_effect=[response({"data": []}), response(GOOD)]) as fetch:
            self.assertEqual(builder.fetch_fugle_tickers("TWSE", "test-key"), GOOD["data"])
        self.assertEqual(fetch.call_count, 2)
        self.sleep.assert_called_once_with(30)

    def test_persistent_empty_is_bounded(self):
        with patch.object(builder.urllib.request, "urlopen", side_effect=lambda *a, **k: response({"data": []})) as fetch:
            self.assertEqual(builder.fetch_fugle_tickers("TWSE", "test-key"), [])
        self.assertEqual(fetch.call_count, 4)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [30, 60, 120])

    def test_auth_error_is_not_retried(self):
        for code in (401, 403):
            with self.subTest(code=code), patch.object(builder.urllib.request, "urlopen", side_effect=HTTPError("https://example.com", code, "Denied", {}, io.BytesIO(b"private body"))) as fetch:
                self.assertEqual(builder.fetch_fugle_tickers("TWSE", "test-key"), [])
                self.assertEqual(fetch.call_count, 1)
        self.sleep.assert_not_called()

    def test_transient_errors_recover(self):
        errors = [URLError("timeout"), TimeoutError(), HTTPError("https://example.com", 429, "Rate limited", {}, io.BytesIO()), HTTPError("https://example.com", 503, "Unavailable", {}, io.BytesIO())]
        for error in errors:
            with self.subTest(error=type(error)), patch.object(builder.urllib.request, "urlopen", side_effect=[error, response(GOOD)]):
                self.assertEqual(builder.fetch_fugle_tickers("TWSE", "test-key"), GOOD["data"])

    def test_invalid_payloads_are_not_accepted_as_catalogs(self):
        for body in ([], {}, {"data": {}}, {"data": [None]}, {"data": [{"symbol": None, "name": "bad"}]}, {"data": GOOD["data"] + [{"symbol": "", "name": "bad"}]}):
            with self.subTest(body=body), patch.object(builder.urllib.request, "urlopen", side_effect=lambda *a, **k: response(body)):
                self.assertEqual(builder.fetch_fugle_tickers("TWSE", "test-key"), [])

    def test_invalid_json_recovers(self):
        with patch.object(builder.urllib.request, "urlopen", side_effect=[io.BytesIO(b"not json"), response(GOOD)]):
            self.assertEqual(builder.fetch_fugle_tickers("TWSE", "test-key"), GOOD["data"])

    def test_partial_exchange_failure_preserves_existing_output(self):
        for results in ([[]], [GOOD["data"], []]):
            with self.subTest(results=results), tempfile.TemporaryDirectory() as directory:
                output = Path(directory)
                existing = output / "symbols_tw.json"
                existing.write_text('old catalog', encoding="utf-8")
                with patch.dict(os.environ, {"FUGLE_API_KEY": "test-key"}), patch.object(builder, "OUTPUT_DIR", output), patch.object(builder, "DATA_DIR", output), patch.object(builder, "fetch_fugle_tickers", side_effect=results), patch("sys.argv", ["build_symbols_tw.py"]):
                    self.assertEqual(builder.main(), 1)
                self.assertEqual(existing.read_text(encoding="utf-8"), 'old catalog')

    def test_both_exchanges_merge(self):
        otc = [{"symbol": "6488", "name": "環球晶"}]
        with patch.dict(os.environ, {"FUGLE_API_KEY": "test-key"}), patch.object(builder, "fetch_fugle_tickers", side_effect=[GOOD["data"], otc]), patch.object(builder, "read_catalog_meta", return_value=(1, 20)):
            catalog = builder.build_symbols_tw_fugle()
        self.assertEqual(catalog["items"], GOOD["data"] + otc)
        self.assertEqual(catalog["minor"], 20)


if __name__ == "__main__":
    unittest.main()
