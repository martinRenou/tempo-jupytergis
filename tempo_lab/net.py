"""Tiny HTTP helpers that work both in a regular kernel and in the browser.

In JupyterLite / notebook.link the kernel (xeus-python) runs in a Web Worker,
where sockets are not available. There we issue *synchronous* XMLHttpRequests
through ``pyjs``, which is allowed inside workers. Everywhere else we fall back
to :mod:`urllib`.
"""

from __future__ import annotations

import json
import sys
import time
from urllib.parse import urlencode

IS_WASM = sys.platform == "emscripten"

#: Public CORS-enabled proxy also used by the original TEMPO Lab web app for
#: NOAA files that are not served with CORS headers.
WWT_PROXY = "https://worldwidetelescope.org/webserviceproxy.aspx?targeturl="


class HTTPError(RuntimeError):
    """Raised when a request fails."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def build_url(url: str, params: dict | None = None) -> str:
    if not params:
        return url
    clean = {k: v for k, v in params.items() if v is not None}
    return url + ("&" if "?" in url else "?") + urlencode(clean)


def _fetch_wasm(url: str) -> tuple[int, str]:
    import pyjs  # only available in the emscripten build of python

    xhr = pyjs.js.XMLHttpRequest.new()
    xhr.open("GET", url, False)
    try:
        xhr.send()
    except Exception as e:  # network error / CORS failure
        raise HTTPError(f"Network error while fetching {url[:120]}: {e}") from e
    return int(xhr.status), str(xhr.responseText)


def _fetch_native(url: str, timeout: float) -> tuple[int, str]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "tempo-lab-notebook"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as e:
        raise HTTPError(f"Network error while fetching {url[:120]}: {e}") from e


def get_text(
    url: str,
    params: dict | None = None,
    *,
    retries: int = 2,
    timeout: float = 90,
) -> str:
    """GET ``url`` and return the body as text, retrying on 5xx answers."""
    full = build_url(url, params)
    last_status = None
    for attempt in range(retries + 1):
        status, text = _fetch_wasm(full) if IS_WASM else _fetch_native(full, timeout)
        last_status = status
        if status == 200:
            return text
        if status >= 500 and attempt < retries:
            time.sleep(1 + attempt)
            continue
        break
    raise HTTPError(f"HTTP {last_status} for {full[:160]}", last_status)


def get_json(url: str, params: dict | None = None, *, retries: int = 2) -> dict:
    """GET JSON, retrying ESRI style ``{"error": {"code": 503}}`` answers."""
    for attempt in range(retries + 1):
        data = json.loads(get_text(url, params, retries=retries))
        if isinstance(data, dict) and "error" in data:
            err = data["error"]
            code = err.get("code")
            if code in (500, 503, 504) and attempt < retries:
                time.sleep(1 + attempt)
                continue
            raise HTTPError(f"Service error {code}: {err.get('message')}", code)
        return data
    raise HTTPError("unreachable")
