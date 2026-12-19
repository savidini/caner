import gzip
import os
import tempfile
import unittest

from flask import Flask, jsonify, url_for

from utils.http_performance import init_http_performance

PAGE = "<html><body>" + ("Linsencurry mit Basmatireis " * 200) + "</body></html>"
CSS = "body { color: red; }\n" * 200


class HttpPerformanceTest(unittest.TestCase):
    def setUp(self):
        self.static_dir = tempfile.TemporaryDirectory()
        with open(os.path.join(self.static_dir.name, "style.css"), "w") as css_file:
            css_file.write(CSS)
        with open(os.path.join(self.static_dir.name, "tiny.css"), "w") as css_file:
            css_file.write("a{}")

        app = Flask(__name__, static_folder=self.static_dir.name, static_url_path="/static")
        init_http_performance(app)

        @app.route("/")
        def index():
            return PAGE

        @app.route("/small")
        def small():
            return jsonify({"ok": True})

        @app.route("/static-url")
        def static_url():
            return url_for("static", filename="style.css")

        self.app = app
        self.client = app.test_client()

    def tearDown(self):
        self.static_dir.cleanup()

    def test_html_is_gzipped_when_accepted(self):
        response = self.client.get("/", headers={"Accept-Encoding": "gzip, br"})
        self.assertEqual(response.headers["Content-Encoding"], "gzip")
        self.assertIn("Accept-Encoding", response.headers["Vary"])
        self.assertEqual(gzip.decompress(response.data).decode(), PAGE)

    def test_not_gzipped_without_accept_encoding(self):
        response = self.client.get("/", headers={"Accept-Encoding": "identity"})
        self.assertNotIn("Content-Encoding", response.headers)
        self.assertEqual(response.get_data(as_text=True), PAGE)

    def test_small_responses_are_left_alone(self):
        response = self.client.get("/small", headers={"Accept-Encoding": "gzip"})
        self.assertNotIn("Content-Encoding", response.headers)
        self.assertEqual(response.get_json(), {"ok": True})

    def test_static_urls_are_versioned_and_cached_for_a_year(self):
        url = self.client.get("/static-url").get_data(as_text=True)
        self.assertRegex(url, r"^/static/style\.css\?v=[0-9a-f]{12}$")

        response = self.client.get(url, headers={"Accept-Encoding": "gzip"})
        self.assertIn("immutable", response.headers["Cache-Control"])
        self.assertIn("max-age=31536000", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Content-Encoding"], "gzip")
        self.assertEqual(gzip.decompress(response.data).decode(), CSS)
        response.close()

    def test_unversioned_static_keeps_default_caching(self):
        response = self.client.get("/static/style.css")
        self.assertNotIn("immutable", response.headers.get("Cache-Control", ""))
        self.assertEqual(response.get_data(as_text=True), CSS)
        response.close()

    def test_static_revalidation_still_returns_304(self):
        first = self.client.get("/static/style.css", headers={"Accept-Encoding": "gzip"})
        etag = first.headers["ETag"]
        self.assertTrue(etag.startswith("W/"))
        first.close()

        second = self.client.get(
            "/static/style.css",
            headers={"Accept-Encoding": "gzip", "If-None-Match": etag},
        )
        self.assertEqual(second.status_code, 304)
        second.close()

    def test_tiny_static_files_are_not_compressed(self):
        response = self.client.get("/static/tiny.css", headers={"Accept-Encoding": "gzip"})
        self.assertNotIn("Content-Encoding", response.headers)
        self.assertEqual(response.get_data(as_text=True), "a{}")
        response.close()

    def test_version_changes_with_file_content(self):
        with self.app.test_request_context():
            before = url_for("static", filename="style.css")
            path = os.path.join(self.static_dir.name, "style.css")
            with open(path, "w") as css_file:
                css_file.write(CSS + "p { margin: 0; }\n")
            os.utime(path, ns=(1, 1))
            after = url_for("static", filename="style.css")
        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
