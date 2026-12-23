"""
HTTP client for the bank API, shared by the CLI and the benchmarks.

A request that got no answer, or a 5xx, is sent again with the SAME
Idempotency-Key. That is safe because the server applies a key only once.
"""
import os
import threading
import time

import requests

API = os.getenv("API_URL", "http://127.0.0.1:8000")
_local = threading.local()


def session():
    """One keep-alive session per thread."""
    if not hasattr(_local, "session"):
        _local.session = requests.Session()
    return _local.session


def send(method, path, key=None, tries=6, **kwargs):
    """Return (response, resends). The response is None if the API never answered."""
    headers = {"Idempotency-Key": key} if key else {}
    r = None
    for attempt in range(tries):
        try:
            r = session().request(method, API + path, headers=headers, timeout=60, **kwargs)
            if r.status_code < 500:
                return r, attempt
        except requests.RequestException:
            r = None
        if attempt < tries - 1:
            time.sleep(min(2, 0.1 * 2 ** attempt))
    return r, tries - 1
