"""Response compression and long-lived caching for static files.

- url_for('static', ...) gets a ?v=<content hash> parameter. Versioned static
  URLs are served with a one-year immutable Cache-Control, so browsers reuse
  CSS, JS and images without revalidating; a changed file gets a new URL.
- Text responses (HTML, CSS, JS, JSON, ...) are gzip-compressed when the
  client accepts it. Gunicorn does not compress on its own.
"""

import gzip
import hashlib
import os
import threading

STATIC_MAX_AGE_SECONDS = 365 * 24 * 60 * 60
MIN_COMPRESS_BYTES = 1024
COMPRESS_LEVEL = 6
COMPRESSIBLE_MIMETYPES = {
    "application/javascript",
    "application/json",
    "application/manifest+json",
    "application/xml",
    "image/svg+xml",
    "text/css",
    "text/html",
    "text/javascript",
    "text/plain",
    "text/xml",
}

_version_cache = {}
_version_lock = threading.Lock()
_static_gzip_cache = {}
_static_gzip_lock = threading.Lock()


def static_file_version(static_folder, filename):
    """Short content hash of a static file, cached until its mtime or size changes."""
    path = os.path.join(static_folder, filename)
    try:
        stat = os.stat(path)
    except OSError:
        return None
    key = (path, stat.st_mtime_ns, stat.st_size)
    with _version_lock:
        version = _version_cache.get(key)
    if version is None:
        with open(path, "rb") as static_file:
            version = hashlib.sha256(static_file.read()).hexdigest()[:12]
        with _version_lock:
            _version_cache[key] = version
    return version


def _client_accepts_gzip(request):
    return request.accept_encodings["gzip"] > 0


def _compress_static(request, response):
    """Gzip a static file response, caching the result per file version."""
    etag, _ = response.get_etag()
    cache_key = (request.path, etag)
    with _static_gzip_lock:
        compressed = _static_gzip_cache.get(cache_key)
    if compressed is None:
        response.direct_passthrough = False
        compressed = gzip.compress(response.get_data(), compresslevel=COMPRESS_LEVEL)
        with _static_gzip_lock:
            if len(_static_gzip_cache) > 256:
                _static_gzip_cache.clear()
            _static_gzip_cache[cache_key] = compressed
    else:
        response.direct_passthrough = False
    return compressed


def compress_response(request, response):
    if response.mimetype not in COMPRESSIBLE_MIMETYPES:
        return response

    response.vary.add("Accept-Encoding")
    if (
        response.status_code != 200
        or "Content-Encoding" in response.headers
        or request.method == "HEAD"
        or not _client_accepts_gzip(request)
    ):
        return response

    is_static = request.endpoint == "static"
    if response.is_streamed and not is_static:
        return response

    if is_static:
        if response.content_length is not None and response.content_length < MIN_COMPRESS_BYTES:
            return response
        compressed = _compress_static(request, response)
    else:
        data = response.get_data()
        if len(data) < MIN_COMPRESS_BYTES:
            return response
        compressed = gzip.compress(data, compresslevel=COMPRESS_LEVEL)

    response.set_data(compressed)
    response.headers["Content-Encoding"] = "gzip"
    response.headers.pop("Accept-Ranges", None)  # byte ranges of the gzip body are not served
    # The compressed body differs byte for byte, so only a weak ETag still fits.
    # Weak comparison keeps If-None-Match revalidation (304) working.
    etag, is_weak = response.get_etag()
    if etag and not is_weak:
        response.set_etag(etag, weak=True)
    return response


def init_http_performance(app):
    @app.url_defaults
    def add_static_version(endpoint, values):
        if endpoint == "static" and "filename" in values and "v" not in values:
            version = static_file_version(app.static_folder, values["filename"])
            if version:
                values["v"] = version

    @app.after_request
    def apply_http_performance(response):
        from flask import request

        if request.endpoint == "static" and request.args.get("v") and response.status_code in (200, 304):
            response.headers["Cache-Control"] = (
                f"public, max-age={STATIC_MAX_AGE_SECONDS}, immutable"
            )
        return compress_response(request, response)

    return app
